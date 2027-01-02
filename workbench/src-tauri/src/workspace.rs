//! Workspace path containment (Stage 3, ART-05 / R3-01, R3-12).
//!
//! The authoritative gate before any file operation: the Workbench only ever
//! touches a target that resolves inside the canonical workspace, even across
//! symlinks / junctions / case / UNC. The Vue layer never holds a raw absolute
//! path for open/preview — it passes a workspace-relative path and Rust does
//! the containment here.
//!
//! Deleted/missing targets: we canonicalize the deepest existing ancestor
//! (which must be inside the workspace) and append the remaining components,
//! so a missing file cannot smuggle `..` or a symlink escape either.

use std::collections::HashMap;
use std::fs;
use std::path::{Component, Path, PathBuf};

use serde::Serialize;
use tauri::{AppHandle, Manager};

use crate::error::WorkbenchError;

/// Directories skipped by default in the Explorer (dependency/cache/build +
/// container-injected state — R3-04: a 100k-file fixture must not scan these
/// eagerly). Stage 7 note: fresh workspaces no longer gain
/// `.aisc`/`.claude`/`.codex`/`.cc-switch`/`.local` (they live in the data
/// root), but PRE-migration workspaces still have them and they must not
/// flood the tree or the unattributed projection.
const DEFAULT_IGNORE: &[&str] = &[
    ".git",
    ".aisc",
    ".claude",
    ".codex",
    ".cc-switch",
    ".local",
    // F2 (D-10): the container's project-level MCP registration (it lands in
    // the workspace via the /root/app mount). Never user content; never shown.
    ".mcp.json",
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

/// Per-entry bounded-read budget (bytes). D-11 (2.1.13) removed the
/// preview UI/command; the helper stays for future diff re-read reuse.
const PREVIEW_BUDGET: u64 = 512 * 1024;

/// A single Explorer tree node (lazy: children fetched on demand).
#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceNode {
    pub relative_path: String,
    pub name: String,
    pub kind: String, // "dir" | "file"
    pub expandable: bool,
    pub artifact_badges: Vec<String>,
    pub change_state: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceListResult {
    pub schema_version: u64,
    pub nodes: Vec<WorkspaceNode>,
    pub next_cursor: Option<String>,
    pub truncated: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspacePreviewResult {
    pub relative_path: String,
    pub media_type: String,
    pub size: u64,
    pub text: Option<String>,
    pub base64: Option<String>,
    pub truncated: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceCopyResult {
    pub relative_path: String,
    pub absolute_path: String,
}

const LIST_PAGE: usize = 200;

/// True when a name is in the default ignore set OR a user-configured extra
/// ignore set (the `ui.explorer_ignore` setting). The user set complements the
/// built-ins: e.g. a workspace that keeps `vendor/` or a scratch dir hidden.
fn is_ignored(name: &str, extra_ignore: &[String]) -> bool {
    is_temp_file(name) || DEFAULT_IGNORE.contains(&name) || extra_ignore.iter().any(|n| n == name)
}

/// Detect atomic-write / editor temp files (`report.md.tmp.1234`, `foo.tmp`,
/// `foo.temp`, `file~`, `.swp`, `.#file`, `~$lock`). These are transient
/// writes that tools rename over the real file; they must not pollute the tree
/// or the unattributed projection. Mirrors the watcher's `is_temp_file`.
fn is_temp_file(name: &str) -> bool {
    if name.is_empty() {
        return false;
    }
    let lower = name.to_ascii_lowercase();
    if lower.contains(".tmp.") || lower.ends_with(".tmp") || lower.ends_with(".temp") {
        return true;
    }
    name.ends_with('~')
        || name.ends_with(".swp")
        || name.ends_with(".swo")
        || name.starts_with(".#")
        || name.starts_with("~$")
}

/// Best-effort media type from the extension (text vs binary).
fn media_type_for(path: &Path) -> &'static str {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    match ext.as_str() {
        "md" | "markdown" | "txt" | "log" => "text/markdown",
        "json" => "application/json",
        "py" | "rs" | "ts" | "js" | "toml" | "yaml" | "yml" | "sh" | "css" | "html" | "vue"
        | "go" | "c" | "h" | "cpp" => "text/plain",
        "png" | "jpg" | "jpeg" | "gif" | "webp" | "svg" | "ico" => "image/*",
        "pdf" => "application/pdf",
        _ => "application/octet-stream",
    }
}

/// Lazy directory listing: one directory at a time, dirs first, stable sort,
/// paginated, ignoring common dependency/build dirs. Never recurses (R3-04).
/// `extra_ignore` is the user-configured `ui.explorer_ignore` set, merged with
/// the built-in defaults so both hide a path at any depth.
pub fn list_workspace(
    workspace: &Path,
    relative_dir: &str,
    cursor: usize,
    include_ignored: bool,
    extra_ignore: &[String],
) -> Result<WorkspaceListResult, WorkbenchError> {
    let dir = resolve_contained(workspace, relative_dir)?;
    if !dir.is_dir() {
        return Err(WorkbenchError::workspace_invalid().with_detail("not a directory"));
    }
    let entries = fs::read_dir(&dir)
        .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("read_dir: {e}")))?;

    let mut nodes: Vec<WorkspaceNode> = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if !include_ignored && is_ignored(&name, extra_ignore) {
            continue;
        }
        let path = entry.path();
        let is_dir = path.is_dir();
        let rel = if relative_dir.is_empty() {
            name.clone()
        } else {
            format!("{relative_dir}/{name}")
        };
        nodes.push(WorkspaceNode {
            relative_path: rel,
            name,
            kind: if is_dir { "dir".into() } else { "file".into() },
            expandable: is_dir,
            artifact_badges: Vec::new(),
            change_state: "unknown".into(),
        });
    }
    // Dirs first, then files; stable locale-ish sort (case-insensitive).
    nodes.sort_by(|a, b| {
        let a_dir = a.kind == "dir";
        let b_dir = b.kind == "dir";
        b_dir
            .cmp(&a_dir)
            .then_with(|| a.name.to_lowercase().cmp(&b.name.to_lowercase()))
            .then_with(|| a.name.cmp(&b.name))
    });

    let total = nodes.len();
    let page: Vec<WorkspaceNode> = nodes.into_iter().skip(cursor).take(LIST_PAGE).collect();
    let next_cursor = if cursor + page.len() < total {
        Some((cursor + page.len()).to_string())
    } else {
        None
    };
    Ok(WorkspaceListResult {
        schema_version: 1,
        nodes: page,
        next_cursor,
        truncated: total > LIST_PAGE,
    })
}

/// Resolve a contained target, requiring it to exist (file or dir).
fn resolve_existing(workspace: &Path, relative: &str) -> Result<PathBuf, WorkbenchError> {
    let target = resolve_contained(workspace, relative)?;
    if !target.exists() {
        return Err(WorkbenchError::workspace_invalid().with_detail("target does not exist"));
    }
    Ok(target)
}

// --- v2.1.7 S2: workspace "forget" (history entry + AISC data-root state) ---
//
// Plan docs/plans/2.1.7-dev-plans 02 §A: ONE backend command performs the
// whole destructive transaction — the frontend never chains removals or
// builds deletion paths itself. Identity is the canonical workspace path →
// workspace key → data-root resolver; the only deletable target is the
// resolver-returned `<data-root>/workspaces/<key>/` subtree. The user's
// on-disk workspace files are NEVER touched. Docker named toolchain volumes
// are NEVER deleted (D12): they are detected, listed, and left for the user.

/// Lease heartbeat freshness bound: 45s TTL (3 × 15s) + slack. A lease file
/// whose mtime is younger counts as a LIVE cross-instance owner and blocks
/// the forget (fail-closed; plan A-21728).
const FORGET_LEASE_FRESH_MS: u64 = 60_000;

/// Bounded retry for the quarantine rename. Windows hands back ACCESS_DENIED
/// (os error 5) / sharing violation (os error 32) while a just-stopped
/// container's bind mount / file watcher finishes tearing down.
const FORGET_RENAME_ATTEMPTS: usize = 5;
const FORGET_RENAME_RETRY_MS: u64 = 300;

/// Known per-workspace state categories under workspaces/<key>/. The preview
/// lists NAMES ONLY — never contents; secrets stay on disk until the purge.
const FORGET_CATEGORIES: &[&str] = &["claude", "codex", "cc-switch", "runtime", "toolchain"];

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ForgetPreview {
    pub workspace_path: String,
    pub workspace_key: String,
    /// Some(reason) when the workspace cannot be forgotten right now:
    /// "open-here" (this window holds it) | "lease-active" (another live
    /// instance). None = clear to proceed after user confirmation.
    pub blocked_reason: Option<String>,
    pub data_present: bool,
    pub categories: Vec<String>,
    /// Named toolchain volumes that would be KEPT (D12) — listed so the user
    /// can clean them manually; empty when none exist or the check was
    /// skipped (see warnings).
    pub named_volumes: Vec<String>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ForgetResult {
    pub workspace_key: String,
    pub history_removed: bool,
    pub data_removed: bool,
    /// Quarantine dir left behind when the purge failed. The history entry is
    /// already gone at that point, so the state is recoverable manually.
    pub quarantine_left: Option<String>,
    pub named_volumes_kept: Vec<String>,
    pub warnings: Vec<String>,
}

/// Shared gather: identity, target subtree, liveness, state categories.
struct ForgetGather {
    key: String,
    ws_dir: PathBuf,
    root: PathBuf,
    blocked_reason: Option<String>,
    data_present: bool,
    categories: Vec<String>,
    warnings: Vec<String>,
}

fn forget_gather(
    active_in_this_instance: &[String],
    path: &str,
    dirs_override: Option<(PathBuf, PathBuf)>,
) -> Result<ForgetGather, WorkbenchError> {
    let ws_path = Path::new(path);
    let canonical = crate::data_root::canonical_workspace_path(ws_path);
    let key = crate::data_root::workspace_hash_v1(ws_path);
    let (root, ws_dir) = match dirs_override {
        Some(pair) => pair,
        None => {
            let resolved = crate::data_root::resolve_data_root(ws_path)
                .map_err(|e| WorkbenchError::workspace_io().with_detail(e.message()))?;
            let ws_dir = resolved.workspace_dir();
            (resolved.root, ws_dir)
        }
    };

    // Liveness, fail-closed (plan §A.6): this instance's heartbeat beats…
    let mut blocked_reason = None;
    if active_in_this_instance
        .iter()
        .any(|a| a == path || a == &canonical || a == &key)
    {
        blocked_reason = Some("open-here".to_string());
    }
    let mut warnings = Vec::new();
    let lease_file = ws_dir.join("runtime-lease.json");
    if blocked_reason.is_none() && lease_file.exists() {
        let fresh = fs::metadata(&lease_file)
            .and_then(|m| m.modified())
            .map(|mtime| {
                // A future mtime (clock skew) reads as age 0 = fresh.
                mtime.elapsed().map(|d| d.as_millis() as u64).unwrap_or(0)
            })
            .map(|age| age < FORGET_LEASE_FRESH_MS)
            .unwrap_or(true); // unreadable lease file: fail-closed
        if fresh {
            blocked_reason = Some("lease-active".to_string());
        } else {
            warnings.push("stale-lease-file-removed-with-state".to_string());
        }
    }

    let data_present = ws_dir.is_dir();
    let mut categories = Vec::new();
    if data_present {
        if let Ok(rd) = fs::read_dir(&ws_dir) {
            let mut others = 0u32;
            for entry in rd.flatten() {
                let name = entry.file_name().to_string_lossy().to_string();
                if FORGET_CATEGORIES.contains(&name.as_str()) {
                    categories.push(name);
                } else if name != "runtime-lease.json" {
                    others += 1;
                }
            }
            if others > 0 {
                categories.push(format!("other:{others}"));
            }
        }
        categories.sort();
    }

    Ok(ForgetGather {
        key,
        ws_dir,
        root,
        blocked_reason,
        data_present,
        categories,
        warnings,
    })
}

/// Best-effort list of the workspace's named toolchain volumes (read-only;
/// D12 keeps them). Failure maps to Err so callers can surface a warning
/// instead of silently claiming "none".
fn named_toolchain_volumes(key: &str) -> Result<Vec<String>, String> {
    let mut cmd = std::process::Command::new("docker");
    cmd.args([
        "volume",
        "ls",
        "--filter",
        &format!("label=io.aisc.workspace-key={key}"),
        "--format",
        "{{.Name}}",
    ]);
    cmd.stdout(std::process::Stdio::piped());
    cmd.stderr(std::process::Stdio::null());
    cmd.stdin(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000 /* CREATE_NO_WINDOW */);
    }
    let out = cmd.output().map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(format!("docker volume ls exited {:?}", out.status.code()));
    }
    Ok(String::from_utf8_lossy(&out.stdout)
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .map(str::to_string)
        .collect())
}

fn forget_now_ms() -> u128 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0)
}

/// Windows container bind mounts / file watchers make the quarantine rename
/// fail with ACCESS_DENIED (os error 5) or a sharing violation (os error 32)
/// for a short window after the container is stopped. Only those are
/// transient enough to retry/degrade; every other rename failure hard-fails.
fn forget_rename_blocked(err: &std::io::Error) -> bool {
    matches!(err.kind(), std::io::ErrorKind::PermissionDenied)
        || matches!(err.raw_os_error(), Some(5) | Some(32))
}

/// The label keys queried before the rename. The state dir is path-only, but
/// D-2 labels containers with the machine-scoped identity, so a remote
/// workspace's containers carry a different bare hex key. Local/absent
/// machine keeps a single key (deduped).
fn forget_container_keys(path_only: &str, machine: Option<&str>, path: &str) -> Vec<String> {
    let machine_key = crate::data_root::workspace_key_for(Path::new(path), machine);
    let mut keys = vec![path_only.to_string()];
    if machine_key != path_only.strip_prefix("sha256-v1:").unwrap_or(path_only) {
        keys.push(machine_key);
    }
    keys
}

/// The transaction core, isolated from Tauri so tests drive it directly.
/// Order (plan §A.3-4): containment symlink check → quarantine rename
/// (same-volume, atomic) → history removal under its cross-process lock
/// (rollback the rename on ANY history failure) → purge the quarantine.
fn forget_execute(
    ws_dir: &Path,
    root: &Path,
    history_dir: &Path,
    path: &str,
    machine_name: Option<&str>,
    expected_revision: u64,
) -> Result<(ForgetResult, bool), WorkbenchError> {
    let io_err = |e: std::io::Error| WorkbenchError::workspace_io().with_detail(e.to_string());

    if fs::symlink_metadata(ws_dir)
        .map(|m| m.file_type().is_symlink())
        .unwrap_or(false)
    {
        // Reparse point at the subtree root: fail-closed (plan §A.2).
        return Err(WorkbenchError::workspace_invalid()
            .with_detail("workspace state dir is a symlink/reparse point — refusing"));
    }

    let mut warnings = Vec::new();
    let mut quarantine_left = None;
    let mut data_removed = false;

    let quarantine_target = if ws_dir.is_dir() {
        let q_dir = root.join(".quarantine");
        fs::create_dir_all(&q_dir).map_err(io_err)?;
        let name = ws_dir
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| "workspace".to_string());
        let target = q_dir.join(format!("{name}-{}", forget_now_ms()));
        // 2026-08-27 manual test ("bb"): closing a workspace and forgetting it
        // immediately can race the bind-mount handle teardown — Windows
        // returns a sharing violation (os error 32) or ACCESS_DENIED (os
        // error 5, 2026-12-11 "工位电脑") on the rename for a few hundred ms.
        // Bounded retry; transient exhaustion degrades instead of failing.
        let mut renamed = false;
        let mut last_err: Option<std::io::Error> = None;
        for attempt in 0..FORGET_RENAME_ATTEMPTS {
            match fs::rename(ws_dir, &target) {
                Ok(()) => {
                    renamed = true;
                    break;
                }
                Err(e) => {
                    if attempt + 1 == FORGET_RENAME_ATTEMPTS {
                        last_err = Some(e);
                    } else {
                        std::thread::sleep(std::time::Duration::from_millis(
                            FORGET_RENAME_RETRY_MS,
                        ));
                    }
                }
            }
        }
        if renamed {
            Some(target)
        } else {
            let err = last_err.unwrap_or_else(|| std::io::Error::other("rename failed"));
            if forget_rename_blocked(&err) {
                // Bounded retry exhausted: degrade instead of failing the whole
                // transaction. The history record is still removed; the state
                // dir stays in place for a later forget/cleanup to retry.
                warnings.push(format!(
                    "state-dir-rename-blocked: {err} (state kept at {})",
                    ws_dir.display()
                ));
                None
            } else {
                return Err(WorkbenchError::workspace_io().with_detail(format!(
                    "quarantine rename failed: {err}"
                )));
            }
        }
    } else {
        None
    };

    match crate::history::remove_workspace(history_dir, expected_revision, path, machine_name) {
        Ok((_rev, history_removed)) => {
            if let Some(q) = &quarantine_target {
                match fs::remove_dir_all(q) {
                    Ok(()) => data_removed = true,
                    Err(e) => {
                        quarantine_left = Some(q.to_string_lossy().to_string());
                        warnings.push(format!("quarantine purge failed: {e}"));
                    }
                }
            }
            Ok((
                ForgetResult {
                    workspace_key: String::new(), // filled by the caller
                    history_removed,
                    data_removed,
                    quarantine_left,
                    named_volumes_kept: Vec::new(),
                    warnings,
                },
                quarantine_target.is_some(),
            ))
        }
        Err(e) => {
            // Half-failure semantics: roll the quarantine back so the disk
            // returns to the pre-transaction state (plan §A.4). If even the
            // rollback fails the state stays safe in .quarantine — surface it.
            let rollback_note = match &quarantine_target {
                Some(q) if fs::rename(q, ws_dir).is_err() => format!(
                    " | quarantine rollback failed, state preserved at {}",
                    q.display()
                ),
                _ => String::new(),
            };
            Err(WorkbenchError::workspace_conflict().with_detail(format!("{e}{rollback_note}")))
        }
    }
}

