//! Workspace change watcher (Stage 3, 3d, WX-03 / R3-03, R3-08).
//!
//! Watches the workspace and produces ONLY an unattributed projection
//! (`workspace_change`) — it never guesses Agent provenance (D3-03). Changes
//! are debounced/coalesced, the raw event channel is bounded, and an overflow
//! marks the Explorer stale + triggers a bounded rescan instead of losing
//! events silently (R3-08). `dispose` stops everything.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::mpsc;
use std::sync::Arc;
use std::sync::Mutex;
use std::time::Duration;

use notify::{Event, EventKind, RecommendedWatcher, RecursiveMode, Watcher};
use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager};

use crate::error::WorkbenchError;

const DEBOUNCE: Duration = Duration::from_millis(300);
const MAX_BATCH: usize = 200;
const RAW_CHANNEL_CAP: usize = 1024;

/// One unattributed workspace change (never provenance=manifest).
#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceChange {
    pub relative_path: String,
    pub change_type: String,
    pub kind: String,
    pub revision: u64,
}

/// A coalesced batch emitted to the frontend. IDEA-3 (3e): carries the
/// WATCHED WORKSPACE path so the frontend can attribute batches correctly
/// while rapidly switching workspaces (the watcher is a single instance
/// following the ACTIVE workspace; without this field a batch emitted right
/// after a switch could be applied to the wrong tree). `#[serde(default)]`
/// keeps old payloads/tests constructing without it deserializable.
#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceChangeBatch {
    #[serde(default)]
    pub workspace: String,
    pub changes: Vec<WorkspaceChange>,
    pub revision: u64,
    pub overflow: bool,
    pub stale: bool,
}

/// Dedup + order changes within a debounce window.
#[derive(Debug, Default)]
struct ChangeBatcher {
    // BTreeMap path -> (type, kind); types MERGE within the window (see
    // merge_change_type — last-write-wins mislabeled agent-created files).
    by_path: std::collections::BTreeMap<String, (String, String)>,
    overflow: bool,
}

/// O9-反馈 #1b (2026-09-02): merge two change types for the same path inside
/// one debounce window. Codex writes a brand-new file as `Create` followed by
/// `Modify(Data)` — last-write-wins labeled it "modified". Birth is sticky:
/// a path created in this window stays "created" no matter what the writer
/// follows up with; deletions are terminal; renames outrank plain writes.
fn merge_change_type(prev: &str, next: &str) -> String {
    match (prev, next) {
        // A later birth always wins (delete-and-recreate included)…
        (_, "created") => "created".into(),
        // …but a deletion is terminal for the window (born-then-removed).
        (_, "deleted") => "deleted".into(),
        ("deleted", _) => "deleted".into(),
        // Birth is sticky: later writes/rename-To keep "created".
        ("created", _) => "created".into(),
        ("renamed", _) | (_, "renamed") => "renamed".into(),
        _ => next.to_string(),
    }
}

/// Directories outrank files when both kinds are seen for one path.
fn merge_kind(prev: &str, next: &str) -> String {
    if prev == "dir" || next == "dir" {
        "dir".into()
    } else {
        next.to_string()
    }
}

impl ChangeBatcher {
    fn push(&mut self, path: String, change_type: String, kind: String) {
        match self.by_path.get_mut(&path) {
            Some((t, k)) => {
                *t = merge_change_type(t, &change_type).to_string();
                *k = merge_kind(k, &kind).to_string();
            }
            None => {
                self.by_path.insert(path, (change_type, kind));
            }
        }
    }

    fn mark_overflow(&mut self) {
        self.overflow = true;
    }

    fn drain(&mut self, revision: u64) -> WorkspaceChangeBatch {
        let changes = std::mem::take(&mut self.by_path)
            .into_iter()
            .map(|(relative_path, (change_type, kind))| WorkspaceChange {
                relative_path,
                change_type,
                kind,
                revision,
            })
            .collect();
        let overflow = self.overflow;
        self.overflow = false;
        WorkspaceChangeBatch {
            // Stamped by the caller (debounce_loop knows the watched path).
            workspace: String::new(),
            changes,
            revision,
            overflow,
            stale: overflow,
        }
    }
}

/// Directories whose changes are NOT surfaced to the Explorer (dependency /
/// cache / build — mirrors the listing ignore; otherwise dev-server writes
/// would fire the watcher constantly and re-load the tree (observed sluggish).
const WATCH_IGNORE: &[&str] = &[
    ".git",
    ".aisc",
    ".claude",
    ".codex",
    ".cc-switch",
    ".local",
    "node_modules",
    "target",
    "build",
    "dist",
    "tmp",
    "temp",
    "__pycache__",
    ".venv",
    "venv",
];

/// True when a workspace-relative path is under a WATCH_IGNORE directory
/// (or a user-configured `ui.explorer_ignore` name). Mirrors the Explorer
/// listing ignore: any path component may be a dependency/cache/build/state
/// directory, so nested `src/node_modules/...` is also suppressed instead of
/// reloading the tree on every dev-server write.
fn is_watch_ignored(relative: &str, extra_ignore: &[String]) -> bool {
    relative
        .split('/')
        .any(|part| WATCH_IGNORE.contains(&part) || extra_ignore.iter().any(|n| n == part))
        || is_temp_file(relative)
}

/// Detect atomic-write / editor temp files. Tools write `report.md.tmp.1234`
/// (or `report.md.tmp`, `report.md~`, `.#report.md`, `report.md.swp`) and then
/// rename over the real file; without this the watcher would surface every
/// transient temp as an unattributed change in the Artifacts panel even though
/// the file never persists in the tree. Matches the Explorer listing ignore so
/// both stay in sync.
fn is_temp_file(relative: &str) -> bool {
    let name = relative.rsplit('/').next().unwrap_or(relative);
    if name.is_empty() {
        return false;
    }
    // `foo.tmp.1234` / `foo.tmp` / `foo.temp` (and case variants).
    let lower = name.to_ascii_lowercase();
    if lower.contains(".tmp.") || lower.ends_with(".tmp") || lower.ends_with(".temp") {
        return true;
    }
    // Editor/backup artifacts: vim `file~`/`.swp`, emacs `.#file`, atomic writer
    // `.#foo`, `~$foo` (Office lock files).
    name.ends_with('~')
        || name.ends_with(".swp")
        || name.ends_with(".swo")
        || name.starts_with(".#")
        || name.starts_with("~$")
}