/// Stop+remove AISC-OWNED containers bound to these workspace keys before the
/// state-dir rename. Ownership labels (io.aisc.managed + owner=workbench +
/// workspace-key) prove they are ours, and the lease-fresh check earlier
/// already blocks LIVE other instances — their heartbeats keep
/// runtime-lease.json fresh. What reaches here is an ORPHANED session: the
/// app died (e.g. a dev restart) so the lease went stale while the container
/// kept running, holding bind-mount handles that make the rename fail with
/// ACCESS_DENIED (2026-08-27 "bb", os error 5). The label value is the BARE
/// hex key (no sha256-v1: prefix — see the inspect evidence); D-2 adds the
/// machine-scoped key, so callers pass both and the ids are deduped.
fn forget_stop_owned_containers(keys: &[String]) -> Result<u32, String> {
    let run = |args: Vec<String>| -> Result<std::process::Output, String> {
        let mut cmd = std::process::Command::new("docker");
        cmd.args(&args);
        cmd.stdout(std::process::Stdio::piped());
        cmd.stderr(std::process::Stdio::null());
        cmd.stdin(std::process::Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x08000000 /* CREATE_NO_WINDOW */);
        }
        cmd.output().map_err(|e| e.to_string())
    };
    let mut ids: Vec<String> = Vec::new();
    for key in keys {
        let bare = key.strip_prefix("sha256-v1:").unwrap_or(key);
        let out = run(vec![
            "ps".into(),
            "-aq".into(),
            "--filter".into(),
            "label=io.aisc.managed=true".into(),
            "--filter".into(),
            format!("label=io.aisc.workspace-key={bare}"),
        ])?;
        if !out.status.success() {
            return Err(format!("docker ps exited {:?}", out.status.code()));
        }
        for id in String::from_utf8_lossy(&out.stdout)
            .lines()
            .map(str::trim)
            .filter(|l| !l.is_empty())
        {
            if !ids.iter().any(|seen| seen.as_str() == id) {
                ids.push(id.to_string());
            }
        }
    }
    let mut stopped = 0u32;
    for id in &ids {
        // Best-effort per container; a survivor surfaces via the rename's
        // own io error detail rather than aborting the whole transaction.
        let stop_ok = run(vec!["stop".into(), id.clone()])
            .map(|o| o.status.success())
            .unwrap_or(false);
        let rm_ok = run(vec!["rm".into(), id.clone()])
            .map(|o| o.status.success())
            .unwrap_or(false);
        if stop_ok && rm_ok {
            stopped += 1;
        }
    }
    Ok(stopped)
}

/// 2.1.11 P1-3: export the workspace's lifecycle files as a zip (agent
/// memories, provider configs, session state — the data-root
/// `workspaces/<h>/` subtree minus the bulky machine-regenerable
/// `toolchain/` cache). The user's workspace directory itself is never
/// read, let alone touched. Files locked at copy time (e.g. a live SQLite
/// -wal held by the container) are skipped best-effort — the export must
/// never fail the rescue path. Returns the number of files written.
#[tauri::command]
pub async fn workspace_export_lifecycle(path: String, dest: String) -> Result<u32, WorkbenchError> {
    let ws_path = Path::new(&path);
    let resolved = crate::data_root::resolve_data_root(ws_path)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.message()))?;
    let ws_dir = resolved.workspace_dir();
    if !ws_dir.is_dir() {
        return Err(WorkbenchError::workspace_not_found()
            .with_detail("no lifecycle data exists for this workspace"));
    }
    export_lifecycle_core(ws_path, &ws_dir, Path::new(&dest))
}

/// Zip-walk shared by the command above and the roundtrip tests: `ws_dir`
/// is resolved by the caller (command: data root; tests: a temp dir).
fn export_lifecycle_core(
    ws_path: &Path,
    ws_dir: &Path,
    dest: &Path,
) -> Result<u32, WorkbenchError> {
    let file = fs::File::create(dest)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("create zip: {e}")))?;
    let mut zip = zip::ZipWriter::new(file);
    let options = zip::write::SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated);
    let root_name =
        crate::data_root::workspace_dir_name(&crate::data_root::workspace_hash_v1(ws_path));

    let mut count = 0u32;
    let mut stack: Vec<(PathBuf, String)> = vec![(ws_dir.to_path_buf(), root_name.clone())];
    while let Some((dir, prefix)) = stack.pop() {
        let entries = match fs::read_dir(&dir) {
            Ok(it) => it,
            Err(e) => {
                return Err(
                    WorkbenchError::workspace_io().with_detail(format!("read dir {}: {e}", prefix))
                )
            }
        };
        for entry in entries.flatten() {
            let Ok(ft) = entry.file_type() else { continue };
            let entry_name = format!("{prefix}/{}", entry.file_name().to_string_lossy());
            if ft.is_dir() {
                // toolchain cache: node_modules-class bulk, regenerable —
                // agent memories/configs are the point of the export.
                if entry.file_name() == "toolchain" {
                    continue;
                }
                let _ = zip.add_directory(&entry_name, options);
                stack.push((entry.path(), entry_name));
            } else {
                let Ok(mut src) = fs::File::open(entry.path()) else {
                    continue;
                };
                if zip.start_file(&entry_name, options).is_err() {
                    continue;
                }
                if std::io::copy(&mut src, &mut zip).is_ok() {
                    count += 1;
                }
            }
        }
    }
    // v2.1.13 zip-restore: provenance manifest in the zip root. Optional
    // end-to-end — pre-manifest (v0) zips import identically.
    let exported_at = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let manifest = serde_json::json!({
        "schema": "aisc.lifecycle-export/v1",
        "source_path": crate::data_root::canonical_workspace_path(ws_path),
        "workspace_key": root_name,
        "exported_at": exported_at,
        "workbench_version": env!("CARGO_PKG_VERSION"),
        "file_count": count,
    });
    if zip
        .start_file(format!("{root_name}/manifest.json"), options)
        .is_ok()
    {
        if let Ok(bytes) = serde_json::to_vec_pretty(&manifest) {
            // provenance metadata, deliberately not counted in `count`
            let _ = std::io::copy(&mut bytes.as_slice(), &mut zip);
        }
    }
    zip.finish()
        .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("finish zip: {e}")))?;
    Ok(count)
}

/// v2.1.13 (zip-restore): result of `workspace_import_lifecycle`.
#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceImportResult {
    /// New lifecycle dir name under the data root (`sha256-v1-<hex>` of the
    /// TARGET path — the hash contract keeps holding for the new path).
    pub workspace_key: String,
    pub files: u32,
    pub skipped: u32,
    /// Manifest provenance (None for pre-manifest v0 zips).
    pub source_path: Option<String>,
    pub exported_at: Option<i64>,
}

/// Lifecycle entries that describe the OLD machine rather than user data —
/// recorded by the old host, dropped at import (workspace-zip-restore.md).
fn import_skip(rel: &str) -> bool {
    const SKIP_FILES: &[&str] = &[
        "runtime-lease.json",
        "runtime/containers.json",
        "runtime/runtime/daemon.pid",
        "runtime/runtime/daemon.sock",
    ];
    if SKIP_FILES.contains(&rel) {
        return true;
    }
    // lock siblings anywhere under runtime (workspace-locks/<key>.lock, …)
    if let Some(name) = rel.rsplit('/').next() {
        if rel.starts_with("runtime/") && name.ends_with(".lock") {
            return true;
        }
    }
    false
}

/// Import walk shared by the command and the tests: `ws_dir_override`
/// replaces the data-root resolution (tests point it at a temp dir).
fn import_lifecycle_core(
    zip_path: &Path,
    target_path: &Path,
    ws_dir_override: Option<PathBuf>,
) -> Result<WorkspaceImportResult, WorkbenchError> {
    if target_path.is_file() {
        return Err(WorkbenchError::usage(format!(
            "target path is a file: {}",
            target_path.display()
        )));
    }
    let key =
        crate::data_root::workspace_dir_name(&crate::data_root::workspace_hash_v1(target_path));
    let ws_dir = match ws_dir_override {
        Some(dir) => dir,
        None => {
            let resolved = crate::data_root::resolve_data_root(target_path)
                .map_err(|e| WorkbenchError::workspace_io().with_detail(e.message()))?;
            resolved.workspace_dir()
        }
    };
    // One lifecycle slot per workspace path: importing over an existing one
    // would silently mix two machines' agent state (D-b2: refuse, never merge).
    if ws_dir.exists() {
        return Err(WorkbenchError::workspace_conflict().with_detail(format!(
            "lifecycle data already exists for this path: {}",
            ws_dir.display()
        )));
    }

    let file = fs::File::open(zip_path)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("open zip: {e}")))?;
    let mut archive = zip::ZipArchive::new(file)
        .map_err(|e| WorkbenchError::usage(format!("not a readable zip: {e}")))?;

    let io_err =
        |e: std::io::Error| WorkbenchError::workspace_io().with_detail(format!("unzip: {e}"));
    let mut files = 0u32;
    let mut skipped = 0u32;
    let mut source_path: Option<String> = None;
    let mut exported_at: Option<i64> = None;
    let mut root: Option<String> = None;
    for i in 0..archive.len() {
        let mut entry = archive
            .by_index(i)
            .map_err(|e| WorkbenchError::usage(format!("corrupt zip entry: {e}")))?;
        // zip-slip gate: a crafted `../` or absolute entry aborts the whole
        // import (workspace-zip-restore.md — reject, never sanitize silently).
        let Some(rel_path) = entry.enclosed_name() else {
            return Err(WorkbenchError::usage(format!(
                "zip entry has an unsafe path: {}",
                entry.name()
            )));
        };
        let mut comps = rel_path.components();
        let Some(first) = comps.next() else { continue };
        let first_str = first.as_os_str().to_string_lossy().to_string();
        if first_str.is_empty() {
            continue;
        }
        match &root {
            None => root = Some(first_str),
            Some(r) if *r == first_str => {}
            Some(_) => return Err(WorkbenchError::usage("zip has multiple root directories")),
        }
        let rel = comps
            .map(|c| c.as_os_str().to_string_lossy().to_string())
            .collect::<Vec<_>>()
            .join("/");
        if rel.is_empty() {
            continue; // the root directory entry itself
        }
        let dest = ws_dir.join(&rel);
        if entry.is_dir() {
            fs::create_dir_all(&dest).map_err(io_err)?;
            continue;
        }
        if entry.is_symlink() {
            skipped += 1;
            continue;
        }
        if import_skip(&rel) {
            skipped += 1;
            continue;
        }
        let mut buf = Vec::new();
        std::io::Read::read_to_end(&mut entry, &mut buf).map_err(io_err)?;
        if rel == "manifest.json" {
            // provenance, best-effort: a malformed manifest never blocks
            if let Ok(v) = serde_json::from_slice::<serde_json::Value>(&buf) {
                source_path = v
                    .get("source_path")
                    .and_then(|x| x.as_str())
                    .map(str::to_string);
                exported_at = v.get("exported_at").and_then(|x| x.as_i64());
            }
        }
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent).map_err(io_err)?;
        }
        fs::write(&dest, &buf).map_err(io_err)?;
        files += 1;
    }
    let Some(_) = root else {
        return Err(WorkbenchError::usage("empty zip"));
    };
    // The user-visible workspace directory must exist before `runtime start`
    // (AISC_ERR_WORKSPACE_INVALID otherwise) — create it, never its contents.
    fs::create_dir_all(target_path).map_err(io_err)?;
    Ok(WorkspaceImportResult {
        workspace_key: key,
        files,
        skipped,
        source_path,
        exported_at,
    })
}

/// v2.1.13 (zip-restore): restore an exported lifecycle zip as a NEW
/// workspace. The zip's single root (the OLD path's hash dir — SHA256 is
/// not reverseable) is stripped; contents land in
/// `<data-root>/workspaces/<hash(target)>/` so the resolver's hash contract
/// holds for the new path. Machine-local ephemera (lease, container
/// registry, workspace locks, daemon pid/sock) are dropped; the target
/// workspace directory is created if absent and never otherwise touched.
#[tauri::command]
pub async fn workspace_import_lifecycle(
    zip_path: String,
    target_path: String,
) -> Result<WorkspaceImportResult, WorkbenchError> {
    import_lifecycle_core(Path::new(&zip_path), Path::new(&target_path), None)
}

/// Read-only preview for the confirm dialog: what WOULD be deleted, what is
/// kept, and whether anything blocks the operation right now.
#[tauri::command]
pub async fn workspace_forget_preview(
    app: AppHandle,
    path: String,
) -> Result<ForgetPreview, WorkbenchError> {
    let active = {
        let supervisor = app.state::<crate::lease::LeaseSupervisor>();
        supervisor.active_workspaces()
    };
    let g = forget_gather(&active, &path, None)?;
    let mut warnings = g.warnings;
    let named_volumes = match named_toolchain_volumes(&g.key) {
        Ok(v) => v,
        Err(e) => {
            warnings.push(format!("named-volume check skipped: {e}"));
            Vec::new()
        }
    };
    Ok(ForgetPreview {
        workspace_path: path,
        workspace_key: g.key,
        blocked_reason: g.blocked_reason,
        data_present: g.data_present,
        categories: g.categories,
        named_volumes,
        warnings,
    })
}

/// The destructive transaction. ONE command, structured result, idempotent.
#[tauri::command]
pub async fn workspace_forget(
    app: AppHandle,
    path: String,
    machine_name: Option<String>,
    expected_history_revision: u64,
) -> Result<ForgetResult, WorkbenchError> {
    let active = {
        let supervisor = app.state::<crate::lease::LeaseSupervisor>();
        supervisor.active_workspaces()
    };
    let g = forget_gather(&active, &path, None)?;
    if let Some(reason) = &g.blocked_reason {
        return Err(WorkbenchError::workspace_conflict().with_detail(reason.clone()));
    }
    // Orphaned-session cleanup (see forget_stop_owned_containers): the live
    // instances are already excluded by the blocked check above.
    let mut orphan_note: Option<String> = None;
    if g.data_present {
        let keys = forget_container_keys(&g.key, machine_name.as_deref(), &path);
        match forget_stop_owned_containers(&keys) {
            Ok(n) if n > 0 => orphan_note = Some(format!("orphaned-containers-stopped:{n}")),
            Ok(_) => {}
            Err(e) => orphan_note = Some(format!("orphan-container-check-failed:{e}")),
        }
    }
    let history_dir = crate::session::config_dir(&app)?;
    // Bounded auto-retry (2026-08-27 manual test "bb"): a concurrent history
    // save can bump the disk revision between the store's capture and this
    // transaction. forget_execute already rolled the quarantine back on the
    // conflict, so re-running once with the fresh disk revision is safe.
    let mut revision = expected_history_revision;
    let outcome = {
        let mut attempts = 0;
        loop {
            match forget_execute(
                &g.ws_dir,
                &g.root,
                &history_dir,
                &path,
                machine_name.as_deref(),
                revision,
            ) {
                Ok(pair) => break Ok(pair),
                Err(e) if e.code == "WB_ERR_WORKSPACE_CONFLICT" && attempts < 3 => {
                    attempts += 1;
                    let fresh = crate::history::load(&history_dir)
                        .map(|(h, _)| h.revision)
                        .unwrap_or(revision);
                    if fresh == revision {
                        break Err(e); // nothing moved — a real conflict, surface it
                    }
                    revision = fresh;
                }
                Err(e) => break Err(e),
            }
        }
    };
    // Failed transactions land in the shared timeline with their real cause
    // (the dialog only shows the wire shape; 2026-08-27 "bb" chase).
    if let Err(e) = &outcome {
        crate::logging::append_event(
            "error",
            "app",
            "workspace_forget",
            None,
            serde_json::json!({
                "workspace_key": g.key,
                "error_code": e.code,
                "detail": e.technical_detail,
            }),
        );
    }
    let (mut result, _had_data) = outcome?;
    // Degraded/partial outcomes (e.g. a blocked quarantine rename left the
    // state dir in place) must reach the diagnostics timeline, not only the
    // wire result the dialog discards after a successful confirm.
    for warning in &result.warnings {
        crate::logging::append_event(
            "warn",
            "app",
            "workspace_forget",
            None,
            serde_json::json!({ "workspace_key": g.key, "warning": warning }),
        );
    }
    result.workspace_key = g.key.clone();
    // D12: named toolchain volumes are KEPT — list them for manual cleanup.
    match named_toolchain_volumes(&g.key) {
        Ok(v) => result.named_volumes_kept = v,
        Err(e) => result
            .warnings
            .push(format!("named-volume check skipped: {e}")),
    }
    if let Some(note) = orphan_note {
        result.warnings.push(note);
    }
    // Logging redline: workspace absolute paths never enter the log — the
    // key plus booleans are enough to audit the transaction.
    crate::logging::append_event(
        "info",
        "app",
        "workspace_forget",
        None,
        serde_json::json!({
            "workspace_key": g.key,
            "history_removed": result.history_removed,
            "data_removed": result.data_removed,
            "quarantine_left": result.quarantine_left.is_some(),
        }),
    );
    Ok(result)
}

/// Record-only removal (⑧ "clear the moved/deleted record"): drops the
/// history entry, touches NOTHING else.
#[tauri::command]
pub async fn workspace_history_remove(
    app: AppHandle,
    path: String,
    machine_name: Option<String>,
    expected_history_revision: u64,
) -> Result<u64, WorkbenchError> {
    let dir = crate::session::config_dir(&app)?;
    let (rev, _removed) = crate::history::remove_workspace(
        &dir,
        expected_history_revision,
        &path,
        machine_name.as_deref(),
    )
    .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    Ok(rev)
}

/// b13: one page of the remote workspace picker's browse dialog. Navigation is
/// SSH-native: roots and directory entries both come from the machine running
/// `aisc serve`, never from the local Explorer/dialog APIs.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct RemoteRoot {
    pub name: String,
    pub path: String,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct RemoteDirEntry {
    pub name: String,
    pub is_dir: bool,
}

#[derive(Debug, Clone, serde::Serialize)]
pub struct RemoteBrowseResult {
    /// The normalized absolute path this page describes.
    pub cwd: String,
    /// The navigation up-limit for this page (`/` or one Windows drive root).
    pub root: String,
    /// The remote home, when the serve banner reports one. It is a convenient
    /// initial directory — never a containment boundary.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub home: Option<String>,
    /// All navigation roots reported by the remote CLI.
    pub roots: Vec<RemoteRoot>,
    pub entries: Vec<RemoteDirEntry>,
}

/// Normalize a requested absolute POSIX or Windows drive-letter path. `.` and
/// `..` fold away; `..` cannot escape the drive/POSIX root; relative input is
/// rejected. The remote HOME is deliberately not involved in containment.
pub(crate) fn is_remote_absolute_path(path: &str) -> bool {
    let value = path.trim();
    value.starts_with('/')
        || (value.len() >= 3
            && value.as_bytes()[1] == b':'
            && value.as_bytes()[0].is_ascii_alphabetic())
}

pub(crate) fn normalize_remote_path(path: &str) -> Result<String, WorkbenchError> {
    let value = path.trim().replace('\\', "/");
    if value.is_empty() || !is_remote_absolute_path(&value) {
        return Err(WorkbenchError::workspace_invalid().with_detail(
            "browse path must be absolute (e.g. /home/user/proj or C:/Users/user/proj)",
        ));
    }
    if value == "/" {
        return Ok("/".to_string());
    }

    let bytes = value.as_bytes();
    let drive = if bytes.len() >= 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        Some(bytes[0].to_ascii_uppercase() as char)
    } else {
        None
    };
    let body_start = if drive.is_some() { 2 } else { 0 };
    let mut segments: Vec<&str> = Vec::new();
    for segment in value[body_start..].split('/') {
        match segment {
            "" | "." => {}
            ".." => {
                if segments.pop().is_none() {
                    return Err(WorkbenchError::workspace_conflict()
                        .with_detail("browse path escapes the remote root"));
                }
            }
            other => segments.push(other),
        }
    }

    let mut normalized = String::new();
    if let Some(drive) = drive {
        normalized.push(drive);
        normalized.push(':');
    }
    normalized.push('/');
    normalized.push_str(&segments.join("/"));
    // A POSIX root normalizes to `/`; a drive root keeps its required `C:/`.
    if normalized.len() > 1 {
        normalized = normalized.trim_end_matches('/').to_string();
        if drive.is_some() && segments.is_empty() {
            normalized.push('/');
        }
    }
    Ok(normalized)
}

/// The up-limit for one remote navigation branch. Windows paths stop at their
/// drive root; POSIX paths stop at `/`. Switching roots is explicit in the UI.
pub(crate) fn remote_navigation_root(path: &str) -> Result<String, WorkbenchError> {
    let normalized = normalize_remote_path(path)?;
    let bytes = normalized.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        Ok(format!("{}:/", bytes[0].to_ascii_uppercase() as char))
    } else {
        Ok("/".to_string())
    }
}

fn remote_roots_from_value(
    data: Option<&serde_json::Value>,
    home: Option<&str>,
) -> Vec<RemoteRoot> {
    let mut roots: Vec<RemoteRoot> = Vec::new();
    if let Some(items) = data.and_then(|v| v.get("roots")).and_then(|v| v.as_array()) {
        for item in items {
            let raw_path = item
                .get("path")
                .and_then(|v| v.as_str())
                .unwrap_or_default();
            let Ok(path) = remote_navigation_root(raw_path) else {
                continue;
            };
            let name = item
                .get("name")
                .and_then(|v| v.as_str())
                .unwrap_or_default();
            let name = if name.is_empty() {
                path.trim_end_matches('/').to_string()
            } else {
                name.to_string()
            };
            if !roots.iter().any(|r| r.path == path) {
                roots.push(RemoteRoot { name, path });
            }
        }
    }
    if !roots.is_empty() {
        return roots;
    }
    let fallback_path = home
        .and_then(|home| remote_navigation_root(home).ok())
        .unwrap_or_else(|| "/".to_string());
    let name = if fallback_path == "/" {
        "File System".to_string()
    } else {
        fallback_path.trim_end_matches('/').to_string()
    };
    vec![RemoteRoot {
        name,
        path: fallback_path,
    }]
}

#[tauri::command]
pub async fn remote_browse(
    app: AppHandle,
    window: tauri::WebviewWindow,
    path: Option<String>,
    include_hidden: Option<bool>,
) -> Result<RemoteBrowseResult, WorkbenchError> {
    let t = match crate::target::resolve_target_for(&app, &window).await? {
        crate::cli::CliTarget::Remote(t) => t,
        crate::cli::CliTarget::Local(_) => {
            return Err(WorkbenchError::workspace_invalid()
                .with_detail("remote browse requires a remote driving target"))
        }
    };
    remote_browse_core(&t, path.as_deref(), include_hidden.unwrap_or(false)).await
}

/// The transport-independent browse body (env-gated integration tests call
/// it directly with a real target). Directories only — the picker selects a
/// WORKSPACE dir, files are noise (field feedback #2: rows were
/// indistinguishable); dotfiles hidden (Unix picker convention — a $HOME
/// listing is 70 rows of noise otherwise).
pub async fn remote_browse_core(
    t: &crate::cli::SshTarget,
    path: Option<&str>,
    include_hidden: bool,
) -> Result<RemoteBrowseResult, WorkbenchError> {
    let pool = crate::serve::global_pool();
    let session = crate::serve::pooled_session(pool, t).await?;
    let home = session.banner().home.clone();

    // Additive protocol op. Old 0.1.x remotes fall back to the home drive/root;
    // they can still list an explicitly entered path on another drive.
    let roots_data = crate::serve::fs_op(pool, t, "fs.roots", &serde_json::json!({}))
        .await
        .ok();
    let roots = remote_roots_from_value(roots_data.as_ref(), home.as_deref());
    let home_normalized = home
        .as_deref()
        .and_then(|value| normalize_remote_path(value).ok());
    let fallback = home_normalized.clone().unwrap_or_else(|| {
        roots
            .first()
            .map(|r| r.path.clone())
            .unwrap_or_else(|| "/".to_string())
    });

    let requested = path.unwrap_or("").trim();
    let cwd = if requested.is_empty() {
        fallback
    } else {
        normalize_remote_path(requested)?
    };
    let root = remote_navigation_root(&cwd)?;

    // Page through fs.list until exhausted (cap guards a runaway listing).
    let mut entries: Vec<RemoteDirEntry> = Vec::new();
    // Cross-page re-lists must never duplicate a row (the picker renders by
    // name key — a dup blanks a row via key collision).
    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
    let mut offset = 0usize;
    loop {
        let data = crate::serve::fs_op(
            pool,
            t,
            "fs.list",
            &serde_json::json!({ "root": cwd, "path": "", "offset": offset }),
        )
        .await?;
        let page = data
            .get("entries")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        for e in page {
            let name = e
                .get("name")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_string();
            let is_dir = e.get("kind").and_then(|v| v.as_str()) == Some("dir");
            if name.is_empty() || !is_dir {
                continue;
            }
            if name.starts_with('.') && !include_hidden {
                continue;
            }
            if !seen.insert(name.clone()) {
                continue;
            }
            entries.push(RemoteDirEntry { is_dir, name });
        }
        match data.get("nextOffset").and_then(|v| v.as_u64()) {
            Some(next) if (next as usize) < 2000 => offset = next as usize,
            _ => break,
        }
    }
    entries.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(RemoteBrowseResult {
        cwd,
        root,
        home: home_normalized,
        roots,
        entries,
    })
}

/// Cheap existence probe for the picker's click-guard (⑧).
/// R4 (field #1/#5): target-aware — a remote target probes the REMOTE
/// machine's fs over the pooled serve connection; a WINDOWS-STYLE path
/// under a remote target (or a POSIX path locally) is a machine mismatch,
/// reported as "not found" so the picker offers the record-only clear
/// instead of the old protocol-error maze.
#[tauri::command]
pub async fn workspace_path_exists(
    app: AppHandle,
    window: tauri::WebviewWindow,
    path: String,
) -> bool {
    let remote = match crate::target::resolve_target_for(&app, &window).await {
        Ok(crate::cli::CliTarget::Remote(t)) => Some(t),
        _ => None,
    };
    match remote {
        None => {
            // Local: POSIX absolute paths don't belong to this Windows host.
            if cfg!(windows) && path.starts_with('/') {
                return false;
            }
            fs::metadata(&path).map(|m| m.is_dir()).unwrap_or(false)
        }
        Some(t) => {
            if !is_remote_absolute_path(&path) {
                return false; // a local-machine path under a remote target
            }
            let pool = crate::serve::global_pool();
            crate::serve::fs_op(
                pool,
                &t,
                "fs.list",
                &serde_json::json!({ "root": path.trim_end_matches('/'), "path": "" }),
            )
            .await
            .is_ok()
        }
    }
}

/// Resolve the per-workspace cc-switch management folder (D-11 SSOT).
pub fn cc_switch_folder_for(workspace: &Path) -> Result<PathBuf, WorkbenchError> {
    let resolved = crate::data_root::resolve_data_root(workspace)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.message()))?;
    resolved
        .workspace_dirs
        .get("cc-switch")
        .cloned()
        .ok_or_else(|| {
            WorkbenchError::workspace_io().with_detail("cc-switch data dir is unavailable")
        })
}

/// Open the cc-switch management folder — the single source of truth that
/// add/delete/modify operations sync one-way into Claude and Codex (D-11).
#[tauri::command]
pub fn open_cc_switch_folder(workspace: String) -> Result<String, WorkbenchError> {
    let folder = cc_switch_folder_for(Path::new(&workspace))?;
    fs::create_dir_all(&folder)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    tauri_plugin_opener::open_path(&folder, None::<&str>)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("open: {e}")))?;
    Ok(folder.to_string_lossy().into_owned())
}

/// Reveal a DATA-ROOT file (the build log the CLI named in build.start) in
/// the OS file manager. Only paths under the shared data root are accepted —
/// this is never a general-purpose explorer opener (S4 / A-21748).
#[tauri::command]
pub fn workspace_reveal_data_file(path: String) -> Result<(), WorkbenchError> {
    let root = crate::data_root::validate_data_root()
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.message()))?;
    let target = Path::new(&path);
    if !target.is_absolute() || !target.starts_with(&root) {
        return Err(
            WorkbenchError::workspace_invalid().with_detail("path is outside the data root")
        );
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        std::process::Command::new("explorer")
            .arg(format!("/select,{}", target.display()))
            .creation_flags(0x08000000 /* CREATE_NO_WINDOW */)
            .spawn()
            .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    }
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .args(["-R", &target.to_string_lossy()])
            .spawn()
            .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        std::process::Command::new("xdg-open")
            .arg(target.parent().unwrap_or(target))
            .spawn()
            .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    }
    Ok(())
}

/// Open a file/dir with the system default app (after containment).
pub fn open_path(workspace: &Path, relative: &str) -> Result<(), WorkbenchError> {
    let target = resolve_existing(workspace, relative)?;
    tauri_plugin_opener::open_path(target, None::<&str>)
        .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("open: {e}")))
}

/// Reveal a file/dir in the OS file manager (after containment).
pub fn reveal_path(workspace: &Path, relative: &str) -> Result<(), WorkbenchError> {
    let target = resolve_existing(workspace, relative)?;
    #[cfg(target_os = "windows")]
    let status = std::process::Command::new("explorer")
        .arg("/select,")
        .arg(&target)
        .status();
    #[cfg(target_os = "macos")]
    let status = std::process::Command::new("open")
        .args(["-R", &target.to_string_lossy()])
        .status();
    #[cfg(all(unix, not(target_os = "macos")))]
    let status = std::process::Command::new("xdg-open")
        .arg(target.parent().unwrap_or(&target))
        .status();
    match status {
        Ok(_) => Ok(()),
        Err(e) => Err(WorkbenchError::workspace_invalid().with_detail(format!("reveal: {e}"))),
    }
}

/// Read a file for preview, bounded by PREVIEW_BUDGET (R3-11).
pub fn preview_path(
    workspace: &Path,
    relative: &str,
) -> Result<WorkspacePreviewResult, WorkbenchError> {
    let target = resolve_contained(workspace, relative)?;
    if !target.is_file() {
        return Err(WorkbenchError::workspace_invalid().with_detail("preview requires a file"));
    }
    let metadata = fs::metadata(&target)
        .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("stat: {e}")))?;
    let size = metadata.len();
    let truncated = size > PREVIEW_BUDGET;
    let mut buf = Vec::new();
    if !truncated {
        buf = fs::read(&target)
            .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("read: {e}")))?;
    } else {
        let mut f = fs::File::open(&target)
            .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("open: {e}")))?;
        use std::io::Read;
        let mut limited = f.take(PREVIEW_BUDGET);
        limited
            .read_to_end(&mut buf)
            .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("read: {e}")))?;
    }
    let media_type = media_type_for(&target);
    let (text, base64) = if media_type.starts_with("text/")
        || matches!(media_type, "application/json" | "application/octet-stream")
    {
        (Some(String::from_utf8_lossy(&buf).into_owned()), None)
    } else {
        use base64::Engine;
        (
            None,
            Some(base64::engine::general_purpose::STANDARD.encode(&buf)),
        )
    };
    Ok(WorkspacePreviewResult {
        relative_path: relative.to_string(),
        media_type: media_type.to_string(),
        size,
        text,
        base64,
        truncated,
    })
}

/// Return the absolute path for copy (contained).
pub fn copy_path(workspace: &Path, relative: &str) -> Result<WorkspaceCopyResult, WorkbenchError> {
    let target = resolve_contained(workspace, relative)?;
    Ok(WorkspaceCopyResult {
        relative_path: relative.to_string(),
        absolute_path: target.to_string_lossy().into_owned(),
    })
}

// ---------------------------------------------------------------------------
// Stage 11 (11b): contained filesystem mutations
//
// All four operations share the same safety model:
//   * every path arrives as workspace-relative; the frontend NEVER passes an
//     absolute target (D11-04);
//   * existing paths go through `resolve_contained` (symlink/junction/case/
//     UNC canonicalized and containment-checked);
//   * new targets resolve a CONTAINED parent + a validated single basename,
//     then re-check containment of the joined result;
//   * same-name destinations are always refused (D11-05) — no overwrite, no
//     `(1)` suffixing;
//   * directory copies are bounded and staged into a temp entry that is
//     cleaned up on failure (D11-18).
// ---------------------------------------------------------------------------

/// Result envelope for every Explorer mutation command (02 §2).
#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceMutationResult {
    pub schema_version: u64,
    /// create_file | create_dir | copy | rename
    pub operation: String,
    /// Resulting workspace-relative path.
    pub relative_path: String,
    /// "dir" | "file"
    pub kind: String,
}

/// Bounded recursive copy (D11-18): at most this many entries (files +
/// directories) are copied per operation; exceeding it fails with
/// `workspace_io` and the staged temp target is removed.
const COPY_ENTRY_LIMIT: usize = 10_000;

/// Windows reserved device names — invalid as a file/dir stem in any
/// extension form (`CON`, `CON.txt`, …). Enforced on every platform so a
/// workspace stays portable (D11-22).
const WINDOWS_RESERVED_STEMS: &[&str] = &[
    "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8",
    "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
];

fn is_windows_reserved_stem(stem: &str) -> bool {
    WINDOWS_RESERVED_STEMS.contains(&stem.to_ascii_uppercase().as_str())
}

/// Validate a single basename for create/rename (D11-22). Only a basename is
/// accepted: empty/whitespace, `.`/`..`, separators, control chars, Windows
/// reserved stems (with or without extension) and Windows-illegal trailing
/// dots/spaces are rejected. Non-ASCII (e.g. Chinese) is accepted as-is; no
/// unicode normalization is applied.
fn validate_basename(name: &str) -> Result<String, WorkbenchError> {
    let invalid =
        |detail: &str| Err(WorkbenchError::workspace_invalid().with_detail(detail.to_string()));
    if name.is_empty() || name.trim().is_empty() {
        return invalid("empty name");
    }
    if name == "." || name == ".." {
        return invalid("dot name");
    }
    if name.contains('/') || name.contains('\\') {
        return invalid("path separator in name");
    }
    if name.contains('\0') || name.chars().any(|c| c.is_control()) {
        return invalid("control character in name");
    }
    // Windows filesystems reject names ending in a dot or space; enforcing
    // everywhere keeps the workspace Windows-portable.
    if name.ends_with('.') || name.ends_with(' ') {
        return invalid("trailing dot or space");
    }
    let stem = name.split('.').next().unwrap_or("");
    if is_windows_reserved_stem(stem) {
        return invalid("reserved device name");
    }
    Ok(name.to_string())
}

/// Resolve an existing contained directory (`""` = the workspace root).
/// Symlinked dirs resolving outside the workspace fail inside
/// `resolve_contained` (existing containment policy).
fn resolve_contained_dir(workspace: &Path, relative_dir: &str) -> Result<PathBuf, WorkbenchError> {
    if relative_dir.is_empty() {
        let ws = canonicalize_lenient(workspace)?;
        if !ws.is_dir() {
            return Err(WorkbenchError::workspace_not_found().with_detail("workspace missing"));
        }
        return Ok(ws);
    }
    let dir = resolve_contained(workspace, relative_dir)?;
    if !dir.is_dir() {
        return Err(WorkbenchError::workspace_not_found().with_detail("parent is not a directory"));
    }
    Ok(dir)
}

/// Map a raw I/O error to a stable mutation error code (D11-20).
fn map_io_err(e: std::io::Error) -> WorkbenchError {
    use std::io::ErrorKind;
    match e.kind() {
        ErrorKind::AlreadyExists => WorkbenchError::workspace_conflict(),
        ErrorKind::NotFound => WorkbenchError::workspace_not_found().with_detail(e.to_string()),
        ErrorKind::PermissionDenied => {
            WorkbenchError::workspace_read_only().with_detail(e.to_string())
        }
        _ => WorkbenchError::workspace_io().with_detail(e.to_string()),
    }
}

/// Exists-check that does NOT follow the final symlink: a dangling or
/// escaping link at the destination must read as "occupied", never be
/// silently clobbered by create/copy.
fn exists_nofollow(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok()
}

/// Resolve a contained NEW target: `relative_dir` must be an existing
/// contained directory, `name` a validated basename. Returns the joined
/// absolute target (re-canonicalized and containment-checked) plus the
/// resulting workspace-relative display path.
fn resolve_new_target(
    workspace: &Path,
    relative_dir: &str,
    name: &str,
) -> Result<(PathBuf, String), WorkbenchError> {
    let clean = validate_basename(name)?;
    let dir = resolve_contained_dir(workspace, relative_dir)?;
    let target = dir.join(&clean);
    // The joined target may traverse a symlinked parent that escapes the
    // workspace: canonicalize and re-check containment before any write.
    let canon = canonicalize_lenient(&target)?;
    let ws = canonicalize_lenient(workspace)?;
    if !is_inside(&ws, &canon) || path_eq(&canon, &ws) {
        return Err(WorkbenchError::workspace_invalid().with_detail("target escapes workspace"));
    }
    let relative = if relative_dir.is_empty() {
        clean.clone()
    } else {
        format!("{relative_dir}/{clean}")
    };
    Ok((canon, relative))
}

/// Create an empty file (`dir == false`) or a single directory, refusing to
/// overwrite anything already at the target (D11-05). `create_new` /
/// `create_dir` fail atomically on an occupied target.
pub fn create_entry(
    workspace: &Path,
    relative_dir: &str,
    name: &str,
    dir: bool,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    let (target, relative) = resolve_new_target(workspace, relative_dir, name)?;
    // Occupied target (file, dir, or dangling symlink) -> stable conflict
    // code. Windows reports `create_new` onto an existing DIRECTORY as
    // PermissionDenied (not AlreadyExists), so the explicit check keeps the
    // error code stable; create_new/create_dir below remain the atomic
    // no-clobber backstop for any race in between.
    if exists_nofollow(&target) {
        return Err(WorkbenchError::workspace_conflict());
    }
    if dir {
        fs::create_dir(&target).map_err(map_io_err)?;
    } else {
        fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&target)
            .map_err(map_io_err)?;
    }
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: if dir { "create_dir" } else { "create_file" }.into(),
        relative_path: relative,
        kind: if dir { "dir" } else { "file" }.into(),
    })
}