/// Classify ONE changed path into a stable change type.
///
/// 2026-08-28 manual test ("mv a b"): a rename arrives as TWO events —
/// `Name(From)` carrying the OLD path and `Name(To)` the NEW (or one `Both`
/// event with both paths). Classifying the old path as "renamed" is wrong:
/// it no longer exists — its honest type is "deleted". Only the NEW path is
/// "renamed".
fn change_type_of_path(kind: &EventKind, index: usize, total: usize) -> &'static str {
    use notify::event::*;
    match kind {
        EventKind::Create(_) => "created",
        EventKind::Remove(_) => "deleted",
        EventKind::Modify(ModifyKind::Name(role)) => match role {
            RenameMode::From => "deleted",
            RenameMode::To => "renamed",
            RenameMode::Both => {
                if total == 2 && index == 0 {
                    "deleted"
                } else {
                    "renamed"
                }
            }
            _ => "renamed",
        },
        EventKind::Modify(_) => "modified",
        _ => "changed",
    }
}

/// O9-反馈 #8 (2026-09-02): atomic-write (temp rename) tracker.
///
/// Agents (claude/codex) save files via `write temp -> rename over the real
/// name`. notify reports the rename-From carrying the TEMP path (which
/// `is_temp_file` filters) and the rename-To carrying the REAL path — the
/// orphan To classified as "renamed", putting a false "⇄ 移动" badge on a
/// brand-new file. Remember the filtered temp-From; a rename-To arriving
/// within the window is a file BIRTH ("created"). A real `mv a b` has its
/// From NOT filtered (no marker is set), so it stays "renamed".
#[derive(Debug, Default)]
struct TempRenameTracker {
    at: Option<std::time::Instant>,
}

impl TempRenameTracker {
    /// A rename-From whose path was dropped by the temp filter just fired.
    fn note_temp_from(&mut self) {
        self.at = Some(std::time::Instant::now());
    }

    /// Reclassify a rename-To: "created" when it completes a filtered
    /// temp-rename (consumes the marker); otherwise the raw type stands.
    fn classify_to(&mut self, raw: &'static str) -> &'static str {
        match self.at {
            Some(t) if t.elapsed() < std::time::Duration::from_millis(1000) => {
                self.at = None;
                "created"
            }
            _ => raw,
        }
    }
}

/// Best-effort target kind. We only need this reliably for newly-created
/// directories so the frontend can list their children immediately.
fn change_kind_of(kind: &EventKind) -> &'static str {
    use notify::event::*;
    match kind {
        EventKind::Create(CreateKind::Folder) => "dir",
        EventKind::Create(_) => "file",
        EventKind::Modify(ModifyKind::Name(_)) | EventKind::Modify(_) => "file",
        EventKind::Remove(_) => "file",
        _ => "unknown",
    }
}

/// Compute the workspace-relative path of a changed path.
///
/// notify may report extended-length Windows verbatim paths, or paths
/// with different case/prefixes than the workspace string. Prefer the lexical
/// component diff; if the prefixes do not match, retry with both sides
/// canonicalized (the changed target usually still exists at event time).
fn relative_of(workspace: &Path, path: &Path) -> Option<String> {
    let ws = pathdiff(workspace, path).or_else(|| {
        let cws = fs::canonicalize(workspace).ok()?;
        let cpath = fs::canonicalize(path).ok()?;
        pathdiff(&cws, &cpath)
    })?;
    if ws.is_empty() {
        return None; // the workspace root itself
    }
    Some(ws.replace('\\', "/"))
}

/// Minimal `pathdiff`: relative path from `base` to `target`, only when
/// `target` is strictly inside `base` (component-wise). Returns None for the
/// root itself and for any path outside the base.
fn pathdiff(base: &Path, target: &Path) -> Option<String> {
    let b = base.components().collect::<Vec<_>>();
    let t = target.components().collect::<Vec<_>>();
    if t.len() <= b.len() {
        return None;
    }
    if b != t[..b.len()] {
        return None; // different prefix → outside the base
    }
    Some(
        t[b.len()..]
            .iter()
            .map(|c| c.as_os_str().to_string_lossy().into_owned())
            .collect::<Vec<_>>()
            .join("/"),
    )
}

/// b19 fix: frontend event for a new/modified provider transcript under the
/// DATA ROOT (the workspace watcher can never see these — transcripts live
/// outside the workspace tree). Payload: `{ workspace }`.
pub const CONVERSATION_ACTIVITY_EVENT: &str = "conversation://activity";

#[derive(Debug, Clone, Serialize)]
pub struct ConversationActivity {
    pub workspace: String,
}

/// Provider transcript dirs under the DATA ROOT (never the workspace):
/// `<data-root>/workspaces/<hash>/claude/projects` and
/// `<data-root>/workspaces/<hash>/codex/sessions` — the exact layout
/// `application/conversation.py::_workspace_dir` + `_scan_agent_dir` scan.
/// Resolution is read-only; a bad override/overlap returns None (best-effort).
fn conversation_watch_paths(workspace: &Path) -> Option<(PathBuf, Vec<PathBuf>)> {
    let resolved = crate::data_root::resolve_data_root(workspace).ok()?;
    let dirs = vec![
        resolved.workspace_dirs["claude"].join("projects"),
        resolved.workspace_dirs["codex"].join("sessions"),
    ];
    Some((resolved.root, dirs))
}

/// Path key for lexical containment: forward slashes, verbatim prefix
/// stripped, case-folded on Windows (notify reports OS casing).
fn normalized_path_key(path: &Path) -> String {
    let raw = path.to_string_lossy().replace('\\', "/");
    let key = crate::data_root::strip_verbatim(&raw);
    if cfg!(windows) {
        key.to_ascii_lowercase()
    } else {
        key
    }
}