/// Rename an entry inside its own parent directory (same-parent only, no
/// move), refusing to clobber an existing sibling. Case-only renames
/// (`a.md` → `A.md`) are allowed on case-insensitive filesystems.
pub fn rename_entry(
    workspace: &Path,
    relative_path: &str,
    new_name: &str,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    // The empty relative IS the workspace root (resolve_contained allows it
    // for listings); renaming/copying the root itself must never happen.
    if relative_path.is_empty() {
        return Err(
            WorkbenchError::workspace_invalid().with_detail("cannot rename the workspace root")
        );
    }
    let source = resolve_existing(workspace, relative_path)?;
    let parent = source
        .parent()
        .ok_or_else(|| WorkbenchError::workspace_invalid().with_detail("no parent"))?
        .to_path_buf();
    let clean = validate_basename(new_name)?;
    let target = parent.join(&clean);
    let canon = canonicalize_lenient(&target)?;
    let ws = canonicalize_lenient(workspace)?;
    if !is_inside(&ws, &canon) || path_eq(&canon, &ws) {
        return Err(WorkbenchError::workspace_invalid().with_detail("rename escapes workspace"));
    }
    let is_dir = source.is_dir();
    // Compare the actual canonical spellings, not case-folded paths: Windows
    // also supports case-sensitive directories with independent Area/AREA.
    // Only a spelling change of the source basename may reuse its destination.
    let same_target = source == canon && source.file_name().is_some_and(|name|
        name.to_string_lossy().to_lowercase() == clean.to_lowercase());
    if !same_target && exists_nofollow(&target) {
        return Err(WorkbenchError::workspace_conflict());
    }
    // Canonicalization validates containment but resolves an existing target
    // to its OLD on-disk spelling. Preserve the requested basename for rename.
    fs::rename(&source, &target).map_err(map_io_err)?;
    let parent_rel = match relative_path.rfind('/') {
        Some(idx) => relative_path[..idx].to_string(),
        None => String::new(),
    };
    let relative = if parent_rel.is_empty() {
        clean.clone()
    } else {
        format!("{parent_rel}/{clean}")
    };
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: "rename".into(),
        relative_path: relative,
        kind: if is_dir { "dir" } else { "file" }.into(),
    })
}

/// Monotonic suffix for staged copy temp names (best-effort uniqueness
/// within one process).
static COPY_TEMP_COUNTER: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// Staged temp name inside the destination directory. The `.tmp` suffix keeps
/// it hidden from the Explorer listing and the watcher's unattributed
/// projection even if a change event fires mid-copy (mirrors `is_temp_file`).
fn copy_temp_name(name: &str) -> String {
    let n = COPY_TEMP_COUNTER.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    format!(".{name}.aisc-copy-{}-{n}.tmp", std::process::id())
}

/// Copy a file or a directory (recursively, bounded) inside the workspace.
/// The payload is staged at a temp entry in the destination directory and
/// atomically renamed into place on success; any failure removes the temp
/// entry so no half-written copy survives (R11: 复制中途失败).
///
/// While walking, symlinks/junctions/reparse points are resolved: entries
/// pointing OUTSIDE the workspace are skipped (not followed, not copied,
/// not an error — D11-18); entries pointing inside are copied as their
/// resolved target.
pub fn copy_entry(
    workspace: &Path,
    source_relative: &str,
    destination_relative_dir: &str,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    if source_relative.is_empty() {
        return Err(
            WorkbenchError::workspace_invalid().with_detail("cannot copy the workspace root")
        );
    }
    let source = resolve_existing(workspace, source_relative)?;
    let ws = canonicalize_lenient(workspace)?;
    let dest_dir = resolve_contained_dir(workspace, destination_relative_dir)?;
    let is_dir = source.is_dir();
    // A directory must not be copied into itself (or any descendant).
    if is_dir && (path_eq(&dest_dir, &source) || is_inside(&source, &dest_dir)) {
        return Err(
            WorkbenchError::workspace_invalid().with_detail("cannot copy a directory into itself")
        );
    }
    let name = source
        .file_name()
        .and_then(|n| n.to_str())
        .ok_or_else(|| WorkbenchError::workspace_invalid().with_detail("unreadable name"))?
        .to_string();
    let final_target = dest_dir.join(&name);
    if exists_nofollow(&final_target) {
        return Err(WorkbenchError::workspace_conflict());
    }
    let temp = dest_dir.join(copy_temp_name(&name));
    let result = if is_dir {
        let mut budget: usize = 0;
        fs::create_dir(&temp).map_err(map_io_err)?;
        copy_dir_recursive(&source, &temp, &ws, &mut budget)
    } else {
        fs::copy(&source, &temp).map(|_| ()).map_err(map_io_err)
    };
    if let Err(e) = result {
        // Failure cleanup: remove the staged temp entry, keep the destination
        // exactly as it was.
        if temp.is_dir() {
            let _ = fs::remove_dir_all(&temp);
        } else {
            let _ = fs::remove_file(&temp);
        }
        return Err(e);
    }
    if let Err(e) = fs::rename(&temp, &final_target) {
        if temp.is_dir() {
            let _ = fs::remove_dir_all(&temp);
        } else {
            let _ = fs::remove_file(&temp);
        }
        return Err(map_io_err(e));
    }
    let relative = if destination_relative_dir.is_empty() {
        name.clone()
    } else {
        format!("{destination_relative_dir}/{name}")
    };
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: "copy".into(),
        relative_path: relative,
        kind: if is_dir { "dir" } else { "file" }.into(),
    })
}

/// Bounded recursive directory copy. Plain dirs/files copy directly; symlink
/// and reparse entries resolve first — outside-workspace targets are skipped,
/// inside-workspace targets copy as their resolved kind.
fn copy_dir_recursive(
    src: &Path,
    dst: &Path,
    ws: &Path,
    budget: &mut usize,
) -> Result<(), WorkbenchError> {
    for entry in fs::read_dir(src).map_err(map_io_err)?.flatten() {
        let ftype = entry.file_type().map_err(map_io_err)?;
        let from = entry.path();
        let to = dst.join(entry.file_name());
        if ftype.is_dir() {
            *budget += 1;
            check_copy_budget(*budget)?;
            fs::create_dir(&to).map_err(map_io_err)?;
            copy_dir_recursive(&from, &to, ws, budget)?;
        } else if ftype.is_file() {
            *budget += 1;
            check_copy_budget(*budget)?;
            fs::copy(&from, &to).map_err(map_io_err)?;
        } else {
            // Symlink / junction / other reparse point: resolve; a dangling
            // link (canonicalize fails) is skipped like an outside target.
            match fs::canonicalize(&from) {
                Ok(canon) if is_inside(ws, &canon) => {
                    *budget += 1;
                    check_copy_budget(*budget)?;
                    if canon.is_dir() {
                        fs::create_dir(&to).map_err(map_io_err)?;
                        copy_dir_recursive(&canon, &to, ws, budget)?;
                    } else {
                        fs::copy(&canon, &to).map_err(map_io_err)?;
                    }
                }
                _ => {
                    // Outside the workspace or dangling: skip (D11-18).
                    continue;
                }
            }
        }
    }
    Ok(())
}

fn check_copy_budget(used: usize) -> Result<(), WorkbenchError> {
    if used > COPY_ENTRY_LIMIT {
        return Err(WorkbenchError::workspace_io()
            .with_detail(format!("copy exceeds entry budget {COPY_ENTRY_LIMIT}")));
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// Tauri commands
// ---------------------------------------------------------------------------

/// User-configured explorer ignores from the persisted settings document
/// (`ui.explorer_ignore`). Missing/corrupt settings fall back to empty so the
/// listing still works; the built-in dependency/build ignore always applies.
fn explorer_extra_ignore(app: &AppHandle) -> Vec<String> {
    let Ok(dir) = crate::session::config_dir(app) else {
        return Vec::new();
    };
    match crate::settings::load_settings_document(&dir) {
        Ok(doc) => doc.ui.explorer_ignore,
        Err(_) => Vec::new(),
    }
}

#[tauri::command]
pub async fn workspace_list(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_dir: String,
    cursor: Option<usize>,
    include_ignored: Option<bool>,
) -> Result<WorkspaceListResult, WorkbenchError> {
    // R3 (D-5/D-9): remote-authoritative browsing — a remote target lists
    // the REMOTE machine's tree over the pooled serve connection; the local
    // fs is never consulted (or copied). Artifact badges stay a local-index
    // projection and therefore don't ride the remote path yet (remote
    // artifact registry is a follow-up).
    if let crate::cli::CliTarget::Remote(t) =
        crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?
    {
        return list_remote(&t, &workspace, &relative_dir, cursor.unwrap_or(0)).await;
    }

    // User-configured explorer ignores (`ui.explorer_ignore`) complement the
    // built-in dependency/build list; read from the persisted settings.
    let extra_ignore = explorer_extra_ignore(&app);
    let mut result = list_workspace(
        Path::new(&workspace),
        &relative_dir,
        cursor.unwrap_or(0),
        include_ignored.unwrap_or(false),
        &extra_ignore,
    )?;

    // Annotate listed nodes with manifest artifact badges (Stage 3, WX-01):
    // the Explorer tree shows which files are known Agent deliverables /
    // source changes / generated outputs. This is only a display projection;
    // the CLI registry remains the authoritative fact.
    if let Ok(dir) = crate::session::config_dir(&app) {
        let index = crate::artifact::load_index(&dir);
        let present: HashMap<&str, &crate::artifact::ArtifactRecord> = index
            .artifacts
            .iter()
            .filter(|a| a.state == "present")
            .map(|a| (a.workspace_relative_path.as_str(), a))
            .collect();
        for node in &mut result.nodes {
            if let Some(rec) = present.get(node.relative_path.as_str()) {
                if !node
                    .artifact_badges
                    .iter()
                    .any(|b| b.as_str() == rec.kind.as_str())
                {
                    node.artifact_badges.push(rec.kind.clone());
                }
                node.change_state = "artifact".to_string();
            }
        }
    }

    Ok(result)
}

/// Remote leg of `workspace_list`: fs.list over the pooled serve session,
/// mapped into the same Explorer node shape (relative_path chaining matches
/// the local lazy-tree protocol).
async fn list_remote(
    t: &crate::cli::SshTarget,
    workspace: &str,
    relative_dir: &str,
    offset: usize,
) -> Result<WorkspaceListResult, WorkbenchError> {
    let pool = crate::serve::global_pool();
    let data = crate::serve::fs_op(
        pool,
        t,
        "fs.list",
        &serde_json::json!({
            "root": workspace,
            "path": relative_dir,
            "offset": offset,
        }),
    )
    .await?;
    let entries = data
        .get("entries")
        .and_then(|v| v.as_array())
        .ok_or_else(|| WorkbenchError::cli_protocol().with_detail("fs.list: no entries"))?;
    let mut nodes = Vec::with_capacity(entries.len());
    for e in entries {
        let name = e
            .get("name")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        let kind = e
            .get("kind")
            .and_then(|v| v.as_str())
            .unwrap_or("file")
            .to_string();
        let rel = if relative_dir.is_empty() {
            name.clone()
        } else {
            format!("{relative_dir}/{name}")
        };
        nodes.push(WorkspaceNode {
            relative_path: rel,
            name,
            expandable: kind == "dir",
            kind,
            artifact_badges: Vec::new(),
            change_state: String::new(),
        });
    }
    let next_cursor = data
        .get("nextOffset")
        .and_then(|v| v.as_u64())
        .map(|v| v.to_string());
    Ok(WorkspaceListResult {
        schema_version: 1,
        nodes,
        next_cursor,
        truncated: false,
    })
}

#[tauri::command]
pub async fn workspace_open(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_path: String,
) -> Result<(), WorkbenchError> {
    // R3 (D-9): "open with the local app" on a remote target = download ONE
    // temporary copy, then the system opener. The copy is a view, never a
    // sync — edits there do NOT flow back (the honest semantics VS Code's
    // Download gesture has too).
    if let crate::cli::CliTarget::Remote(t) =
        crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?
    {
        let pool = crate::serve::global_pool();
        let data = crate::serve::fs_op(
            pool,
            &t,
            "fs.read",
            &serde_json::json!({
                "root": workspace,
                "path": relative_path,
                "maxBytes": 100 * 1024 * 1024,
            }),
        )
        .await?;
        if data
            .get("truncated")
            .and_then(|v| v.as_bool())
            .unwrap_or(true)
        {
            return Err(WorkbenchError::input_too_large()
                .with_detail("remote open supports files up to 100 MiB"));
        }
        use base64::Engine;
        let buf = base64::engine::general_purpose::STANDARD
            .decode(
                data.get("base64")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default(),
            )
            .map_err(|e| {
                WorkbenchError::cli_protocol().with_detail(format!("fs.read decode: {e}"))
            })?;
        let name = relative_path.rsplit('/').next().unwrap_or("file");
        let dir = std::env::temp_dir().join("aisc-remote-view");
        let _ = fs::create_dir_all(&dir);
        let local = dir.join(format!("{}-{}", std::process::id(), name));
        fs::write(&local, &buf).map_err(|e| {
            WorkbenchError::workspace_invalid().with_detail(format!("temp write: {e}"))
        })?;
        tauri_plugin_opener::open_path(local, None::<&str>)
            .map_err(|e| WorkbenchError::workspace_invalid().with_detail(format!("open: {e}")))?;
        return Ok(());
    }
    open_path(Path::new(&workspace), &relative_path)
}

pub(crate) const RECORD_IMAGE_MAX: usize = 8 * 1024 * 1024;

pub(crate) fn record_image_data_url(bytes: &[u8]) -> Result<String, WorkbenchError> {
    use base64::Engine;
    if bytes.len() > RECORD_IMAGE_MAX {
        return Err(WorkbenchError::input_too_large());
    }
    let mime = if bytes.starts_with(b"\x89PNG\r\n\x1a\n") {
        "image/png"
    } else if bytes.starts_with(b"\xff\xd8\xff") {
        "image/jpeg"
    } else if bytes.starts_with(b"GIF87a") || bytes.starts_with(b"GIF89a") {
        "image/gif"
    } else if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WEBP") {
        "image/webp"
    } else {
        return Err(WorkbenchError::workspace_invalid().with_detail("not a supported raster image"));
    };
    Ok(format!(
        "data:{mime};base64,{}",
        base64::engine::general_purpose::STANDARD.encode(bytes)
    ))
}

/// A bounded, contained image read for the record reader. No asset:// scope
/// widening; the remote leg uses the same filesystem gate as Explorer.
#[tauri::command]
pub async fn workspace_read_image(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_path: String,
) -> Result<String, WorkbenchError> {
    if let crate::cli::CliTarget::Remote(t) =
        crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?
    {
        use base64::Engine;
        let data = crate::serve::fs_op(crate::serve::global_pool(), &t, "fs.read",
            &serde_json::json!({ "root": workspace, "path": relative_path, "maxBytes": RECORD_IMAGE_MAX })).await?;
        if data
            .get("truncated")
            .and_then(|v| v.as_bool())
            .unwrap_or(true)
        {
            return Err(WorkbenchError::input_too_large());
        }
        let bytes = base64::engine::general_purpose::STANDARD
            .decode(
                data.get("base64")
                    .and_then(|v| v.as_str())
                    .unwrap_or_default(),
            )
            .map_err(|e| WorkbenchError::cli_protocol().with_detail(e.to_string()))?;
        return record_image_data_url(&bytes);
    }
    tauri::async_runtime::spawn_blocking(move || {
        use std::io::Read;
        let path = resolve_contained(Path::new(&workspace), &relative_path)?;
        let file = fs::File::open(path)
            .map_err(|e| WorkbenchError::workspace_invalid().with_detail(e.to_string()))?;
        let mut bytes = Vec::new();
        file.take((RECORD_IMAGE_MAX + 1) as u64)
            .read_to_end(&mut bytes)
            .map_err(|e| WorkbenchError::workspace_invalid().with_detail(e.to_string()))?;
        record_image_data_url(&bytes)
    })
    .await
    .map_err(|e| WorkbenchError::workspace_invalid().with_detail(e.to_string()))?
}

#[tauri::command]
pub async fn workspace_reveal(
    workspace: String,
    relative_path: String,
) -> Result<(), WorkbenchError> {
    reveal_path(Path::new(&workspace), &relative_path)
}

#[tauri::command]
pub async fn workspace_copy_path(
    workspace: String,
    relative_path: String,
) -> Result<WorkspaceCopyResult, WorkbenchError> {
    copy_path(Path::new(&workspace), &relative_path)
}

// --- Stage 11 (11b): Explorer mutation commands ------------------------------
// The frontend only ever passes workspace-relative paths + a single basename;
// containment and basename validation happen again here regardless of what
// the UI already checked (06 §2).

// --- v2.1.13 (image-drag): OS image drop/paste → workspace upload ----------
//
// D-b6: an OS-dragged or clipboard image lands under `.aisc/uploads/`
// (DEFAULT_IGNORE keeps the dir out of the tree and the changes projection)
// and the CONTAINER path token is inserted into the PTY (D11-09: no Enter,
// nothing executes; D11-10: OS absolute paths never enter the webview).
// Local leg: containment via resolve_contained, no-clobber suffixing,
// atomic tmp+rename. Remote leg: fs.mkdir (tolerant) + fs.write over the
// pooled serve session — the same remote pattern as workspace_create_file.
// 20 MiB per-file cap: writeSession's 1 MiB PTY cap must not be bypassed by
// raw bytes riding the PTY, so uploads take the dedicated IPC instead.

const UPLOAD_MAX_BYTES: usize = 20 * 1024 * 1024;

#[tauri::command]
pub async fn workspace_upload_image(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    name: String,
    bytes_base64: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    // basename only: separators and quote/control characters never survive
    let bs = char::from(92);
    let safe_name: String = name
        .chars()
        .filter(|c| !c.is_control() && *c != '\'' && *c != '"')
        .map(|c| if c == bs || c == '/' { '_' } else { c })
        .collect();
    if safe_name.is_empty() {
        return Err(WorkbenchError::usage("upload name is empty"));
    }
    use base64::Engine;
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(bytes_base64.as_bytes())
        .map_err(|e| WorkbenchError::usage(format!("upload bytes: {e}")))?;
    if bytes.is_empty() {
        return Err(WorkbenchError::usage("upload is empty"));
    }
    if bytes.len() > UPLOAD_MAX_BYTES {
        return Err(
            WorkbenchError::input_too_large().with_detail("uploads are capped at 20 MiB per file")
        );
    }

    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    let (stem, ext) = match safe_name.rsplit_once('.') {
        Some((b, e)) if !e.is_empty() => (b.to_string(), format!(".{e}")),
        _ => (safe_name.clone(), String::new()),
    };
    let mut relative = format!(".aisc/uploads/{stamp}-{stem}{ext}");

    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    if let crate::cli::CliTarget::Remote(t) = target {
        let pool = crate::serve::global_pool();
        // best-effort: an existing directory makes mkdir report an error we
        // deliberately ignore — fs.write below is the operation that matters
        let _ = crate::serve::fs_op(
            pool,
            &t,
            "fs.mkdir",
            &serde_json::json!({ "root": workspace, "path": ".aisc/uploads" }),
        )
        .await;
        crate::serve::fs_op(
            pool,
            &t,
            "fs.write",
            &serde_json::json!({
                "root": workspace,
                "path": relative,
                "base64": bytes_base64
            }),
        )
        .await?;
        return Ok(WorkspaceMutationResult {
            schema_version: 1,
            operation: "upload".into(),
            relative_path: relative,
            kind: "file".into(),
        });
    }

    // local leg: containment + no-clobber + atomic write
    let ws = Path::new(&workspace);
    let dest_base = ws.join(&relative);
    {
        let parent = dest_base
            .parent()
            .map(|p| p.to_path_buf())
            .unwrap_or_else(|| ws.join(".aisc/uploads"));
        fs::create_dir_all(&parent)
            .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("mkdir: {e}")))?;
    }
    let mut attempt = 2;
    while ws.join(&relative).exists() {
        relative = format!(".aisc/uploads/{stamp}-{stem}-{attempt}{ext}");
        attempt += 1;
        if attempt > 50 {
            return Err(WorkbenchError::workspace_conflict()
                .with_detail("no free upload name under .aisc/uploads"));
        }
    }
    let dest = ws.join(&relative);
    let tmp = ws.join(format!("{relative}.aisc-tmp"));
    fs::write(&tmp, &bytes)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("tmp write: {e}")))?;
    fs::rename(&tmp, &dest)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(format!("rename: {e}")))?;
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: "upload".into(),
        relative_path: relative,
        kind: "file".into(),
    })
}

async fn is_remote(app: &AppHandle, window: &tauri::WebviewWindow, workspace: &str) -> bool {
    matches!(
        crate::target::resolve_target_for_workspace(app, window, workspace).await,
        Ok(crate::cli::CliTarget::Remote(_))
    )
}

/// R3 (D-9): one helper for the remote leg of every Explorer mutation —
/// fs.* op over the pooled serve session, result normalized into the same
/// WorkspaceMutationResult shape. `entry_relative`/`entry_kind` describe the
/// outcome (the serve ops return terse payloads).
async fn remote_mutation(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    workspace: &str,
    op: &str,
    args: &serde_json::Value,
    operation: &str,
    entry_relative: String,
    entry_kind: &str,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    let target = match crate::target::resolve_target_for_workspace(app, &window, workspace).await? {
        crate::cli::CliTarget::Remote(t) => t,
        crate::cli::CliTarget::Local(_) => unreachable!("remote_mutation on local target"),
    };
    let pool = crate::serve::global_pool();
    crate::serve::fs_op(pool, &target, op, args).await?;
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: operation.to_string(),
        relative_path: entry_relative,
        kind: entry_kind.to_string(),
    })
}

#[tauri::command]
pub async fn workspace_create_file(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_dir: String,
    name: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    let relative = if relative_dir.is_empty() {
        name.clone()
    } else {
        format!("{relative_dir}/{name}")
    };
    if is_remote(&app, &window, &workspace).await {
        return remote_mutation(
            &app,
            &window,
            &workspace,
            "fs.write",
            &serde_json::json!({ "root": workspace, "path": relative, "base64": "" }),
            "create_file",
            relative,
            "file",
        )
        .await;
    }
    create_entry(Path::new(&workspace), &relative_dir, &name, false)
}

#[tauri::command]
pub async fn workspace_create_dir(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_dir: String,
    name: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    let relative = if relative_dir.is_empty() {
        name.clone()
    } else {
        format!("{relative_dir}/{name}")
    };
    if is_remote(&app, &window, &workspace).await {
        return remote_mutation(
            &app,
            &window,
            &workspace,
            "fs.mkdir",
            &serde_json::json!({ "root": workspace, "path": relative }),
            "create_dir",
            relative,
            "dir",
        )
        .await;
    }
    create_entry(Path::new(&workspace), &relative_dir, &name, true)
}

#[tauri::command]
pub async fn workspace_copy_entry(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    source_relative_path: String,
    destination_relative_dir: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    let file_name = source_relative_path
        .rsplit('/')
        .next()
        .unwrap_or("copy")
        .to_string();
    let new_relative = if destination_relative_dir.is_empty() {
        file_name.clone()
    } else {
        format!("{}/{}", destination_relative_dir, file_name)
    };
    if is_remote(&app, &window, &workspace).await {
        // Remote copy = fs.read + fs.write over the pooled session (files
        // only for now; a bounded remote dir copy rides a later fs.copy op).
        let target =
            match crate::target::resolve_target_for_workspace(&app, &window, &workspace).await? {
                crate::cli::CliTarget::Remote(t) => t,
                crate::cli::CliTarget::Local(_) => unreachable!(),
            };
        let pool = crate::serve::global_pool();
        let data = crate::serve::fs_op(
            pool,
            &target,
            "fs.read",
            &serde_json::json!({ "root": workspace, "path": source_relative_path,
                                 "maxBytes": 64 * 1024 * 1024 }),
        )
        .await?;
        if data
            .get("truncated")
            .and_then(|v| v.as_bool())
            .unwrap_or(true)
        {
            return Err(WorkbenchError::input_too_large()
                .with_detail("remote copy supports files up to 64 MiB"));
        }
        let b64 = data
            .get("base64")
            .and_then(|v| v.as_str())
            .unwrap_or_default()
            .to_string();
        return remote_mutation(
            &app,
            &window,
            &workspace,
            "fs.write",
            &serde_json::json!({ "root": workspace, "path": new_relative, "base64": b64 }),
            "copy",
            new_relative,
            "file",
        )
        .await;
    }
    copy_entry(
        Path::new(&workspace),
        &source_relative_path,
        &destination_relative_dir,
    )
}

#[tauri::command]
pub async fn workspace_move(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_path: String,
    destination_dir: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    validate_relative(&relative_path)?;
    validate_relative_or_root(&destination_dir)?;
    let name = validate_basename(relative_path.rsplit('/').next().unwrap_or(""))?;
    let relative = if destination_dir.is_empty() { name.clone() } else { format!("{destination_dir}/{name}") };
    if is_remote(&app, &window, &workspace).await {
        return remote_mutation(&app, &window, &workspace, "fs.move",
            &serde_json::json!({"root": workspace, "from": relative_path, "to": relative}),
            "move", relative, "entry").await;
    }
    let root = Path::new(&workspace);
    let source = resolve_existing(root, &relative_path)?;
    let dest = resolve_contained_dir(root, &destination_dir)?;
    let target = dest.join(&name);
    if source.is_dir() && dest.starts_with(&source) {
        return Err(WorkbenchError::workspace_invalid().with_detail("destination is inside source"));
    }
    if exists_nofollow(&target) { return Err(WorkbenchError::workspace_conflict()); }
    // Refuse linked source paths: canonicalization must never move the referent.
    let lexical = canonicalize_lenient(root)?.join(validate_relative(&relative_path)?);
    if !path_eq(&lexical, &source) { return Err(WorkbenchError::workspace_invalid()); }
    let kind = if source.is_dir() { "dir" } else { "file" };
    move_exclusive(&source, &target).map_err(map_io_err)?;
    Ok(WorkspaceMutationResult { schema_version: 1, operation: "move".into(), relative_path: relative, kind: kind.into() })
}

#[cfg(windows)]
fn move_exclusive(source: &Path, target: &Path) -> std::io::Result<()> {
    use std::os::windows::ffi::OsStrExt;
    #[link(name = "kernel32")]
    extern "system" { fn MoveFileW(from: *const u16, to: *const u16) -> i32; }
    let wide = |p: &Path| p.as_os_str().encode_wide().chain(Some(0)).collect::<Vec<_>>();
    if unsafe { MoveFileW(wide(source).as_ptr(), wide(target).as_ptr()) } != 0 { Ok(()) }
    else { Err(std::io::Error::last_os_error()) }
}

#[cfg(unix)]
fn move_exclusive(source: &Path, target: &Path) -> std::io::Result<()> {
    use std::{ffi::CString, os::unix::ffi::OsStrExt};
    let src = CString::new(source.as_os_str().as_bytes())?;
    let dst = CString::new(target.as_os_str().as_bytes())?;
    #[cfg(target_os = "linux")]
    let rc = unsafe { libc::syscall(libc::SYS_renameat2, libc::AT_FDCWD, src.as_ptr(), libc::AT_FDCWD, dst.as_ptr(), libc::RENAME_NOREPLACE) };
    #[cfg(target_os = "macos")]
    let rc = unsafe { libc::renamex_np(src.as_ptr(), dst.as_ptr(), libc::RENAME_EXCL) };
    if rc == 0 { Ok(()) } else { Err(std::io::Error::last_os_error()) }
}

#[tauri::command]
pub async fn workspace_rename(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_path: String,
    new_name: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    if relative_path.is_empty() {
        return Err(WorkbenchError::workspace_invalid()
            .with_detail("cannot rename the workspace root"));
    }
    let new_name = validate_basename(&new_name)?;
    let (parent, _old) = match relative_path.rsplit_once('/') {
        Some((p, n)) => (p.to_string(), n.to_string()),
        None => (String::new(), relative_path.clone()),
    };
    let new_relative = if parent.is_empty() {
        new_name.clone()
    } else {
        format!("{parent}/{new_name}")
    };
    if is_remote(&app, &window, &workspace).await {
        return remote_mutation(
            &app,
            &window,
            &workspace,
            "fs.rename",
            &serde_json::json!({ "root": workspace, "from": relative_path, "to": new_relative }),
            "rename",
            new_relative,
            "file",
        )
        .await;
    }
    rename_entry(Path::new(&workspace), &relative_path, &new_name)
}

// -- v2.1.13 (changes-page): read-only git integration ----------------------
//
// The changes page upgrades to vscode-SCM semantics when the workspace IS a
// git repository on the LOCAL machine. STRICTLY read-only: status / diff /
// rev-parse only - no stage/commit/discard (that writes the user's repo and
// needs its own ruling). Remote workspaces never enter this path: git spawns
// locally, and a POSIX path simply fails the probe -> available=false. The
// autocrlf override precedes the subcommand (`git -c key=val status`), which
// is the only order git accepts.

/// 512 KB diff read budget (same discipline as the old preview budget).
const DIFF_BUDGET: usize = 512 * 1024;

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceGitInfo {
    pub available: bool,
    pub branch: String,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceGitStatusEntry {
    pub path: String,
    pub x: String,
    pub y: String,
    pub rename_from: Option<String>,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct WorkspaceGitDiff {
    pub unified: String,
    pub binary: bool,
    pub truncated: bool,
}

fn run_git(workspace: &Path, args: &[&str]) -> Result<std::process::Output, WorkbenchError> {
    std::process::Command::new("git")
        .arg("-c")
        .arg("core.autocrlf=false")
        .args(args)
        .current_dir(workspace)
        .output()
        .map_err(|e| WorkbenchError::usage(format!("git unavailable: {e}")))
}

fn git_available(workspace: &Path) -> bool {
    matches!(
        run_git(workspace, &["rev-parse", "--is-inside-work-tree"]),
        Ok(out) if out.status.success()
    )
}

#[tauri::command]
pub async fn workspace_git_info(workspace: String) -> Result<WorkspaceGitInfo, WorkbenchError> {
    let ws = Path::new(&workspace);
    if !git_available(ws) {
        return Ok(WorkspaceGitInfo {
            available: false,
            branch: String::new(),
        });
    }
    let out = run_git(ws, &["rev-parse", "--abbrev-ref", "HEAD"])?;
    let branch = String::from_utf8_lossy(&out.stdout).trim().to_string();
    Ok(WorkspaceGitInfo {
        available: true,
        branch,
    })
}

/// porcelain v1 -z: `XY <path>\0[<origPath>\0]` entries. Paths are repo-
/// relative; when the workspace sits inside a bigger repo the entries are
/// filtered down to the workspace's own prefix (rev-parse --show-prefix).
#[tauri::command]
pub async fn workspace_git_status(
    workspace: String,
) -> Result<Vec<WorkspaceGitStatusEntry>, WorkbenchError> {
    let ws = Path::new(&workspace);
    if !git_available(ws) {
        return Ok(Vec::new());
    }
    let out = run_git(
        ws,
        &["status", "--porcelain=v1", "-z", "--untracked-files=all"],
    )?;
    if !out.status.success() {
        return Err(WorkbenchError::usage(format!(
            "git status failed: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        )));
    }
    let prefix_out = run_git(ws, &["rev-parse", "--show-prefix"])?;
    let prefix = String::from_utf8_lossy(&prefix_out.stdout)
        .trim()
        .to_string();

    let text = String::from_utf8_lossy(&out.stdout);
    let mut fields = text.split('\0');
    let mut entries = Vec::new();
    while let Some(head) = fields.next() {
        if head.is_empty() {
            break;
        }
        if head.len() < 4 {
            continue;
        }
        let x = head[..1].to_string();
        let y = head[1..2].to_string();
        let path = head[3..].to_string();
        let renamed = x == "R" || x == "C" || y == "R" || y == "C";
        let rename_from = if renamed {
            fields.next().map(|f| {
                let f = f.trim_start();
                f.strip_prefix(&prefix).unwrap_or(f).to_string()
            })
        } else {
            None
        };
        let Some(stripped) = path.strip_prefix(&prefix) else {
            continue;
        };
        let stripped = stripped.trim_start_matches('/').to_string();
        if stripped.is_empty() {
            continue;
        }
        entries.push(WorkspaceGitStatusEntry {
            path: stripped,
            x,
            y,
            rename_from,
        });
    }
    Ok(entries)
}

/// Unified diff for one workspace-relative path. Binary files are flagged,
/// not rendered; output is budget-truncated like the old preview was.
#[tauri::command]
pub async fn workspace_git_diff(
    workspace: String,
    relative_path: String,
) -> Result<WorkspaceGitDiff, WorkbenchError> {
    let ws = Path::new(&workspace);
    if !git_available(ws) {
        return Err(WorkbenchError::usage(
            "git view requires a local git repository",
        ));
    }
    // containment: reuse the explorer gate before anything touches git
    let _ = resolve_contained(ws, &relative_path)?;
    let rel = relative_path.replace('\\', "/");
    let out = run_git(ws, &["diff", "--no-color", "-U3", "--", &rel])?;
    if !out.status.success() {
        return Err(WorkbenchError::usage(format!(
            "git diff failed: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        )));
    }
    let stdout = String::from_utf8_lossy(&out.stdout);
    let binary = stdout.starts_with("Binary files");
    let mut unified = stdout.into_owned();
    let truncated = unified.len() > DIFF_BUDGET;
    if truncated {
        unified.truncate(DIFF_BUDGET);
        while !unified.is_char_boundary(unified.len()) {
            unified.pop();
        }
        unified.push_str("\n… <truncated>");
    }
    Ok(WorkspaceGitDiff {
        unified,
        binary,
        truncated,
    })
}
#[cfg(test)]
mod explorer_tests {
    use super::*;
    use std::fs;
    use tempfile::tempdir;

    #[test]
    fn listing_is_lazy_ignores_and_sorts() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("node_modules")).unwrap();
        fs::create_dir_all(dir.path().join("src")).unwrap();
        fs::create_dir_all(dir.path().join(".git")).unwrap();
        fs::write(dir.path().join("z_file.txt"), "z").unwrap();
        fs::write(dir.path().join("a_file.txt"), "a").unwrap();

        let res = list_workspace(dir.path(), "", 0, false, &[]).unwrap();
        let names: Vec<&str> = res.nodes.iter().map(|n| n.name.as_str()).collect();
        // dirs first (src), then files sorted; .git and node_modules ignored.
        assert_eq!(names, vec!["src", "a_file.txt", "z_file.txt"]);
        assert_eq!(res.nodes[0].kind, "dir");
        assert_eq!(res.nodes[0].expandable, true);
    }

    #[test]
    fn listing_root_does_not_recurse() {
        // A-WX01-1: listing the root must only read the root directory; deeply
        // nested children are NOT scanned until their parent is listed.
        let dir = tempdir().unwrap();
        for i in 0..200 {
            let path = dir.path().join(format!("d{i:03}"));
            fs::create_dir_all(path.join("a/b/c/deep")).unwrap();
            for j in 0..50 {
                fs::write(path.join("a/b/c/deep").join(format!("f{j:02}.txt")), "x").unwrap();
            }
        }
        let res = list_workspace(dir.path(), "", 0, false, &[]).unwrap();
        assert_eq!(res.nodes.len(), 200); // exactly the top-level dirs
        assert!(res.nodes.iter().all(|n| n.kind == "dir"));
        // No child of any top-level dir appears.
        assert!(res.nodes.iter().all(|n| !n.relative_path.contains('/')));
    }

    #[test]
    fn listing_paginates() {
        let dir = tempdir().unwrap();
        for i in 0..250 {
            fs::write(dir.path().join(format!("f{i:03}.txt")), "x").unwrap();
        }
        let page1 = list_workspace(dir.path(), "", 0, false, &[]).unwrap();
        assert_eq!(page1.nodes.len(), 200);
        assert!(page1.next_cursor.is_some());
        let page2 = list_workspace(
            dir.path(),
            "",
            page1.next_cursor.unwrap().parse().unwrap(),
            false,
            &[],
        )
        .unwrap();
        assert_eq!(page2.nodes.len(), 50);
        assert!(page2.next_cursor.is_none());
    }

    #[test]
    fn subdir_listing_uses_relative() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("src/sub")).unwrap();
        fs::write(dir.path().join("src/sub/out.txt"), "x").unwrap();
        let res = list_workspace(dir.path(), "src/sub", 0, false, &[]).unwrap();
        assert_eq!(res.nodes.len(), 1);
        assert_eq!(res.nodes[0].relative_path, "src/sub/out.txt");
    }

    #[test]
    fn listing_hides_transient_temp_files() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("report.md"), "x").unwrap();
        fs::write(dir.path().join("report.md.tmp.1234"), "x").unwrap();
        fs::write(dir.path().join("report.md.tmp"), "x").unwrap();
        fs::write(dir.path().join("notes.md~"), "x").unwrap();
        let res = list_workspace(dir.path(), "", 0, false, &[]).unwrap();
        let names: Vec<&str> = res.nodes.iter().map(|n| n.name.as_str()).collect();
        assert_eq!(names, vec!["report.md"]);
    }

    #[test]
    fn listing_merges_user_exclusions() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("scratch")).unwrap();
        fs::write(dir.path().join("keep.md"), "x").unwrap();
        let extra = vec!["scratch".to_string()];
        let res = list_workspace(dir.path(), "", 0, false, &extra).unwrap();
        assert_eq!(res.nodes.len(), 1);
        assert_eq!(res.nodes[0].name, "keep.md");
    }

    #[test]
    fn preview_respects_budget_and_media_type() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("doc.md"), "# hello\nworld\n").unwrap();
        let p = preview_path(dir.path(), "doc.md").unwrap();
        assert_eq!(p.media_type, "text/markdown");
        assert!(p.text.as_deref().unwrap().contains("hello"));
        assert!(p.base64.is_none());
        assert!(!p.truncated);

        fs::write(
            dir.path().join("big.txt"),
            "x".repeat((PREVIEW_BUDGET + 10) as usize),
        )
        .unwrap();
        let big = preview_path(dir.path(), "big.txt").unwrap();
        assert!(big.truncated);
    }

    #[test]
    fn copy_path_returns_contained_absolute() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("a.md"), "x").unwrap();
        let c = copy_path(dir.path(), "a.md").unwrap();
        assert!(c.absolute_path.ends_with("a.md"));
        assert!(copy_path(dir.path(), "../escape").is_err());
    }
}