/// Strictly-inside test (component-wise).
fn path_is_inside(base: &Path, target: &Path) -> bool {
    let base = normalized_path_key(base);
    let target = normalized_path_key(target);
    target.len() > base.len()
        && target.starts_with(&base)
        && target.as_bytes().get(base.len()) == Some(&b'/')
}

/// A `.jsonl` file directly or nested under one of the transcript dirs.
fn is_conversation_transcript(dirs: &[PathBuf], path: &Path) -> bool {
    path.extension()
        .and_then(|ext| ext.to_str())
        .is_some_and(|ext| ext.eq_ignore_ascii_case("jsonl"))
        && dirs.iter().any(|dir| path_is_inside(dir, path))
}

/// Closest existing ancestor of `path` at or below `boundary`. Watching a
/// not-yet-created `claude/projects`/`codex/sessions` must never escalate to
/// `%LOCALAPPDATA%`: the data root is the ceiling. `None` when the boundary
/// itself does not exist (nothing under it can be written yet).
fn nearest_existing_ancestor(path: &Path, boundary: &Path) -> Option<PathBuf> {
    let mut cur = path.to_path_buf();
    loop {
        if cur.exists() {
            return Some(cur);
        }
        if cur == boundary {
            return None;
        }
        match cur.parent() {
            Some(parent) if parent != cur => cur = parent.to_path_buf(),
            _ => return None,
        }
    }
}

/// Collapse roots nested inside another so overlapping recursive watches do
/// not deliver the same transcript write twice.
fn dedupe_watch_roots(roots: Vec<PathBuf>) -> Vec<PathBuf> {
    let mut kept: Vec<PathBuf> = Vec::new();
    for root in roots {
        if kept.iter().any(|k| k == &root || path_is_inside(k, &root)) {
            continue;
        }
        kept.retain(|k| !path_is_inside(&root, k));
        kept.push(root);
    }
    kept
}

/// Dedicated data-root watcher (b19 fix). Emits `conversation://activity`
/// (debounced) whenever a provider CLI writes a `.jsonl` under this
/// workspace's `claude/projects/` or `codex/sessions/`. Best-effort: if the
/// data root cannot be resolved or watched the workspace watcher still works.
pub struct ConversationWatcher {
    _watcher: RecommendedWatcher,
    _handle: std::thread::JoinHandle<()>,
    stop: Arc<Mutex<bool>>,
}

impl ConversationWatcher {
    fn start(app: AppHandle, workspace: &Path) -> Result<Option<Self>, WorkbenchError> {
        let Some((data_root, dirs)) = conversation_watch_paths(workspace) else {
            return Ok(None);
        };
        let roots = dedupe_watch_roots(
            dirs.iter()
                .filter_map(|dir| nearest_existing_ancestor(dir, &data_root))
                .collect(),
        );
        if roots.is_empty() {
            return Ok(None);
        }

        let targets = dirs;
        let (raw_tx, raw_rx) = mpsc::sync_channel::<()>(RAW_CHANNEL_CAP);
        let mut watcher = notify::recommended_watcher(move |res: Result<Event, notify::Error>| {
            let Ok(event) = res else {
                return;
            };
            // Births, in-place appends/rewrites and deletions all change the
            // Work Records projection.
            if !matches!(
                event.kind,
                EventKind::Create(_) | EventKind::Modify(_) | EventKind::Remove(_)
            ) {
                return;
            }
            if event
                .paths
                .iter()
                .any(|path| is_conversation_transcript(&targets, path))
            {
                let _ = raw_tx.try_send(());
            }
        })
        .map_err(|e| WorkbenchError::settings_error().with_detail(format!("notify: {e}")))?;

        let mut watched = false;
        for root in &roots {
            if watcher.watch(root, RecursiveMode::Recursive).is_ok() {
                watched = true;
            }
        }
        if !watched {
            return Ok(None);
        }

        let stop = Arc::new(Mutex::new(false));
        let stop_loop = Arc::clone(&stop);
        let workspace_label = workspace.to_string_lossy().to_string();
        let handle = std::thread::spawn(move || {
            conversation_debounce_loop(app, workspace_label, raw_rx, stop_loop);
        });
        Ok(Some(ConversationWatcher {
            _watcher: watcher,
            _handle: handle,
            stop,
        }))
    }

    fn dispose(&self) {
        *self.stop.lock().unwrap() = true;
    }
}

/// Coalesce a burst of transcript writes into one activity event.
fn conversation_debounce_loop(
    app: AppHandle,
    workspace: String,
    rx: mpsc::Receiver<()>,
    stop: Arc<Mutex<bool>>,
) {
    let mut pending: Option<std::time::Instant> = None;
    loop {
        if *stop.lock().unwrap() {
            return;
        }
        let mut received = false;
        while rx.try_recv().is_ok() {
            received = true;
        }
        if received {
            pending = Some(std::time::Instant::now());
        }
        if let Some(started) = pending {
            if started.elapsed() >= DEBOUNCE {
                pending = None;
                let _ = app.emit(
                    CONVERSATION_ACTIVITY_EVENT,
                    ConversationActivity {
                        workspace: workspace.clone(),
                    },
                );
            }
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// b7 / D-11: the cc-switch management folder is the single source of truth for
/// skills. cc-switch has no native watch, so this watcher emits a debounced
/// batch of changed skill-folder ids; the frontend then asks the container
/// adapter to reconcile + `skills sync` (one-way into Claude/Codex).
pub const EXTENSIONS_MANAGEMENT_CHANGED_EVENT: &str = "extensions://management-changed";

#[derive(Debug, Clone, Serialize)]
pub struct ManagementFolderChanged {
    pub workspace: String,
    pub ids: Vec<String>,
    /// Overflow or a non-folder event: reconcile the whole management folder.
    pub full: bool,
}

/// `<data-root>/workspaces/<hash>/cc-switch` and its `skills/` subtree — never
/// the workspace. Watching the parent lets a deleted/recreated `skills/` root
/// degrade to a full reconcile; DB/WAL writes are filtered out by path.
fn management_paths(workspace: &Path) -> Option<(PathBuf, PathBuf)> {
    let resolved = crate::data_root::resolve_data_root(workspace).ok()?;
    let config_dir = resolved.workspace_dirs.get("cc-switch")?.clone();
    let skills_root = config_dir.join("skills");
    Some((config_dir, skills_root))
}

/// First path component under the skills root = managed skill folder name.
fn management_skill_id(skills_root: &Path, path: &Path) -> Option<String> {
    if !path_is_inside(skills_root, path) {
        return None;
    }
    let rel = path.strip_prefix(skills_root).ok()?;
    let first = rel.components().next()?;
    match first {
        std::path::Component::Normal(name) => Some(name.to_string_lossy().into_owned()),
        _ => None,
    }
}

struct ManagementFolderWatcher {
    _watcher: RecommendedWatcher,
    _handle: std::thread::JoinHandle<()>,
    stop: Arc<Mutex<bool>>,
}

impl ManagementFolderWatcher {
    fn start(app: AppHandle, workspace: &Path) -> Result<Option<Self>, WorkbenchError> {
        let Some((config_dir, skills_root)) = management_paths(workspace) else {
            return Ok(None);
        };
        if fs::create_dir_all(&skills_root).is_err() {
            return Ok(None);
        }
        let targets = skills_root.clone();
        let watched_root = config_dir;
        let (raw_tx, raw_rx) = mpsc::sync_channel::<(String, bool)>(RAW_CHANNEL_CAP);
        let mut watcher = notify::recommended_watcher(move |res: Result<Event, notify::Error>| {
            let Ok(event) = res else {
                return;
            };
            if !matches!(
                event.kind,
                EventKind::Create(_) | EventKind::Modify(_) | EventKind::Remove(_)
            ) {
                return;
            }
            for path in &event.paths {
                if normalized_path_key(path) == normalized_path_key(&targets) {
                    // The skills root itself vanished/was recreated: reconcile all.
                    let _ = raw_tx.try_send((String::new(), true));
                    continue;
                }
                if let Some(id) = management_skill_id(&targets, path) {
                    if raw_tx.try_send((id, false)).is_err() {
                        // Channel full: reconcile everything instead of dropping.
                        let _ = raw_tx.try_send((String::new(), true));
                    }
                }
            }
        })
        .map_err(|e| WorkbenchError::settings_error().with_detail(format!("notify: {e}")))?;
        watcher
            .watch(&watched_root, RecursiveMode::Recursive)
            .map_err(|e| {
                WorkbenchError::settings_error().with_detail(format!("watch: {e}"))
            })?;

        let stop = Arc::new(Mutex::new(false));
        let stop_loop = Arc::clone(&stop);
        let workspace_label = workspace.to_string_lossy().to_string();
        let handle = std::thread::spawn(move || {
            management_debounce_loop(app, workspace_label, raw_rx, stop_loop);
        });
        Ok(Some(ManagementFolderWatcher {
            _watcher: watcher,
            _handle: handle,
            stop,
        }))
    }

    fn dispose(&self) {
        *self.stop.lock().unwrap() = true;
    }
}

fn management_debounce_loop(
    app: AppHandle,
    workspace: String,
    rx: mpsc::Receiver<(String, bool)>,
    stop: Arc<Mutex<bool>>,
) {
    let mut pending: Option<std::time::Instant> = None;
    let mut ids: BTreeSet<String> = BTreeSet::new();
    let mut full = false;
    loop {
        if *stop.lock().unwrap() {
            return;
        }
        let mut received = false;
        while let Ok((id, overflow)) = rx.try_recv() {
            received = true;
            if overflow || id.is_empty() {
                full = true;
            } else {
                ids.insert(id);
            }
        }
        if received {
            pending = Some(std::time::Instant::now());
        }
        if let Some(started) = pending {
            if started.elapsed() >= DEBOUNCE {
                pending = None;
                let _ = app.emit(
                    EXTENSIONS_MANAGEMENT_CHANGED_EVENT,
                    ManagementFolderChanged {
                        workspace: workspace.clone(),
                        ids: std::mem::take(&mut ids).into_iter().collect(),
                        full: std::mem::replace(&mut full, false),
                    },
                );
            }
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// A running workspace watcher. Dropping it stops watching (dispose).
pub struct WorkspaceWatcher {
    _watcher: RecommendedWatcher,
    _handle: std::thread::JoinHandle<()>,
    /// b19 fix: transcripts live under the DATA ROOT, not the workspace.
    conversation: Option<ConversationWatcher>,
    /// b7 / D-11: cc-switch management-folder watcher (data root).
    management: Option<ManagementFolderWatcher>,
    stop: Arc<Mutex<bool>>,
    app: AppHandle,
}

impl WorkspaceWatcher {
    /// Start watching `workspace`. Change batches are emitted to the frontend
    /// as `workspace://changed`; overflow marks `workspace://stale`.
    /// `extra_ignore` is the user-configured `ui.explorer_ignore` set.
    pub fn start(app: AppHandle, workspace: &Path, extra_ignore: Vec<String>) -> Result<Self, WorkbenchError> {
        let ws = workspace.to_path_buf();
        let ws_closure = ws.clone();
        let app_clone = app.clone();
        let extra_closure = extra_ignore;
        let (raw_tx, raw_rx) = mpsc::sync_channel::<(String, String, String)>(RAW_CHANNEL_CAP);

        // O9-反馈 #8: see TempRenameTracker — temp-From/real-To pairs from
        // atomic writes must surface as "created", never "renamed".
        let mut temp_renames = TempRenameTracker::default();

        let mut watcher = notify::recommended_watcher(move |res: Result<Event, notify::Error>| {
            let event = match res {
                Ok(e) => e,
                Err(_) => return,
            };
            use notify::event::{EventKind, ModifyKind, RenameMode};
            let change_kind = change_kind_of(&event.kind).to_string();
            let total_paths = event.paths.len();
            for (path_index, path) in event.paths.into_iter().enumerate() {
                let mut change_type =
                    change_type_of_path(&event.kind, path_index, total_paths).to_string();
                let Some(rel) = relative_of(&ws_closure, &path) else {
                    continue;
                };
                // O9-反馈 #8: classify the rename halves BEFORE the ignore
                // filter drops them — the temp half never reaches the send.
                let (from_half, to_half) = match &event.kind {
                    EventKind::Modify(ModifyKind::Name(RenameMode::From)) => (true, false),
                    EventKind::Modify(ModifyKind::Name(RenameMode::To)) => (false, true),
                    EventKind::Modify(ModifyKind::Name(RenameMode::Both)) => {
                        (path_index == 0, total_paths == 2 && path_index == 1)
                    }
                    _ => (false, false),
                };
                if from_half && is_temp_file(&rel) {
                    temp_renames.note_temp_from();
                }
                if to_half && change_type == "renamed" {
                    change_type = temp_renames.classify_to("renamed").to_string();
                }
                if is_watch_ignored(&rel, &extra_closure) {
                    continue; // dependency/build noise must not reload the tree
                }
                if raw_tx
                    .try_send((rel, change_type.clone(), change_kind.clone()))
                    .is_err()
                {
                    // Channel full: overflow. Send a sentinel so the batcher
                    // marks stale (bounded rescan) instead of dropping silently.
                    let _ = raw_tx.try_send((
                        "\0overflow".to_string(),
                        "overflow".to_string(),
                        String::new(),
                    ));
                }
            }
        })
        .map_err(|e| {
            WorkbenchError::settings_error().with_detail(format!("notify: {e}"))
        })?;
        watcher
            .watch(&ws, RecursiveMode::Recursive)
            .map_err(|e| {
                WorkbenchError::settings_error().with_detail(format!("watch: {e}"))
            })?;

        let stop = Arc::new(Mutex::new(false));
        let stop_clone = stop.clone();
        let ws_label = ws.to_string_lossy().to_string();
        let handle = std::thread::spawn(move || {
            debounce_loop(app_clone, ws_label, raw_rx, stop_clone);
        });

        // b19 fix: the workspace watcher only sees the user tree; a provider
        // CLI writes transcripts under the data root. Best-effort second
        // watcher emits `conversation://activity` for those writes.
        let conversation = ConversationWatcher::start(app.clone(), &ws).ok().flatten();
        // b7 / D-11: the cc-switch management folder also lives under the data
        // root; incremental changes trigger the adapter's one-way sync.
        let management = ManagementFolderWatcher::start(app.clone(), &ws).ok().flatten();

        Ok(WorkspaceWatcher {
            _watcher: watcher,
            _handle: handle,
            conversation,
            management,
            stop,
            app,
        })
    }

    /// Stop the watcher (also happens on drop).
    pub fn dispose(&self) {
        *self.stop.lock().unwrap() = true;
        if let Some(conversation) = &self.conversation {
            conversation.dispose();
        }
        if let Some(management) = &self.management {
            management.dispose();
        }
    }
}

fn debounce_loop(
    app: AppHandle,
    workspace: String,
    rx: mpsc::Receiver<(String, String, String)>,
    stop: Arc<Mutex<bool>>,
) {
    let mut batcher = ChangeBatcher::default();
    let mut revision: u64 = 0;
    let mut pending: Option<std::time::Instant> = None;

    loop {
        if *stop.lock().unwrap() {
            return;
        }
        // Non-blocking drain of the raw channel.
        let mut received = 0;
        while let Ok((path, change_type, change_kind)) = rx.try_recv() {
            received += 1;
            if path == "\0overflow" {
                batcher.mark_overflow();
            } else {
                batcher.push(path, change_type, change_kind);
            }
            if received >= MAX_BATCH {
                break;
            }
        }

        let should_flush = if received > 0 {
            pending = Some(std::time::Instant::now());
            false
        } else if let Some(started) = pending {
            started.elapsed() >= DEBOUNCE
        } else {
            false
        };

        if should_flush || (received >= MAX_BATCH) {
            pending = None;
            let mut batch = batcher.drain(revision);
            batch.workspace = workspace.clone();
            revision = revision.wrapping_add(1);
            if !batch.changes.is_empty() || batch.overflow {
                let _ = app.emit("workspace://changed", &batch);
                if batch.overflow {
                    let _ = app.emit("workspace://stale", &batch);
                }
            }
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// Bounded rescan: re-list the workspace root (the frontend store re-fetches).
/// Returns the fresh root listing; marks the prior state stale until then.
#[tauri::command]
pub async fn workspace_rescan(app: AppHandle, workspace: String) -> Result<(), WorkbenchError> {
    let _ = app.emit("workspace://rescanning", &workspace);
    // The frontend re-lists the root; this command exists so a watcher-triggered
    // stale state has an explicit "refresh now" path.
    Ok(())
}

/// Managed watcher lifetime so start/stop are idempotent across sessions.
#[derive(Default)]
pub struct WatcherState(pub std::sync::Mutex<Option<WatcherKind>>);

/// R3 (D-9): the watcher is dual-path — local notify (unchanged, B-05 stable
/// surface) or the remote fs.change stream; both feed the SAME debounce loop
/// and emit the same frontend events.
pub enum WatcherKind {
    Local(WorkspaceWatcher),
    Remote(RemoteWatcher),
}

impl WatcherKind {
    pub fn dispose(&self) {
        match self {
            WatcherKind::Local(w) => w.dispose(),
            WatcherKind::Remote(w) => w.dispose(),
        }
    }
}

fn remote_event_relative_path(root: &str, abs_path: &str) -> Option<String> {
    let root = root.replace('\\', "/").trim_end_matches('/').to_string();
    let abs = abs_path.replace('\\', "/");
    abs.strip_prefix(&format!("{root}/")).map(str::to_string)
}

/// Remote watcher: fs.watch over the pooled serve session; every fs.change
/// batch is projected into the local raw-channel vocabulary and rides the
/// SAME debounce_loop the notify path uses — batching, ignore semantics,
/// sticky-created and overflow handling are shared, not duplicated.
pub struct RemoteWatcher {
    stop: Arc<Mutex<bool>>,
    _pump: tokio::task::JoinHandle<()>,
}

impl RemoteWatcher {
    pub fn start(
        app: AppHandle,
        target: crate::cli::SshTarget,
        workspace: String,
        extra_ignore: Vec<String>,
    ) -> Result<Self, WorkbenchError> {
        let (tx, rx) = mpsc::sync_channel::<(String, String, String)>(RAW_CHANNEL_CAP);
        let stop = Arc::new(Mutex::new(false));
        let stop_loop = Arc::clone(&stop);
        let ws_emit = workspace.clone();
        let app_emit = app.clone();
        std::thread::spawn(move || debounce_loop(app_emit, ws_emit, rx, stop_loop));

        // Pump: fs.watch op + subscribe BEFORE the op (no lost early events),
        // then project every fs.change batch into the raw vocabulary.
        // F2-B field #1: RESILIENT — the pooled session's death is normal
        // operation since D-10 (cli_op evicts + respawns on transport
        // errors), and the old pump exited forever on the first miss
        // (files then only appeared on manual refresh). The pump now
        // re-attaches (re-acquire session, re-issue fs.watch) with bounded
        // backoff; a genuinely broken/unsupported remote still gives up and
        // the frontend falls back to polling.
        let pump_ws = workspace.clone();
        let pump_stop = Arc::clone(&stop);
        let pump = tokio::spawn(async move {
            let pool = crate::serve::global_pool();
            let root = pump_ws.replace('\\', "/").trim_end_matches('/').to_string();
            let mut attempt: u32 = 0;
            'attach: loop {
                if *pump_stop.lock().unwrap() {
                    break;
                }
                if attempt > 0 {
                    // 2s → 4s → 8s → 16s (capped), stop-aware ticks.
                    let wait_ms = 1000u64 << attempt.min(4);
                    let mut slept = 0u64;
                    while slept < wait_ms {
                        if *pump_stop.lock().unwrap() {
                            break 'attach;
                        }
                        tokio::time::sleep(std::time::Duration::from_millis(500)).await;
                        slept += 500;
                    }
                }
                let session = match crate::serve::pooled_session(pool, &target).await {
                    Ok(s) => s,
                    Err(_) => {
                        if attempt >= 5 { break; }
                        attempt += 1;
                        continue;
                    }
                };
                let mut events = session.subscribe_event("fs.change");
                if crate::serve::fs_op(pool, &target, "fs.watch",
                                       &serde_json::json!({ "root": root })).await.is_err() {
                    if attempt >= 5 { break; } // persistent/unsupported — polling fallback
                    attempt += 1;
                    // The pooled session is the likely suspect: evict so the
                    // next round rides a fresh connection.
                    crate::serve::evict_session(pool, &target).await;
                    continue;
                }
                attempt = 0; // healthy attach — reset the backoff
                while let Some(data) = events.recv().await {
                    if *pump_stop.lock().unwrap() {
                        break 'attach;
                    }
                    let Some(paths) = data.get("paths").and_then(|v| v.as_array()) else {
                        continue;
                    };
                    for p in paths {
                        let abs = p.get("path").and_then(|v| v.as_str()).unwrap_or_default().replace('\\', "/");
                        let change = p.get("change").and_then(|v| v.as_str()).unwrap_or("modified");
                        let kind = p.get("kind").and_then(|v| v.as_str()).unwrap_or("file");
                        let Some(rel) = remote_event_relative_path(&root, &abs) else {
                            continue;
                        };
                        let name = rel.rsplit('/').next().unwrap_or_default().to_string();
                        // Same filter as the local notify callback — ignore-set
                        // names never surface as changes.
                        if is_watch_ignored(&rel, &extra_ignore) {
                            continue;
                        }
                        if tx.send((rel, change.to_string(), kind.to_string())).is_err() {
                            break 'attach; // debounce loop gone
                        }
                    }
                }
                // Event channel closed: the session died mid-flight — evict
                // the stale pool entry and re-attach on a fresh connection.
                crate::serve::evict_session(pool, &target).await;
                attempt += 1;
            }
            // Pump ending: unwatch best-effort.
            let _ = crate::serve::fs_op(pool, &target, "fs.unwatch",
                                        &serde_json::json!({ "root": root })).await;
        });

        Ok(RemoteWatcher { stop, _pump: pump })
    }

    pub fn dispose(&self) {
        *self.stop.lock().unwrap() = true;
    }
}

/// Start watching a workspace (replaces any prior watcher).
#[tauri::command]
pub async fn workspace_watch_start(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
) -> Result<(), WorkbenchError> {
    // Read the user-configured explorer ignores so the watcher does not emit
    // noise under them (mirrors the Explorer listing ignore set).
    let extra_ignore = match crate::session::config_dir(&app) {
        Ok(dir) => match crate::settings::load_settings_document(&dir) {
            Ok(doc) => doc.ui.explorer_ignore,
            Err(_) => Vec::new(),
        },
        Err(_) => Vec::new(),
    };
    // R3 (D-9): dual path — remote targets watch via fs.change over the
    // pooled serve session; local keeps the notify watcher bit-for-bit.
    let watcher = match crate::target::resolve_target_for_workspace(&app, &window, &workspace).await? {
        crate::cli::CliTarget::Remote(target) => WatcherKind::Remote(
            RemoteWatcher::start(app.clone(), target, workspace.clone(), extra_ignore)?,
        ),
        crate::cli::CliTarget::Local(_) => WatcherKind::Local(
            WorkspaceWatcher::start(app.clone(), Path::new(&workspace), extra_ignore)?,
        ),
    };
    let state = app.state::<WatcherState>();
    let mut guard = state.0.lock().unwrap();
    if let Some(old) = guard.take() {
        old.dispose();
    }
    *guard = Some(watcher);
    Ok(())
}

/// Stop watching (dispose). Idempotent.
#[tauri::command]
pub async fn workspace_watch_stop(app: AppHandle) -> Result<(), WorkbenchError> {
    let state = app.state::<WatcherState>();
    let mut guard = state.0.lock().unwrap();
    if let Some(w) = guard.take() {
        w.dispose();
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn remote_event_paths_normalize_windows_separators() {
        assert_eq!(
            remote_event_relative_path("C:/Users/admin", "C:\\Users\\admin\\new.txt"),
            Some("new.txt".to_string())
        );
        assert_eq!(
            remote_event_relative_path("C:/Users/admin", "C:/Users/admin/sub/new.txt"),
            Some("sub/new.txt".to_string())
        );
        assert_eq!(remote_event_relative_path("/ws", "/other/new.txt"), None);
    }

    #[test]
    fn management_skill_id_is_the_first_folder_component() {
        let root = Path::new("/data/ws/cc-switch/skills");
        assert_eq!(
            management_skill_id(root, Path::new("/data/ws/cc-switch/skills/foo/SKILL.md")),
            Some("foo".to_string())
        );
        assert_eq!(
            management_skill_id(root, Path::new("/data/ws/cc-switch/skills/foo")),
            Some("foo".to_string())
        );
        // DB/WAL writes next to the skills root must not trigger a sync loop.
        assert_eq!(
            management_skill_id(root, Path::new("/data/ws/cc-switch/cc-switch.db-wal")),
            None
        );
        assert_eq!(management_skill_id(root, root), None);
    }

    #[test]
    fn batcher_dedups_and_reports_overflow() {
        let mut b = ChangeBatcher::default();
        b.push("a.md".into(), "created".into(), "file".into());
        // O9-反馈 #1b: birth is sticky — the followup write no longer
        // overwrites "created" (last-write-wins mislabeled agent files).
        b.push("a.md".into(), "modified".into(), "file".into());
        b.push("b.md".into(), "deleted".into(), "file".into());
        b.mark_overflow();
        let batch = b.drain(1);
        assert_eq!(batch.revision, 1);
        assert!(batch.overflow);
        assert!(batch.stale);
        assert_eq!(batch.changes.len(), 2);
        assert_eq!(batch.changes[0].relative_path, "a.md");
        assert_eq!(batch.changes[0].change_type, "created");
        assert_eq!(batch.changes[0].kind, "file");
        // drain clears; next drain is empty and no longer stale.
        let next = b.drain(2);
        assert!(next.changes.is_empty());
        assert!(!next.stale);
    }

    #[test]
    fn watch_ignore_matches_nested_components() {
        let extra: Vec<String> = Vec::new();
        assert!(is_watch_ignored("node_modules/x", &extra));
        assert!(is_watch_ignored("src/node_modules/x", &extra));
        assert!(is_watch_ignored("a/b/target/c", &extra));
        assert!(is_watch_ignored(".claude/settings.json", &extra));
        assert!(is_watch_ignored("a/.codex/x", &extra));
        assert!(!is_watch_ignored("src/lib/main.ts", &extra));
    }

    #[test]
    fn watch_ignore_merges_user_exclusions() {
        let extra = vec!["scratch".to_string(), "vendor".to_string()];
        assert!(is_watch_ignored("scratch/out.bin", &extra));
        assert!(is_watch_ignored("src/vendor/lib.js", &extra));
        assert!(!is_watch_ignored("src/lib/main.ts", &extra));
        assert!(is_watch_ignored("node_modules", &extra)); // built-in applies even when extra lacks it
    }

    #[test]
    fn watch_ignores_transient_temp_files() {
        let extra: Vec<String> = Vec::new();
        // Atomic-write temps the agent renames over the real file.
        assert!(is_watch_ignored("reports/result.md.tmp.1234", &extra));
        assert!(is_watch_ignored("reports/result.md.tmp", &extra));
        assert!(!is_temp_file("real~file.rs"));
        assert!(is_watch_ignored("src/app.py.temp", &extra));
        // Editor/backup artifacts.
        assert!(is_watch_ignored("src/main.ts~", &extra));
        assert!(is_watch_ignored("src/main.ts.swp", &extra));
        assert!(is_watch_ignored("src/.#main.ts", &extra));
        assert!(is_watch_ignored("~$report.docx", &extra));
        // Real files are NOT ignored.
        assert!(!is_watch_ignored("reports/result.md", &extra));
        assert!(!is_watch_ignored("src/templates/main.rs", &extra)); // dir name is fine
        assert!(!is_watch_ignored("src/important.template", &extra));
    }

    #[test]
    fn pathdiff_inside_and_outside() {
        let ws = std::path::Path::new("/ws");
        assert_eq!(pathdiff(ws, std::path::Path::new("/ws/src/a.md")), Some("src/a.md".into()));
        assert_eq!(pathdiff(ws, std::path::Path::new("/ws")), None); // root itself
        assert_eq!(pathdiff(ws, std::path::Path::new("/other/x")), None); // outside
    }

    #[test]
    fn change_type_classification() {
        use notify::event::*;
        assert_eq!(
            change_type_of_path(&EventKind::Create(CreateKind::File), 0, 1),
            "created"
        );
        // Rename roles: the OLD path (From) is a deletion, the NEW (To) is a
        // rename; a Both event splits by path index (2026-08-28 "mv" test).
        assert_eq!(
            change_type_of_path(&EventKind::Modify(ModifyKind::Name(RenameMode::From)), 0, 1),
            "deleted"
        );
        assert_eq!(
            change_type_of_path(&EventKind::Modify(ModifyKind::Name(RenameMode::To)), 0, 1),
            "renamed"
        );
        assert_eq!(
            change_type_of_path(
                &EventKind::Modify(ModifyKind::Name(RenameMode::Both)),
                0,
                2
            ),
            "deleted"
        );
        assert_eq!(
            change_type_of_path(
                &EventKind::Modify(ModifyKind::Name(RenameMode::Both)),
                1,
                2
            ),
            "renamed"
        );
        assert_eq!(
            change_type_of_path(&EventKind::Modify(ModifyKind::Data(DataChange::Any)), 0, 1),
            "modified"
        );
        assert_eq!(
            change_type_of_path(&EventKind::Remove(RemoveKind::File), 0, 1),
            "deleted"
        );
    }

    #[test]
    fn change_kind_classification() {
        use notify::event::*;
        assert_eq!(change_kind_of(&EventKind::Create(CreateKind::Folder)), "dir");
        assert_eq!(change_kind_of(&EventKind::Create(CreateKind::File)), "file");
        assert_eq!(change_kind_of(&EventKind::Modify(ModifyKind::Data(DataChange::Any))), "file");
    }

    // --- O9-反馈 #8 (2026-09-02): atomic-write temp renames read as created ---

    #[test]
    fn temp_rename_tracker_turns_paired_to_into_created() {
        // claude writes `report.md.tmp.1234` then renames it over
        // `report.md`: the temp From is filtered, the real To is a BIRTH.
        let mut t = TempRenameTracker::default();
        t.note_temp_from();
        assert_eq!(t.classify_to("renamed"), "created");
        // One marker serves one rename; an unpaired later To stays renamed.
        assert_eq!(t.classify_to("renamed"), "renamed");
    }

    #[test]
    fn temp_rename_tracker_marker_expires() {
        let mut t = TempRenameTracker::default();
        t.at = std::time::Instant::now()
            .checked_sub(std::time::Duration::from_secs(5));
        assert_eq!(t.classify_to("renamed"), "renamed");
    }

    #[test]
    fn temp_rename_tracker_without_marker_is_transparent() {
        // A real `mv a b`: From is NOT temp (never filtered, no marker), so
        // the To keeps its honest "renamed" classification.
        let mut t = TempRenameTracker::default();
        assert_eq!(t.classify_to("renamed"), "renamed");
    }

    // --- O9-反馈 #1b (2026-09-02): birth is sticky within a batch ---

    #[test]
    fn batcher_keeps_created_over_followup_writes() {
        // codex writes a new file as Create -> Modify(Data): "created" must
        // survive (last-write-wins mislabeled it "modified").
        let mut b = ChangeBatcher::default();
        b.push("report.md".into(), "created".into(), "file".into());
        b.push("report.md".into(), "modified".into(), "file".into());
        let batch = b.drain(0);
        assert_eq!(batch.changes[0].change_type, "created");
    }

    // --- b19 fix: conversation transcripts live under the DATA ROOT ---

    #[test]
    fn conversation_transcript_predicate_uses_data_root_dirs() {
        let ws_root = PathBuf::from("/data/aisc/workspaces/sha256-v1-abc");
        let dirs = vec![
            ws_root.join("claude").join("projects"),
            ws_root.join("codex").join("sessions"),
        ];
        // Nested claude transcripts (projects/<cwd>/<uuid>.jsonl) match.
        assert!(is_conversation_transcript(
            &dirs,
            &dirs[0].join("enc-cwd/session.jsonl")
        ));
        assert!(is_conversation_transcript(
            &dirs,
            &dirs[1].join("rollout-1.jsonl")
        ));
        // The workspace tree is a DIFFERENT root: `claude/projects/...` there
        // is not a transcript and must not trigger a push (the old bug).
        assert!(!is_conversation_transcript(
            &dirs,
            Path::new("/ws/claude/projects/abc.jsonl")
        ));
        // Temp/backup writes and non-JSONL files are ignored.
        assert!(!is_conversation_transcript(
            &dirs,
            &dirs[0].join("abc.jsonl.tmp")
        ));
        assert!(!is_conversation_transcript(
            &dirs,
            &dirs[0].join("notes.md")
        ));
    }

    #[test]
    fn nearest_existing_ancestor_is_bounded_by_the_data_root() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path().join("data");
        let target = root.join("workspaces/h/claude/projects");

        // Root itself missing: nothing under it can be watched yet.
        assert_eq!(nearest_existing_ancestor(&target, &root), None);

        fs::create_dir_all(&root).unwrap();
        assert_eq!(
            nearest_existing_ancestor(&target, &root),
            Some(root.clone())
        );

        fs::create_dir_all(&target).unwrap();
        assert_eq!(nearest_existing_ancestor(&target, &root), Some(target));
    }

    #[test]
    fn dedupe_watch_roots_drops_nested_roots() {
        let dir = PathBuf::from("/d/ws/h");
        let nested = dir.join("claude/projects");
        let sibling = PathBuf::from("/d/ws/other/codex/sessions");
        let roots = dedupe_watch_roots(vec![nested, dir.clone(), sibling.clone()]);
        assert_eq!(roots, vec![dir, sibling]);
    }

    #[test]
    fn path_containment_is_component_wise() {
        assert!(path_is_inside(
            Path::new("/d/ws/h/claude/projects"),
            Path::new("/d/ws/h/claude/projects/a.jsonl")
        ));
        // A sibling with a shared string prefix is not inside.
        assert!(!path_is_inside(
            Path::new("/d/ws/h/claude/projects"),
            Path::new("/d/ws/h/claude/projects2/a.jsonl")
        ));
        assert!(!path_is_inside(
            Path::new("/d/ws/h/claude/projects"),
            Path::new("/d/ws/h/claude/projects")
        ));
    }

    #[test]
    fn batcher_merge_table() {
        let cases: &[(&str, &str, &str)] = &[
            ("modified", "created", "created"), // delete+recreate
            ("created", "deleted", "deleted"),  // born then removed
            ("modified", "deleted", "deleted"),
            ("deleted", "created", "created"),
            ("renamed", "modified", "renamed"), // rename then write
            ("modified", "renamed", "renamed"),
            ("modified", "modified", "modified"),
        ];
        for (prev, next, want) in cases {
            assert_eq!(
                merge_change_type(prev, next).as_str(),
                *want,
                "merge({prev}, {next})"
            );
        }
    }
}