/// Path-identity: Windows filesystems are case-insensitive; POSIX are not.
#[allow(dead_code)] // used by is_inside on all platforms
fn path_eq(a: &Path, b: &Path) -> bool {
    #[cfg(windows)]
    {
        // Compare normalized component-wise, case-folded, ignoring any prefix
        // differences that `canonicalize` already resolved.
        let norm = |p: &Path| {
            p.components()
                .filter_map(|c| match c {
                    Component::Normal(s) => Some(s.to_string_lossy().to_lowercase()),
                    _ => None,
                })
                .collect::<Vec<_>>()
        };
        let (na, nb) = (norm(a), norm(b));
        // Both canonicalized paths share the same prefix by construction.
        na == nb
    }
    #[cfg(not(windows))]
    {
        a == b
    }
}

/// Canonicalize `p`; on failure fall back to the deepest existing ancestor so
/// missing targets still get a deterministic, checked base (R3-12 TOCTOU: we
/// re-canonicalize at open time, not trust a cached path).
fn canonicalize_lenient(p: &Path) -> Result<PathBuf, WorkbenchError> {
    if let Ok(c) = std::fs::canonicalize(p) {
        return Ok(c);
    }
    // Walk up to the nearest existing ancestor and rebuild the suffix.
    let mut suffix: Vec<std::ffi::OsString> = Vec::new();
    let mut cur = p.to_path_buf();
    loop {
        if let Ok(c) = std::fs::canonicalize(&cur) {
            let mut out = c;
            for part in suffix.iter().rev() {
                out.push(part);
            }
            return Ok(out);
        }
        match cur.file_name() {
            Some(name) => suffix.push(name.to_os_string()),
            None => break,
        }
        cur.pop();
    }
    Err(WorkbenchError::workspace_invalid()
        .with_detail(format!("cannot canonicalize: {}", p.display())))
}

/// True when `target` is strictly inside `base` (component-aware, so
/// `/ws` does not contain `/wspace`).
fn is_inside(base: &Path, target: &Path) -> bool {
    #[cfg(windows)]
    let target_norm: Vec<String> = target
        .components()
        .filter_map(|c| match c {
            Component::Normal(s) => Some(s.to_string_lossy().to_lowercase()),
            _ => None,
        })
        .collect();
    #[cfg(not(windows))]
    let target_norm: Vec<String> = target
        .components()
        .filter_map(|c| match c {
            Component::Normal(s) => Some(s.to_string_lossy().into_owned()),
            _ => None,
        })
        .collect();
    #[cfg(windows)]
    let base_norm: Vec<String> = base
        .components()
        .filter_map(|c| match c {
            Component::Normal(s) => Some(s.to_string_lossy().to_lowercase()),
            _ => None,
        })
        .collect();
    #[cfg(not(windows))]
    let base_norm: Vec<String> = base
        .components()
        .filter_map(|c| match c {
            Component::Normal(s) => Some(s.to_string_lossy().into_owned()),
            _ => None,
        })
        .collect();

    target_norm.len() > base_norm.len() && target_norm[..base_norm.len()] == base_norm[..]
}

/// Validate a workspace-relative path string (syntax gate, mirrors the CLI).
/// Returns the normalized relative path.
fn validate_relative(raw: &str) -> Result<String, WorkbenchError> {
    if raw.is_empty() || raw.trim().is_empty() {
        return Err(WorkbenchError::workspace_invalid().with_detail("empty path"));
    }
    if raw.contains('\0') || raw.chars().any(|c| c.is_control()) {
        return Err(WorkbenchError::workspace_invalid().with_detail("control characters"));
    }
    if raw.starts_with('/') {
        return Err(WorkbenchError::workspace_invalid().with_detail("absolute path"));
    }
    #[cfg(windows)]
    if raw.contains('\\')
        || raw.starts_with("\\\\")
        || raw.as_bytes().get(1).is_some_and(|b| *b == b':')
    {
        return Err(WorkbenchError::workspace_invalid()
            .with_detail("backslash / drive / UNC not allowed in relative path"));
    }
    #[cfg(not(windows))]
    if raw.contains('\\') {
        return Err(WorkbenchError::workspace_invalid().with_detail("backslash not allowed"));
    }
    // Traversal: reject `..` at any position.
    for comp in raw.split('/') {
        if comp == ".." {
            return Err(WorkbenchError::workspace_invalid().with_detail("'..' traversal"));
        }
    }
    Ok(raw.trim_matches('/').to_string())
}

/// Resolve a workspace-relative path to a canonical target guaranteed to be
/// inside the canonical workspace.
///
/// * `workspace` — the user's workspace root (not necessarily canonical).
/// * `relative` — workspace-relative path from the artifact/CLI contract.
///
/// Returns the canonical absolute target path. Errors are stable
/// `WB_ERR_WORKSPACE_INVALID` (path policy) — raw OS errors are never surfaced
/// as the primary message.
pub fn resolve_contained(workspace: &Path, relative: &str) -> Result<PathBuf, WorkbenchError> {
    let ws = canonicalize_lenient(workspace)?;
    if relative.is_empty() {
        // Empty relative means the workspace root itself (e.g. listing it).
        return Ok(ws);
    }
    let rel = validate_relative(relative)?;
    let target = ws.join(&rel);

    // Canonicalize leniently so a *deleted* target still yields a deterministic
    // path whose existing ancestor is checked below.
    let canon = canonicalize_lenient(&target)?;

    if !is_inside(&ws, &canon) {
        return Err(WorkbenchError::workspace_invalid()
            .with_detail(format!("path escapes workspace: {}", relative)));
    }
    if path_eq(&canon, &ws) {
        return Err(WorkbenchError::workspace_invalid().with_detail("target is the workspace root"));
    }
    Ok(canon)
}

fn validate_relative_or_root(raw: &str) -> Result<String, WorkbenchError> {
    if raw.is_empty() {
        return Ok(String::new());
    }
    validate_relative(raw)
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceBatchFailure {
    pub relative_path: String,
    pub code: String,
    pub detail: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceBatchResult {
    pub schema_version: u64,
    pub operation: String,
    pub results: Vec<WorkspaceMutationResult>,
    pub failures: Vec<WorkspaceBatchFailure>,
}

#[derive(Debug, Clone, Serialize)]
pub struct WorkspaceClipboardResult {
    pub schema_version: u64,
    pub count: usize,
    pub explorer_compatible: bool,
}

pub fn delete_entry(
    workspace: &Path,
    relative_path: &str,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    if relative_path.is_empty() {
        return Err(WorkbenchError::workspace_invalid().with_detail("cannot delete workspace root"));
    }
    let path = resolve_existing(workspace, relative_path)?;
    let kind = if path.is_dir() { "dir" } else { "file" };
    if path.is_dir() {
        fs::remove_dir_all(&path).map_err(map_io_err)?;
    } else {
        fs::remove_file(&path).map_err(map_io_err)?;
    }
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: "delete".into(),
        relative_path: relative_path.to_string(),
        kind: kind.into(),
    })
}

fn clipboard_error(detail: impl std::fmt::Display) -> WorkbenchError {
    WorkbenchError::usage(format!("clipboard: {detail}"))
}

#[cfg(target_os = "windows")]
mod windows_file_clipboard {
    use super::{clipboard_error, WorkbenchError};
    use std::path::PathBuf;
    use windows_sys::Win32::Foundation::GlobalFree;
    use windows_sys::Win32::System::DataExchange::{
        CloseClipboard, EmptyClipboard, GetClipboardData, OpenClipboard, SetClipboardData,
    };
    use windows_sys::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GHND};
    use windows_sys::Win32::System::Ole::CF_HDROP;

    fn open_clipboard() -> Result<(), WorkbenchError> {
        // SAFETY: no window ownership is needed; all access is closed on every
        // return path. The APIs only read/write the process clipboard.
        if unsafe { OpenClipboard(std::ptr::null_mut()) } != 0 {
            return Ok(());
        }
        Err(clipboard_error("OpenClipboard failed"))
    }

    pub fn set_paths(paths: &[PathBuf]) -> Result<(), WorkbenchError> {
        if paths.is_empty() {
            return Err(clipboard_error("no files"));
        }
        let mut wide: Vec<u16> = Vec::new();
        for path in paths {
            wide.extend(path.as_os_str().to_string_lossy().encode_utf16());
            wide.push(0);
        }
        wide.push(0);
        // DROPFILES: u32 offset + POINT (two i32) + BOOL. The list starts at
        // offset 20 and uses UTF-16 paths with a terminating empty string.
        const HEADER: usize = 20;
        let bytes = HEADER + wide.len() * 2;
        let mut h = std::ptr::null_mut();
        let mut result = Err(clipboard_error("clipboard rejected the file list"));
        // SAFETY: the allocation is sized exactly for header + double-NUL UTF-16.
        unsafe {
            open_clipboard()?;
            if EmptyClipboard() != 0 {
                h = GlobalAlloc(GHND, bytes);
                let locked = GlobalLock(h) as *mut u8;
                if !locked.is_null() {
                    std::ptr::write_bytes(locked, 0, bytes);
                    std::ptr::copy_nonoverlapping(
                        (HEADER as u32).to_ne_bytes().as_ptr(),
                        locked,
                        4,
                    );
                    std::ptr::copy_nonoverlapping(1u32.to_ne_bytes().as_ptr(), locked.add(16), 4);
                    std::ptr::copy_nonoverlapping(
                        wide.as_ptr() as *const u8,
                        locked.add(HEADER),
                        wide.len() * 2,
                    );
                    let _ = GlobalUnlock(h);
                    if !SetClipboardData(CF_HDROP as u32, h as _).is_null() {
                        // Ownership transferred to the clipboard on success.
                        h = std::ptr::null_mut();
                        result = Ok(());
                    }
                }
            }
            CloseClipboard();
            if !h.is_null() {
                let _ = GlobalFree(h);
            }
        }
        result
    }

    pub fn get_paths() -> Result<Vec<PathBuf>, WorkbenchError> {
        let mut out: Vec<PathBuf> = Vec::new();
        // SAFETY: the clipboard handle is locked only for the bounded read and
        // always unlocked before CloseClipboard.
        unsafe {
            open_clipboard()?;
            let h = GetClipboardData(CF_HDROP as u32);
            if !h.is_null() {
                let locked = GlobalLock(h as _) as *const u8;
                if !locked.is_null() {
                    let header = std::ptr::read_unaligned(locked as *const u32) as usize;
                    if header > 0 && header < 1024 {
                        let chars = locked.add(header) as *const u16;
                        let mut len = 0usize;
                        while *chars.add(len) != 0 {
                            len += 1;
                        }
                        let wide = std::slice::from_raw_parts(chars, len);
                        out.extend(
                            String::from_utf16_lossy(wide)
                                .split('\0')
                                .filter(|value| !value.is_empty())
                                .map(PathBuf::from),
                        );
                    }
                    let _ = GlobalUnlock(h as _);
                }
            }
            CloseClipboard();
        }
        if out.is_empty() {
            Err(clipboard_error(
                "the clipboard does not contain a file list",
            ))
        } else {
            Ok(out)
        }
    }
}

/// Copy one host clipboard entry into a contained workspace destination.
/// Destination names are never clobbered; recursive directory copy remains
/// bounded and staged by the same helpers used by in-app copy.
fn copy_external_entry(
    workspace: &Path,
    source: &Path,
    destination_relative_dir: &str,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    let source = source.canonicalize().map_err(|e| {
        WorkbenchError::workspace_not_found().with_detail(format!("clipboard source: {e}"))
    })?;
    let ws = canonicalize_lenient(workspace)?;
    let dest_dir = resolve_contained_dir(workspace, destination_relative_dir)?;
    let is_dir = source.is_dir();
    if is_dir && (path_eq(&source, &dest_dir) || is_inside(&source, &dest_dir)) {
        return Err(WorkbenchError::workspace_invalid()
            .with_detail("cannot copy a directory into its descendant"));
    }
    let name = source
        .file_name()
        .and_then(|value| value.to_str())
        .ok_or_else(|| {
            WorkbenchError::workspace_invalid().with_detail("unreadable clipboard name")
        })?
        .to_string();
    let mut output_name = name.clone();
    let mut attempt = 2;
    while exists_nofollow(&dest_dir.join(&output_name)) {
        output_name = format!("{name} ({attempt})");
        attempt += 1;
        if attempt > 100 {
            return Err(WorkbenchError::workspace_conflict());
        }
    }
    let final_target = dest_dir.join(&output_name);
    let temp = dest_dir.join(copy_temp_name(&name));
    let copy_result = if is_dir {
        let staged = fs::create_dir(&temp).map_err(map_io_err);
        if let Err(e) = staged {
            Err(e)
        } else {
            let mut budget = 0usize;
            copy_dir_recursive(&source, &temp, &ws, &mut budget)
        }
    } else {
        fs::copy(&source, &temp).map(|_| ()).map_err(map_io_err)
    };
    if let Err(e) = copy_result {
        if temp.is_dir() {
            let _ = fs::remove_dir_all(&temp);
        } else {
            let _ = fs::remove_file(&temp);
        }
        return Err(e);
    }
    if let Err(e) = fs::rename(&temp, &final_target) {
        if temp.is_dir() {
            let _ = fs::remove_dir_all(&temp);
        } else {
            let _ = fs::remove_file(&temp);
        }
        return Err(map_io_err(e));
    }
    let relative = if destination_relative_dir.is_empty() {
        output_name
    } else {
        format!("{destination_relative_dir}/{output_name}")
    };
    Ok(WorkspaceMutationResult {
        schema_version: 1,
        operation: "paste".into(),
        relative_path: relative,
        kind: if is_dir { "dir" } else { "file" }.into(),
    })
}

fn local_batch_copy(
    workspace: &Path,
    sources: &[String],
    destination_relative_dir: &str,
) -> WorkspaceBatchResult {
    let mut results = Vec::new();
    let mut failures = Vec::new();
    for source in sources {
        match copy_entry(workspace, source, destination_relative_dir) {
            Ok(result) => results.push(result),
            Err(e) => failures.push(WorkspaceBatchFailure {
                relative_path: source.clone(),
                code: e.code,
                detail: e.technical_detail.unwrap_or_default(),
            }),
        }
    }
    WorkspaceBatchResult {
        schema_version: 1,
        operation: "copy".into(),
        results,
        failures,
    }
}

#[tauri::command]
pub async fn workspace_delete_entry(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    relative_path: String,
) -> Result<WorkspaceMutationResult, WorkbenchError> {
    if is_remote(&app, &window, &workspace).await {
        let relative = validate_relative(&relative_path)?;
        return remote_mutation(
            &app,
            &window,
            &workspace,
            "fs.delete",
            &serde_json::json!({ "root": workspace, "path": relative }),
            "delete",
            relative,
            "file",
        )
        .await;
    }
    tauri::async_runtime::spawn_blocking(move || {
        delete_entry(Path::new(&workspace), &relative_path)
    })
    .await
    .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?
}

#[tauri::command]
pub async fn workspace_copy_entries_to_system_clipboard(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    source_relative_paths: Vec<String>,
) -> Result<WorkspaceClipboardResult, WorkbenchError> {
    if is_remote(&app, &window, &workspace).await {
        return Err(WorkbenchError::usage(
            "system file clipboard is only available for a local workspace",
        ));
    }
    let mut unique: Vec<String> = Vec::new();
    let mut seen = std::collections::HashSet::new();
    for source in source_relative_paths {
        if source.is_empty() || !seen.insert(source.clone()) {
            continue;
        }
        unique.push(source);
    }
    let paths = tauri::async_runtime::spawn_blocking(move || {
        let base = Path::new(&workspace);
        let mut paths = Vec::new();
        for source in unique {
            paths.push(resolve_existing(base, &source)?);
        }
        Ok::<_, WorkbenchError>(paths)
    })
    .await
    .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))??;

    #[cfg(target_os = "windows")]
    {
        windows_file_clipboard::set_paths(&paths)?;
        return Ok(WorkspaceClipboardResult {
            schema_version: 1,
            count: paths.len(),
            explorer_compatible: true,
        });
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = paths;
        Err(WorkbenchError::usage(
            "system file clipboard is only implemented on Windows",
        ))
    }
}

#[tauri::command]
pub async fn workspace_paste_system_clipboard(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    destination_relative_dir: String,
) -> Result<WorkspaceBatchResult, WorkbenchError> {
    if is_remote(&app, &window, &workspace).await {
        return Err(WorkbenchError::usage(
            "system file clipboard cannot paste into a remote workspace",
        ));
    }
    let destination = validate_relative_or_root(&destination_relative_dir)?;
    #[cfg(target_os = "windows")]
    {
        let sources = tauri::async_runtime::spawn_blocking(windows_file_clipboard::get_paths)
            .await
            .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))??;
        tauri::async_runtime::spawn_blocking(move || {
            let base = Path::new(&workspace);
            let mut results = Vec::new();
            let mut failures = Vec::new();
            for source in sources {
                let display = source.to_string_lossy().to_string();
                match copy_external_entry(base, &source, &destination) {
                    Ok(result) => results.push(result),
                    Err(e) => failures.push(WorkspaceBatchFailure {
                        relative_path: display,
                        code: e.code,
                        detail: e.technical_detail.unwrap_or_default(),
                    }),
                }
            }
            Ok(WorkspaceBatchResult {
                schema_version: 1,
                operation: "paste".into(),
                results,
                failures,
            })
        })
        .await
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = (workspace, destination);
        Err(WorkbenchError::usage(
            "system file clipboard is only implemented on Windows",
        ))
    }
}

#[tauri::command]
pub async fn workspace_paste_entries(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    source_relative_paths: Vec<String>,
    destination_relative_dir: String,
) -> Result<WorkspaceBatchResult, WorkbenchError> {
    let destination = validate_relative_or_root(&destination_relative_dir)?;
    if is_remote(&app, &window, &workspace).await {
        let target =
            match crate::target::resolve_target_for_workspace(&app, &window, &workspace).await? {
                crate::cli::CliTarget::Remote(t) => t,
                crate::cli::CliTarget::Local(_) => unreachable!(),
            };
        let pool = crate::serve::global_pool();
        let mut results = Vec::new();
        let mut failures = Vec::new();
        for source in source_relative_paths {
            if source.is_empty() {
                continue;
            }
            let name = source.rsplit('/').next().unwrap_or("copy").to_string();
            let new_relative = if destination.is_empty() {
                name.clone()
            } else {
                format!("{destination}/{name}")
            };
            let read = crate::serve::fs_op(
                pool,
                &target,
                "fs.read",
                &serde_json::json!({ "root": workspace, "path": source, "maxBytes": 64 * 1024 * 1024 }),
            )
            .await;
            let data = match read {
                Ok(value) => value,
                Err(e) => {
                    failures.push(WorkspaceBatchFailure {
                        relative_path: source,
                        code: e.code,
                        detail: e.technical_detail.unwrap_or_default(),
                    });
                    continue;
                }
            };
            if data
                .get("truncated")
                .and_then(|v| v.as_bool())
                .unwrap_or(true)
            {
                failures.push(WorkspaceBatchFailure {
                    relative_path: source,
                    code: "WB_ERR_INPUT_TOO_LARGE".into(),
                    detail: "remote paste supports files up to 64 MiB".into(),
                });
                continue;
            }
            let base64 = data
                .get("base64")
                .and_then(|v| v.as_str())
                .unwrap_or_default()
                .to_string();
            match crate::serve::fs_op(
                pool,
                &target,
                "fs.write",
                &serde_json::json!({ "root": workspace, "path": new_relative, "base64": base64 }),
            )
            .await
            {
                Ok(_) => results.push(WorkspaceMutationResult {
                    schema_version: 1,
                    operation: "copy".into(),
                    relative_path: new_relative,
                    kind: "file".into(),
                }),
                Err(e) => failures.push(WorkspaceBatchFailure {
                    relative_path: source,
                    code: e.code,
                    detail: e.technical_detail.unwrap_or_default(),
                }),
            }
        }
        return Ok(WorkspaceBatchResult {
            schema_version: 1,
            operation: "copy".into(),
            results,
            failures,
        });
    }
    tauri::async_runtime::spawn_blocking(move || {
        Ok(local_batch_copy(
            Path::new(&workspace),
            &source_relative_paths,
            &destination,
        ))
    })
    .await
    .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::tempdir;

    #[test]
    fn record_images_are_bounded_rasters_not_active_markup() {
        assert!(record_image_data_url(b"\x89PNG\r\n\x1a\n")
            .unwrap()
            .starts_with("data:image/png;base64,"));
        assert!(record_image_data_url(b"<svg onload='alert(1)'/>").is_err());
        assert!(record_image_data_url(&vec![0; RECORD_IMAGE_MAX + 1]).is_err());
    }

    #[cfg(unix)]
    use std::os::unix::fs::symlink;

    // -- b13: SSH-native remote path/root normalization ----------------------

    #[test]
    fn normalizes_remote_paths_without_home_pin() {
        assert_eq!(normalize_remote_path("/").unwrap(), "/");
        assert_eq!(
            normalize_remote_path("/home/tv/a/../b/").unwrap(),
            "/home/tv/b"
        );
        assert_eq!(
            normalize_remote_path("c:\\Users\\admin\\proj").unwrap(),
            "C:/Users/admin/proj"
        );
        assert_eq!(normalize_remote_path("C:/").unwrap(), "C:/");
        assert!(normalize_remote_path("relative/path").is_err());
        assert!(normalize_remote_path("/home/tv/../../../secret").is_err());
        assert!(normalize_remote_path("C:/../secret").is_err());
    }

    #[test]
    fn remote_navigation_root_reaches_any_drive_or_posix_root() {
        assert_eq!(remote_navigation_root("C:\\Users\\admin").unwrap(), "C:/");
        assert_eq!(remote_navigation_root("D:/Projects/AISC").unwrap(), "D:/");
        assert_eq!(remote_navigation_root("/home/admin/project").unwrap(), "/");
    }

    #[test]
    fn remote_roots_parse_and_fallback_to_home_drive() {
        let data = serde_json::json!({"roots": [
            {"name": "C:", "path": "C:\\"},
            {"name": "D:", "path": "D:/"}
        ]});
        let roots = remote_roots_from_value(Some(&data), Some("C:\\Users\\admin"));
        assert_eq!(roots[0].path, "C:/");
        assert_eq!(roots[1].path, "D:/");

        let fallback = remote_roots_from_value(None, Some("C:\\Users\\admin"));
        assert_eq!(
            fallback,
            vec![RemoteRoot {
                name: "C:".into(),
                path: "C:/".into()
            }]
        );
        let posix = remote_roots_from_value(None, None);
        assert_eq!(
            posix,
            vec![RemoteRoot {
                name: "File System".into(),
                path: "/".into()
            }]
        );
    }

    #[test]
    fn recognizes_posix_and_windows_remote_absolute_paths() {
        assert!(is_remote_absolute_path("/home/admin/project"));
        assert!(is_remote_absolute_path("C:/Users/admin/project"));
        assert!(is_remote_absolute_path("C:\\Users\\admin\\project"));
        assert!(!is_remote_absolute_path("Users/admin/project"));
        assert!(!is_remote_absolute_path("relative"));
    }

    #[test]
    fn accepts_simple_relative() {
        let dir = tempdir().unwrap();
        let f = dir.path().join("a.md");
        fs::write(&f, "x").unwrap();
        let got = resolve_contained(dir.path(), "a.md").unwrap();
        assert!(got.ends_with("a.md"));
    }

    #[test]
    fn rejects_traversal_and_absolute() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("sub")).unwrap();
        for bad in ["../escape", "a/../../b", "/etc/passwd", "sub/../../etc"] {
            assert!(
                resolve_contained(dir.path(), bad).is_err(),
                "{bad} must fail"
            );
        }
    }

    #[cfg(windows)]
    #[test]
    fn rejects_backslash_drive_unc() {
        let dir = tempdir().unwrap();
        for bad in ["a\\b", "C:/x", "C:\\x", "\\\\server\\share"] {
            assert!(
                resolve_contained(dir.path(), bad).is_err(),
                "{bad} must fail"
            );
        }
    }

    #[cfg(unix)]
    #[test]
    fn symlink_escaping_workspace_is_rejected() {
        let dir = tempdir().unwrap();
        let outside = tempdir().unwrap();
        let secret = outside.path().join("secret.txt");
        fs::write(&secret, "top secret").unwrap();
        let link = dir.path().join("evil");
        symlink(&secret, &link).unwrap();
        let err = resolve_contained(dir.path(), "evil").unwrap_err();
        assert_eq!(err.code, "WB_ERR_WORKSPACE_INVALID");
    }

    #[cfg(unix)]
    #[test]
    fn symlink_inside_workspace_is_allowed() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("real")).unwrap();
        let target = dir.path().join("real").join("f.txt");
        fs::write(&target, "x").unwrap();
        symlink(&target, dir.path().join("alias.txt")).unwrap();
        let got = resolve_contained(dir.path(), "alias.txt").unwrap();
        assert!(got.ends_with("f.txt")); // canonical target, inside workspace
    }

    #[test]
    fn deleted_target_is_checked_against_existing_ancestor() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("sub")).unwrap();
        // Missing file inside an existing, checked ancestor.
        let got = resolve_contained(dir.path(), "sub/gone.md").unwrap();
        assert!(got.ends_with("sub/gone.md"));
        // A fully-missing path reconstructs from the canonical workspace root
        // and cannot escape (relative was validated: no '..', no absolute).
        let got2 = resolve_contained(dir.path(), "nope/deep/gone.md").unwrap();
        assert!(got2.ends_with("nope/deep/gone.md"));
    }

    #[test]
    fn component_aware_no_prefix_collision() {
        let dir = tempdir().unwrap();
        // A sibling prefix must NOT be treated as inside the workspace.
        let ws = dir.path().join("ws");
        let sibling = dir.path().join("wspace");
        fs::create_dir_all(&ws).unwrap();
        fs::create_dir_all(&sibling).unwrap();
        // Path inside the *sibling* is not in ws; but the relative form can't
        // express that without '..' (rejected). The component check is what
        // matters: joining "wspace/x" under ws gives ws/wspace/x, which stays
        // inside ws — so it must succeed, NOT prefix-collide with sibling.
        let got = resolve_contained(&ws, "wspace/x").unwrap();
        assert!(got.ends_with("ws/wspace/x"));
    }
}

/// Stage 11 (11b): contained mutation helpers — success, conflict, containment
/// and cleanup paths. All fixtures use tempdirs, never a real user directory.
#[cfg(test)]
mod mutation_tests {
    use super::*;
    use std::fs;
    use tempfile::tempdir;

    fn code_of(r: Result<WorkspaceMutationResult, WorkbenchError>) -> String {
        match r {
            Ok(_) => "OK".into(),
            Err(e) => e.code.clone(),
        }
    }

    #[test]
    fn create_file_and_dir_succeed() {
        let dir = tempdir().unwrap();
        let r = create_entry(dir.path(), "", "notes.md", false).unwrap();
        assert_eq!(r.operation, "create_file");
        assert_eq!(r.relative_path, "notes.md");
        assert_eq!(r.kind, "file");
        assert_eq!(fs::read(dir.path().join("notes.md")).unwrap(), b"");

        let sub = create_entry(dir.path(), "src", "lib", true);
        // Parent "src" does not exist yet -> not_found, no dir created.
        assert_eq!(code_of(sub), "WB_ERR_WORKSPACE_NOT_FOUND");
        assert!(!dir.path().join("src/lib").exists());

        fs::create_dir_all(dir.path().join("src")).unwrap();
        let r2 = create_entry(dir.path(), "src", "lib", true).unwrap();
        assert_eq!(r2.operation, "create_dir");
        assert_eq!(r2.relative_path, "src/lib");
        assert_eq!(r2.kind, "dir");
    }

    #[test]
    fn create_conflict_refuses_overwrite_and_keeps_original() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("a.md"), "original").unwrap();
        let err = create_entry(dir.path(), "", "a.md", false).unwrap_err();
        assert_eq!(err.code, "WB_ERR_WORKSPACE_CONFLICT");
        // The existing file is untouched.
        assert_eq!(fs::read(dir.path().join("a.md")).unwrap(), b"original");

        fs::create_dir(dir.path().join("d")).unwrap();
        let err2 = create_entry(dir.path(), "", "d", true).unwrap_err();
        assert_eq!(err2.code, "WB_ERR_WORKSPACE_CONFLICT");
        // Dir-over-file and file-over-dir also refuse.
        assert_eq!(
            code_of(create_entry(dir.path(), "", "d", false)),
            "WB_ERR_WORKSPACE_CONFLICT"
        );
        assert_eq!(
            code_of(create_entry(dir.path(), "", "a.md", true)),
            "WB_ERR_WORKSPACE_CONFLICT"
        );
    }

    #[test]
    fn invalid_basename_is_rejected() {
        let dir = tempdir().unwrap();
        for bad in [
            "", " ", ".", "..", "a/b", "a\\b", "a\u{0}b", "a\u{7}b", "CON", "con", "CON.txt",
            "NUL.bin", "com1", "LPT9.log", "name.", "name ",
        ] {
            let r = create_entry(dir.path(), "", bad, false);
            assert!(r.is_err(), "basename {bad:?} must be rejected");
            assert_eq!(code_of(r), "WB_ERR_WORKSPACE_INVALID", "basename {bad:?}");
        }
        // No file was created by any rejected attempt.
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 0);
    }

    #[test]
    fn unicode_and_special_basenames_round_trip() {
        let dir = tempdir().unwrap();
        for name in [
            "报告 (终稿).md",
            "文件 名 字.txt",
            "a(b)c.rs",
            "日本語メモ.md",
        ] {
            let r = create_entry(dir.path(), "", name, false)
                .unwrap_or_else(|e| panic!("{name} must be creatable: {}", e.code));
            assert_eq!(r.relative_path, name);
        }
        fs::create_dir(dir.path().join("archive")).unwrap();
        fs::write(dir.path().join("报告 (终稿).md"), "x").unwrap();
        let c = copy_entry(dir.path(), "报告 (终稿).md", "archive").unwrap();
        assert_eq!(c.operation, "copy");
        assert_eq!(c.relative_path, "archive/报告 (终稿).md");
        assert!(dir.path().join("archive/报告 (终稿).md").exists());
        let r = rename_entry(dir.path(), "报告 (终稿).md", "新名字 (v2).md").unwrap();
        assert_eq!(r.relative_path, "新名字 (v2).md");
    }

    #[test]
    fn move_preserves_existing_destination_and_directory_contents() {
        let tmp = tempfile::tempdir().unwrap();
        let src = tmp.path().join("src");
        let dest = tmp.path().join("dest");
        fs::create_dir(&src).unwrap();
        fs::write(src.join("note"), "contents").unwrap();
        fs::create_dir(&dest).unwrap();
        assert!(move_exclusive(&src, &dest).is_err());
        let final_dir = dest.join("src");
        move_exclusive(&src, &final_dir).unwrap();
        assert_eq!(fs::read_to_string(final_dir.join("note")).unwrap(), "contents");
    }

    #[test]
    fn rename_file_and_dir_succeed() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("old.md"), "content").unwrap();
        let r = rename_entry(dir.path(), "old.md", "new.md").unwrap();
        assert_eq!(r.operation, "rename");
        assert_eq!(r.kind, "file");
        assert!(!dir.path().join("old.md").exists());
        assert_eq!(fs::read(dir.path().join("new.md")).unwrap(), b"content");

        fs::create_dir_all(dir.path().join("d/inner")).unwrap();
        fs::write(dir.path().join("d/inner/f.txt"), "x").unwrap();
        let r2 = rename_entry(dir.path(), "d", "renamed").unwrap();
        assert_eq!(r2.kind, "dir");
        assert!(dir.path().join("renamed/inner/f.txt").exists());
        // Resulting relative path keeps the parent prefix.
        let r3 = rename_entry(dir.path(), "renamed/inner/f.txt", "g.txt").unwrap();
        assert_eq!(r3.relative_path, "renamed/inner/g.txt");
    }

    #[test]
    fn rename_conflicts_and_invalid_targets() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("a.md"), "a").unwrap();
        fs::write(dir.path().join("b.md"), "b").unwrap();
        // Occupied sibling destination: refuse, keep both.
        assert_eq!(
            code_of(rename_entry(dir.path(), "a.md", "b.md")),
            "WB_ERR_WORKSPACE_CONFLICT"
        );
        assert_eq!(fs::read(dir.path().join("b.md")).unwrap(), b"b");
        // Traversal / separator / reserved names in new_name.
        assert_eq!(
            code_of(rename_entry(dir.path(), "a.md", "../escape")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            code_of(rename_entry(dir.path(), "a.md", "x/y")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            code_of(rename_entry(dir.path(), "a.md", "CON")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        // Missing source.
        assert_eq!(
            code_of(rename_entry(dir.path(), "ghost.md", "n.md")),
            "WB_ERR_WORKSPACE_INVALID"
        );
    }

    #[cfg(windows)]
    #[test]
    fn rename_case_only_is_allowed() {
        let dir = tempdir().unwrap();
        fs::write(dir.path().join("readme.md"), "x").unwrap();
        let r = rename_entry(dir.path(), "readme.md", "README.md").unwrap();
        assert_eq!(r.relative_path, "README.md");
        assert!(dir.path().join("README.md").exists());
    }

    #[test]
    fn copy_file_and_dir_succeed() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("src/nested")).unwrap();
        fs::write(dir.path().join("src/a.txt"), "aaa").unwrap();
        fs::write(dir.path().join("src/nested/b.md"), "bbb").unwrap();
        fs::write(dir.path().join("src/报告 (1).md"), "ccc").unwrap();

        // File copy into a subdirectory.
        let r = copy_entry(dir.path(), "src/a.txt", "src/nested").unwrap();
        assert_eq!(r.operation, "copy");
        assert_eq!(r.relative_path, "src/nested/a.txt");
        assert_eq!(
            fs::read(dir.path().join("src/nested/a.txt")).unwrap(),
            b"aaa"
        );

        // Directory copy: recursive, contents preserved, name preserved.
        let r2 = copy_entry(dir.path(), "src/nested", "").unwrap();
        assert_eq!(r2.relative_path, "nested");
        assert_eq!(r2.kind, "dir");
        assert!(dir.path().join("nested/b.md").exists());
        assert!(dir.path().join("nested/a.txt").exists());
        // No staged temp entry survives a successful copy.
        for e in fs::read_dir(dir.path()).unwrap().flatten() {
            let n = e.file_name().to_string_lossy().into_owned();
            assert!(!n.contains("aisc-copy"), "temp leaked: {n}");
        }
    }

    #[test]
    fn copy_conflict_and_invalid_targets() {
        let dir = tempdir().unwrap();
        fs::create_dir_all(dir.path().join("d/sub")).unwrap();
        fs::write(dir.path().join("d/x.txt"), "x").unwrap();

        // Same-name destination refuses and keeps the original.
        assert_eq!(
            code_of(copy_entry(dir.path(), "d/x.txt", "d")),
            "WB_ERR_WORKSPACE_CONFLICT"
        );
        assert_eq!(fs::read(dir.path().join("d/x.txt")).unwrap(), b"x");

        // Copying a directory into itself / a descendant is refused.
        assert_eq!(
            code_of(copy_entry(dir.path(), "d", "d")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            code_of(copy_entry(dir.path(), "d", "d/sub")),
            "WB_ERR_WORKSPACE_INVALID"
        );

        // Missing source / missing destination parent.
        assert_eq!(
            code_of(copy_entry(dir.path(), "ghost.txt", "")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            code_of(copy_entry(dir.path(), "d/x.txt", "nope")),
            "WB_ERR_WORKSPACE_NOT_FOUND"
        );

        // Traversal in the relative forms is rejected by validate_relative.
        assert_eq!(
            code_of(copy_entry(dir.path(), "../outside.txt", "")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            code_of(copy_entry(dir.path(), "d/x.txt", "../other")),
            "WB_ERR_WORKSPACE_INVALID"
        );
    }

    #[test]
    fn copy_cannot_cross_workspaces() {
        // Two distinct temp workspaces: copying from A into B must fail
        // containment before any byte is written — a relative destination can
        // only address A (traversal rejected), so B is unreachable by design.
        let a = tempdir().unwrap();
        let b = tempdir().unwrap();
        fs::write(a.path().join("secret.txt"), "x").unwrap();
        assert_eq!(
            code_of(copy_entry(a.path(), "secret.txt", "../../")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            fs::read_dir(b.path()).unwrap().count(),
            0,
            "nothing may be written into another workspace"
        );
        assert!(a.path().join("secret.txt").exists());
    }

    #[test]
    fn copy_budget_exceeded_cleans_temp() {
        let dir = tempdir().unwrap();
        let big = dir.path().join("big");
        fs::create_dir_all(&big).unwrap();
        fs::create_dir_all(dir.path().join("dest")).unwrap();
        // COPY_ENTRY_LIMIT + 1 files guarantees the budget trips mid-copy.
        for i in 0..=(COPY_ENTRY_LIMIT as u64) {
            fs::write(big.join(format!("f{i:05}.txt")), "x").unwrap();
        }
        let err = copy_entry(dir.path(), "big", "dest").unwrap_err();
        assert_eq!(err.code, "WB_ERR_WORKSPACE_IO");
        // The staged temp entry is removed: the destination stays empty.
        let leftovers: Vec<String> = fs::read_dir(dir.path().join("dest"))
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert!(leftovers.is_empty(), "copy left artifacts: {leftovers:?}");
        // The source is untouched.
        assert!(big.join("f00000.txt").exists());
    }

    #[cfg(unix)]
    #[test]
    fn copy_skips_symlinks_escaping_workspace() {
        use std::os::unix::fs::symlink;
        let dir = tempdir().unwrap();
        let outside = tempdir().unwrap();
        // NOTE: the destination must be a SIBLING of the source, never a
        // descendant — copying a dir into its own subtree is (correctly)
        // refused by the into-itself guard. This test only runs on Unix
        // (symlink creation), i.e. on the Linux CI runners — it is invisible
        // to a local Windows `cargo test`.
        fs::create_dir_all(dir.path().join("dup")).unwrap();
        fs::create_dir_all(dir.path().join("proj")).unwrap();
        fs::write(dir.path().join("proj/inside.txt"), "x").unwrap();
        fs::write(outside.path().join("secret.txt"), "top secret").unwrap();
        symlink(
            outside.path().join("secret.txt"),
            dir.path().join("proj/escape.txt"),
        )
        .unwrap();
        symlink(
            dir.path().join("proj/inside.txt"),
            dir.path().join("proj/alias.txt"),
        )
        .unwrap();

        let r = copy_entry(dir.path(), "proj", "dup").unwrap();
        assert_eq!(r.relative_path, "dup/proj");
        // The outside link was skipped; the inside link copied its target.
        assert!(!dir.path().join("dup/proj/escape.txt").exists());
        assert!(dir.path().join("dup/proj/inside.txt").exists());
        assert_eq!(
            fs::read(dir.path().join("dup/proj/inside.txt")).unwrap(),
            b"x"
        );
        // The secret never landed inside the workspace.
        assert!(!dir.path().join("dup/proj/secret.txt").exists());
        // Copying the escaping symlink itself resolves outside -> invalid.
        assert_eq!(
            code_of(copy_entry(dir.path(), "proj/escape.txt", "dup")),
            "WB_ERR_WORKSPACE_INVALID"
        );
    }

    #[cfg(unix)]
    #[test]
    fn create_and_rename_through_escaping_dir_symlink_fail() {
        use std::os::unix::fs::symlink;
        let dir = tempdir().unwrap();
        let outside = tempdir().unwrap();
        fs::create_dir_all(outside.path().join("victim")).unwrap();
        symlink(outside.path().join("victim"), dir.path().join("linked")).unwrap();
        // A dir symlink resolving outside the workspace is rejected by
        // resolve_contained, so create/rename/copy cannot write through it.
        assert_eq!(
            code_of(create_entry(dir.path(), "linked", "x.txt", false)),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert_eq!(
            code_of(copy_entry(dir.path(), "linked", "")),
            "WB_ERR_WORKSPACE_INVALID"
        );
        assert!(!outside.path().join("victim/x.txt").exists());
    }
}

#[cfg(test)]
mod s2_forget_tests {
    use super::*;
    use std::time::{Duration, SystemTime};

    fn setup(root: &Path, ws_path: &str) -> (PathBuf, PathBuf) {
        let key = crate::data_root::workspace_hash_v1(Path::new(ws_path));
        let dir_name = crate::data_root::workspace_dir_name(&key);
        let ws_dir = root.join("workspaces").join(&dir_name);
        fs::create_dir_all(ws_dir.join("claude")).unwrap();
        fs::write(ws_dir.join("runtime-lease.json"), "{}").unwrap();
        let history_dir = root.join("state");
        fs::create_dir_all(&history_dir).unwrap();
        let history_json = serde_json::json!({
            "schema_version": 2,
            "revision": 0,
            "workspaces": [{ "path": ws_path, "last_used_at": "t", "last_agent": "claude" }]
        });
        fs::write(
            history_dir.join("history.json"),
            serde_json::to_vec_pretty(&history_json).unwrap(),
        )
        .unwrap();
        (ws_dir, history_dir)
    }

    fn quarantine_is_empty(root: &Path) -> bool {
        root.join(".quarantine")
            .read_dir()
            .map(|mut d| d.next().is_none())
            .unwrap_or(true)
    }

    #[test]
    fn forget_removes_state_and_history() {
        let tmp = tempfile::tempdir().unwrap();
        let (ws_dir, history_dir) = setup(tmp.path(), "/ws/a");
        let (result, _) =
            forget_execute(&ws_dir, tmp.path(), &history_dir, "/ws/a", None, 0).unwrap();
        assert!(result.history_removed);
        assert!(result.data_removed);
        assert!(!ws_dir.exists(), "the AISC state subtree must be gone");
        let h = crate::history::load(&history_dir).unwrap().0;
        assert!(h.workspaces.iter().all(|w| w.path != "/ws/a"));
        assert_eq!(h.revision, 1);
        assert!(quarantine_is_empty(tmp.path()));
    }

    #[test]
    fn forget_is_idempotent_when_nothing_remains() {
        let tmp = tempfile::tempdir().unwrap();
        let (ws_dir, history_dir) = setup(tmp.path(), "/ws/b");
        forget_execute(&ws_dir, tmp.path(), &history_dir, "/ws/b", None, 0).unwrap();
        let (result, _) =
            forget_execute(&ws_dir, tmp.path(), &history_dir, "/ws/b", None, 1).unwrap();
        assert!(!result.history_removed);
        assert!(!result.data_removed);
    }

    #[test]
    fn forget_history_conflict_rolls_back_the_rename() {
        let tmp = tempfile::tempdir().unwrap();
        let (ws_dir, history_dir) = setup(tmp.path(), "/ws/c");
        // Wrong expected revision -> Conflict, and the quarantine rename must
        // roll back so the disk returns to the pre-transaction state (§A.4).
        let err = forget_execute(&ws_dir, tmp.path(), &history_dir, "/ws/c", None, 7).unwrap_err();
        assert_eq!(err.code, "WB_ERR_WORKSPACE_CONFLICT");
        assert!(ws_dir.join("claude").exists(), "state subtree must be back");
        assert!(quarantine_is_empty(tmp.path()));
        // The history entry survived untouched.
        let h = crate::history::load(&history_dir).unwrap().0;
        assert!(h.workspaces.iter().any(|w| w.path == "/ws/c"));
        assert_eq!(h.revision, 0);
    }

    #[test]
    fn forget_rename_blocked_only_transient_handle_errors() {
        // Container bind mounts/watchers surface as ACCESS_DENIED (5) or a
        // sharing violation (32); anything else is not transient.
        assert!(forget_rename_blocked(&std::io::Error::from_raw_os_error(5)));
        assert!(forget_rename_blocked(&std::io::Error::from_raw_os_error(32)));
        assert!(forget_rename_blocked(&std::io::Error::from(
            std::io::ErrorKind::PermissionDenied
        )));
        assert!(!forget_rename_blocked(&std::io::Error::from_raw_os_error(2)));
        assert!(!forget_rename_blocked(&std::io::Error::from(
            std::io::ErrorKind::NotFound
        )));
    }

    #[test]
    fn forget_container_keys_cover_the_machine_dimension() {
        let path_only = crate::data_root::workspace_hash_v1(Path::new("/ws/remote"));
        assert_eq!(
            forget_container_keys(&path_only, None, "/ws/remote"),
            vec![path_only.clone()]
        );
        let keys = forget_container_keys(&path_only, Some("工位电脑"), "/ws/remote");
        assert_eq!(keys.len(), 2);
        assert_eq!(keys[0], path_only);
        assert_eq!(
            keys[1],
            crate::data_root::workspace_key_for(Path::new("/ws/remote"), Some("工位电脑"))
        );
    }

    #[test]
    fn gather_blocks_on_fresh_lease_and_passes_when_stale() {
        let tmp = tempfile::tempdir().unwrap();
        let (ws_dir, _hist) = setup(tmp.path(), "/ws/d");
        let root = tmp.path().to_path_buf();
        let fresh = forget_gather(&[], "/ws/d", Some((root.clone(), ws_dir.clone()))).unwrap();
        assert_eq!(fresh.blocked_reason.as_deref(), Some("lease-active"));

        // Age the lease file past the freshness bound (FileTimes; when the
        // platform refuses, the stale half of the test degrades to a skip).
        let lease = ws_dir.join("runtime-lease.json");
        if let Ok(f) = fs::File::options().write(true).open(&lease) {
            let old = SystemTime::now()
                .checked_sub(Duration::from_secs(FORGET_LEASE_FRESH_MS + 60))
                .unwrap_or(SystemTime::UNIX_EPOCH);
            if f.set_modified(old).is_ok() {
                let stale = forget_gather(&[], "/ws/d", Some((root, ws_dir))).unwrap();
                assert!(stale.blocked_reason.is_none());
                assert!(stale.warnings.iter().any(|w| w.contains("stale-lease")));
                return;
            }
        }
        eprintln!("skipped stale-lease half: set_modified unavailable");
    }

    #[test]
    fn gather_blocks_when_open_in_this_instance() {
        let tmp = tempfile::tempdir().unwrap();
        let (ws_dir, _hist) = setup(tmp.path(), "/ws/e");
        let g = forget_gather(
            &["/ws/e".to_string()],
            "/ws/e",
            Some((tmp.path().to_path_buf(), ws_dir)),
        )
        .unwrap();
        assert_eq!(g.blocked_reason.as_deref(), Some("open-here"));
    }

    // --- v2.1.13 zip-restore (workspace_import_lifecycle / export manifest) ---

    /// Build a lifecycle zip in `dir` from flat (name, bytes) entries;
    /// names ending in `/` become directory entries.
    fn write_test_zip(dir: &Path, entries: &[(&str, &str)]) -> PathBuf {
        let path = dir.join("lifecycle.zip");
        let file = fs::File::create(&path).unwrap();
        let mut zip = zip::ZipWriter::new(file);
        let options = zip::write::SimpleFileOptions::default();
        for (name, body) in entries {
            if name.ends_with('/') {
                zip.add_directory(*name, options).unwrap();
            } else {
                zip.start_file(*name, options).unwrap();
                std::io::Write::write_all(&mut zip, body.as_bytes()).unwrap();
            }
        }
        zip.finish().unwrap();
        path
    }

    #[test]
    fn import_happy_path_strips_root_and_drops_machine_local() {
        let tmp = tempfile::tempdir().unwrap();
        let zip = write_test_zip(
            tmp.path(),
            &[
                ("sha256-v1-old/claude/projects/", ""),
                ("sha256-v1-old/claude/projects/s1.jsonl", "{\"m\":1}"),
                ("sha256-v1-old/codex/sessions/", ""),
                ("sha256-v1-old/codex/sessions/rollout-x.jsonl", "{}"),
                ("sha256-v1-old/runtime/containers.json", "{\"stale\":true}"),
                ("sha256-v1-old/runtime-lease.json", "{}"),
                ("sha256-v1-old/runtime/workspace-locks/ab.lock", "x"),
                (
                    "sha256-v1-old/manifest.json",
                    "{\"schema\":\"aisc.lifecycle-export/v1\",\"source_path\":\"C:\\\\old\\\\ws\",\"workspace_key\":\"sha256-v1-old\",\"exported_at\":1700000000,\"file_count\":2}",
                ),
            ],
        );
        let target = tmp.path().join("new-ws");
        let ws_dir = tmp.path().join("state");
        let out = import_lifecycle_core(&zip, &target, Some(ws_dir.clone())).unwrap();
        assert_eq!(out.files, 3); // two session files + the manifest
        assert_eq!(out.skipped, 3); // containers.json + lease + lock
        assert_eq!(out.source_path.as_deref(), Some("C:\\old\\ws"));
        assert_eq!(out.exported_at, Some(1700000000));
        assert!(ws_dir.join("claude/projects/s1.jsonl").is_file());
        assert!(ws_dir.join("codex/sessions/rollout-x.jsonl").is_file());
        assert!(ws_dir.join("manifest.json").is_file());
        assert!(!ws_dir.join("runtime/containers.json").exists());
        assert!(!ws_dir.join("runtime-lease.json").exists());
        // hash contract: the key names the TARGET path, not the zip root
        assert_eq!(
            out.workspace_key,
            crate::data_root::workspace_dir_name(&crate::data_root::workspace_hash_v1(&target))
        );
        // the user-visible workspace dir was created (runtime start needs it)
        assert!(target.is_dir());
    }

    #[test]
    fn import_rejects_multi_root() {
        let tmp = tempfile::tempdir().unwrap();
        let zip = write_test_zip(tmp.path(), &[("root-a/x.txt", "a"), ("root-b/y.txt", "b")]);
        let err = import_lifecycle_core(&zip, &tmp.path().join("t"), Some(tmp.path().join("s")))
            .unwrap_err();
        assert_eq!(err.code, "WB_ERR_USAGE");
    }

    #[test]
    fn import_rejects_zip_slip() {
        let tmp = tempfile::tempdir().unwrap();
        let path = tmp.path().join("slip.zip");
        let file = fs::File::create(&path).unwrap();
        let mut zip = zip::ZipWriter::new(file);
        let options = zip::write::SimpleFileOptions::default();
        if zip
            .start_file("sha256-v1-old/../../evil.txt", options)
            .is_err()
        {
            // this writer version refuses traversal names — the read-side
            // gate can't be exercised from here (mirrors stale-lease skip)
            return;
        }
        std::io::Write::write_all(&mut zip, b"nope").unwrap();
        zip.finish().unwrap();
        let err = import_lifecycle_core(&path, &tmp.path().join("t"), Some(tmp.path().join("s")))
            .unwrap_err();
        assert_eq!(err.code, "WB_ERR_USAGE");
        assert!(err
            .technical_detail
            .unwrap_or_default()
            .contains("unsafe path"));
    }

    #[test]
    fn import_rejects_when_state_dir_exists() {
        let tmp = tempfile::tempdir().unwrap();
        let zip = write_test_zip(tmp.path(), &[("sha256-v1-old/x.txt", "x")]);
        let ws_dir = tmp.path().join("s");
        fs::create_dir_all(&ws_dir).unwrap();
        let err = import_lifecycle_core(&zip, &tmp.path().join("t"), Some(ws_dir)).unwrap_err();
        assert_eq!(err.code, "WB_ERR_WORKSPACE_CONFLICT");
    }

    #[test]
    fn import_rejects_file_target() {
        let tmp = tempfile::tempdir().unwrap();
        let zip = write_test_zip(tmp.path(), &[("sha256-v1-old/x.txt", "x")]);
        let file_target = tmp.path().join("a-file");
        fs::write(&file_target, "x").unwrap();
        let err =
            import_lifecycle_core(&zip, &file_target, Some(tmp.path().join("s"))).unwrap_err();
        assert_eq!(err.code, "WB_ERR_USAGE");
    }

    #[test]
    fn import_accepts_v0_zip_without_manifest() {
        let tmp = tempfile::tempdir().unwrap();
        let zip = write_test_zip(
            tmp.path(),
            &[
                ("sha256-v1-old/claude/", ""),
                ("sha256-v1-old/claude/a.jsonl", "x"),
            ],
        );
        let out =
            import_lifecycle_core(&zip, &tmp.path().join("t"), Some(tmp.path().join("s"))).unwrap();
        assert_eq!(out.files, 1);
        assert!(out.source_path.is_none());
        assert!(out.exported_at.is_none());
    }

    #[test]
    fn export_import_roundtrip_restores_lifecycle_and_provenance() {
        let tmp = tempfile::tempdir().unwrap();
        // fake OLD workspace lifecycle dir
        let old_ws = tmp.path().join("old-ws-src");
        fs::create_dir_all(old_ws.join("claude/projects")).unwrap();
        fs::create_dir_all(old_ws.join("runtime/workspace-locks")).unwrap();
        fs::write(old_ws.join("claude/projects/s1.jsonl"), "{\"m\":1}").unwrap();
        fs::write(old_ws.join("runtime/containers.json"), "{}").unwrap();
        fs::write(old_ws.join("runtime/workspace-locks/k.lock"), "l").unwrap();
        let zip_path = tmp.path().join("export.zip");
        let count = export_lifecycle_core(&old_ws, &old_ws, &zip_path).unwrap();
        assert_eq!(count, 3); // session + containers.json + lock

        let new_target = tmp.path().join("restored");
        let new_state = tmp.path().join("restored-state");
        let out = import_lifecycle_core(&zip_path, &new_target, Some(new_state.clone())).unwrap();
        assert!(new_state.join("claude/projects/s1.jsonl").is_file());
        assert!(!new_state.join("runtime/containers.json").exists());
        assert!(!new_state.join("runtime/workspace-locks/k.lock").exists());
        assert_eq!(
            out.source_path.as_deref(),
            Some(crate::data_root::canonical_workspace_path(&old_ws).as_str())
        );
        // export: 3 lifecycle files; import: those minus 2 skipped, plus manifest
        assert_eq!(out.files, 2);
        assert_eq!(out.skipped, 2);
    }

    #[test]
    fn gather_lists_state_categories_without_contents() {
        let tmp = tempfile::tempdir().unwrap();
        let (ws_dir, _hist) = setup(tmp.path(), "/ws/f");
        fs::create_dir_all(ws_dir.join("toolchain")).unwrap();
        fs::write(ws_dir.join("notes.txt"), "x").unwrap();
        let g = forget_gather(&[], "/ws/f", Some((tmp.path().to_path_buf(), ws_dir))).unwrap();
        // Lease file freshly written -> blocked, but categories still gathered.
        assert!(g.categories.contains(&"claude".to_string()));
        assert!(g.categories.contains(&"toolchain".to_string()));
        assert!(g.categories.iter().any(|c| c.starts_with("other:")));
    }
}

#[cfg(test)]
mod file_management_tests {
    use super::*;
    use std::fs;

    #[test]
    fn delete_removes_files_and_nested_dirs_inside_workspace() {
        let tmp = tempfile::tempdir().unwrap();
        let ws = tmp.path().join("ws");
        fs::create_dir_all(ws.join("nested/deeper")).unwrap();
        fs::write(ws.join("nested/deeper/file.txt"), "x").unwrap();
        assert!(delete_entry(&ws, "nested/deeper/file.txt").is_ok());
        assert!(!ws.join("nested/deeper/file.txt").exists());
        assert!(delete_entry(&ws, "nested").is_ok());
        assert!(!ws.join("nested").exists());
    }

    #[test]
    fn delete_rejects_root_and_escape_paths() {
        let tmp = tempfile::tempdir().unwrap();
        let ws = tmp.path().join("ws");
        fs::create_dir_all(&ws).unwrap();
        assert!(delete_entry(&ws, "").is_err());
        assert!(delete_entry(&ws, "../outside.txt").is_err());
        assert!(tmp.path().join("outside.txt").exists() == false);
    }

    #[test]
    fn external_clipboard_paste_is_staged_and_does_not_clobber() {
        let tmp = tempfile::tempdir().unwrap();
        let ws = tmp.path().join("workspace");
        let outside = tmp.path().join("outside");
        fs::create_dir_all(&ws).unwrap();
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("report.txt"), "new").unwrap();
        fs::write(ws.join("report.txt"), "old").unwrap();
        let first = copy_external_entry(&ws, &outside.join("report.txt"), "").unwrap();
        let second = copy_external_entry(&ws, &outside.join("report.txt"), "").unwrap();
        assert_eq!(first.relative_path, "report.txt (2)");
        assert_eq!(second.relative_path, "report.txt (3)");
        assert_eq!(fs::read_to_string(ws.join("report.txt")).unwrap(), "old");
        assert_eq!(fs::read_to_string(ws.join("report.txt (2)")).unwrap(), "new");
    }

    #[test]
    fn external_directory_paste_rejects_copying_into_descendant() {
        let tmp = tempfile::tempdir().unwrap();
        let ws = tmp.path().join("workspace");
        fs::create_dir_all(ws.join("inside")).unwrap();
        let source = tmp.path().join("workspace");
        let e = copy_external_entry(&ws, &source, "inside").unwrap_err();
        assert_eq!(e.code, "WB_ERR_WORKSPACE_INVALID");
    }
}
