//! Agent conversation discovery IPC (v2.1.8 T4, design §1f).
//!
//! Two captured commands over the T3 CLI surface — no PTY, no Channel:
//!   conversation_list      → `aisc conversation list --format json`
//!   conversation_preflight → `aisc conversation preflight --format json`
//!
//! Envelope errors flow through `WorkbenchError::map_aisc`; the three
//! `AISC_ERR_CONVERSATION_*` codes carry their Chinese mappings in
//! error.rs. Per design §1c the RESUME action itself is NOT an IPC — the
//! frontend orchestrates preflight → createTab → open_session with
//! `resume_conversation_id`.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::HashMap;
use std::sync::{LazyLock, Mutex};
use std::time::Duration;
use tauri::AppHandle;
use tokio_util::sync::CancellationToken;

use crate::cli::{run_control_input_target, run_control_target, Envelope};
use crate::error::WorkbenchError;
use crate::runtime::envelope_error;

/// Captured discovery commands are file scans — fast, but a cold first
/// call may also pin/locate the sidecar; a bounded 30s keeps the UI
/// responsive while tolerating cold paths.
const CONVERSATION_TIMEOUT: Duration = Duration::from_secs(30);

/// D-5 (decisions.md): conversation ids are provider-native — Codex ships
/// time-ordered UUIDv7, so any RFC-4122 version is accepted. Non-UUID
/// garbage is still rejected.
pub(crate) fn is_conversation_uuid(id: &str) -> bool {
    let b = id.as_bytes();
    if b.len() != 36 {
        return false;
    }
    for (i, ch) in b.iter().enumerate() {
        match i {
            8 | 13 | 18 | 23 => {
                if *ch != b'-' {
                    return false;
                }
            }
            _ => {
                if !ch.is_ascii_hexdigit() {
                    return false;
                }
            }
        }
    }
    true
}

// -- argv builders (pure, unit-testable; cf. session.rs / runtime.rs) --

fn conversation_list_argv(workspace: &str) -> Vec<String> {
    vec![
        "conversation".into(),
        "list".into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

fn conversation_preflight_argv(
    workspace: &str,
    conversation_id: &str,
    agent: &str,
) -> Vec<String> {
    vec![
        "conversation".into(),
        "preflight".into(),
        "--workspace".into(),
        workspace.into(),
        "--conversation-id".into(),
        conversation_id.into(),
        "--agent".into(),
        agent.into(),
        "--format".into(),
        "json".into(),
    ]
}

fn conversation_delete_argv(
    workspace: &str,
    conversation_id: &str,
    agent: &str,
) -> Vec<String> {
    vec![
        "conversation".into(),
        "delete".into(),
        "--workspace".into(),
        workspace.into(),
        "--conversation-id".into(),
        conversation_id.into(),
        "--agent".into(),
        agent.into(),
        "--format".into(),
        "json".into(),
    ]
}

fn conversation_rename_argv(
    workspace: &str,
    conversation_id: &str,
    agent: &str,
    title: &str,
) -> Vec<String> {
    vec![
        "conversation".into(),
        "rename".into(),
        "--workspace".into(),
        workspace.into(),
        "--conversation-id".into(),
        conversation_id.into(),
        "--agent".into(),
        agent.into(),
        "--title".into(),
        title.into(),
        "--format".into(),
        "json".into(),
    ]
}

/// 批 2 聊天式 UI: normalized read-only message stream with backwards tail
/// paging. `tail`/`before` are optional — None skips the CLI flag entirely.
fn conversation_import_argv(workspace: &str, agent: &str, title: &str) -> Vec<String> {
    let mut argv = vec![
        "conversation".into(),
        "import".into(),
        "--workspace".into(),
        workspace.into(),
        "--agent".into(),
        agent.into(),
        "--format".into(),
        "json".into(),
    ];
    if !title.is_empty() {
        argv.push("--title".into());
        argv.push(title.into());
    }
    argv
}

fn conversation_read_argv(
    workspace: &str,
    conversation_id: &str,
    agent: &str,
    tail: Option<u64>,
    before: Option<u64>,
) -> Vec<String> {
    let mut argv = vec![
        "conversation".into(),
        "read".into(),
        "--workspace".into(),
        workspace.into(),
        "--conversation-id".into(),
        conversation_id.into(),
        "--agent".into(),
        agent.into(),
    ];
    if let Some(n) = tail {
        argv.push("--tail".into());
        argv.push(n.to_string());
    }
    if let Some(n) = before {
        argv.push("--before".into());
        argv.push(n.to_string());
    }
    argv.push("--format".into());
    argv.push("json".into());
    argv
}

// -- wire types (TS mirrors in workbench/src/types/index.ts) --

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationSummary {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub revision: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub title_cursor: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub title_key: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub scan_cursor: Option<String>,
    pub conversation_id: String,
    pub agent: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub started_at: Option<String>,
    #[serde(default)]
    pub last_at: Option<String>,
    #[serde(default)]
    pub message_count: Option<u64>,
    #[serde(default)]
    pub file_size: u64,
    #[serde(default)]
    pub resumable: bool,
    /// b8 R3: preserve the parent link through IPC; serde otherwise drops
    /// unknown fields and the frontend tree would promote children to roots.
    #[serde(default)]
    pub parent_thread_id: Option<String>,
    #[serde(default)]
    pub unavailable_reason: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationListResult {
    #[serde(default)]
    pub paging_degraded: bool,
    #[serde(default)]
    pub input_degraded: bool,
    #[serde(default)]
    pub conversations: Vec<ConversationSummary>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationPreflightResult {
    pub conversation_id: String,
    pub agent: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationDeleteResult {
    pub deleted: bool,
    pub conversation_id: String,
    pub agent: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationRenameResult {
    pub renamed: bool,
    pub conversation_id: String,
    pub agent: String,
    pub title: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationImportResult {
    pub conversation_id: String,
    pub agent: String,
    pub title: String,
}

/// 批 2 聊天式 UI wire types (mirror of `aisc.conversation-read/v1`).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationReadMessage {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub next_segment: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub input: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub phase: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub attachments: Vec<Value>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub result_attachments: Vec<Value>,
    #[serde(default)]
    pub ordinal: u64,
    #[serde(default)]
    pub role: String,
    #[serde(default)]
    pub kind: String,
    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub call_id: Option<String>,
    #[serde(default)]
    pub result: Option<String>,
    #[serde(default)]
    pub ts: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ConversationReadResult {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub earlier: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub revision: Option<String>,
    #[serde(default)]
    pub stale: bool,
    #[serde(default)]
    pub summary: Option<ConversationSummary>,
    #[serde(default)]
    pub paging_degraded: bool,
    #[serde(default)]
    pub input_degraded: bool,
    #[serde(default)]
    pub omitted_entries: u64,
    #[serde(default)]
    pub schema: String,
    #[serde(default)]
    pub conversation_id: String,
    #[serde(default)]
    pub agent: String,
    #[serde(default)]
    pub file_size: u64,
    #[serde(default)]
    pub total: u64,
    #[serde(default)]
    pub start: u64,
    #[serde(default)]
    pub messages: Vec<ConversationReadMessage>,
    #[serde(default)]
    pub malformed_lines: u64,
    #[serde(default)]
    pub degraded_reason: Option<String>,
}

fn supports_paging(peer: &crate::serve::ReadyBanner) -> bool {
    peer.capabilities["conversationPaging"] == "aisc.conversation-paging/v1"
}

/// Re-negotiate on the exact transport used, including a reconnect.
pub(crate) fn conversation_request<'a>(
    peer: &crate::serve::ReadyBanner, op: &str, args: &'a Value,
) -> std::borrow::Cow<'a, Value> {
    let mut wire = std::borrow::Cow::Borrowed(args);
    if op == "cli" && args["argv"][0] == "conversation" && args["argv"][1] == "read"
        && !supports_paging(peer)
    {
        if let Some(argv) = args["argv"].as_array() {
            if argv.len() >= 2 && argv[argv.len() - 2] == "--cursor" {
                wire.to_mut()["argv"] = Value::Array(argv[..argv.len() - 2].to_vec());
            }
        }
    }
    wire
}

/// Read-only protocol-4 fallback. Use the banner of the session that
/// returned this response, including after a transport retry.
pub(crate) fn adapt_conversation_result(
    banner: &crate::serve::ReadyBanner, op: &str, args: &Value, data: &mut Value,
) {
    if op != "cli" || args["argv"][0] != "conversation"
        || !matches!(args["argv"][1].as_str(), Some("list" | "read"))
    {
        return;
    }
    if let Some(map) = data.as_object_mut() {
        if !supports_paging(banner) {
            map.insert("paging_degraded".into(), Value::Bool(true));
            for key in ["revision", "earlier", "summary", "stale"] {
                map.remove(key);
            }
            for key in ["conversations", "messages"] {
                if let Some(rows) = map.get_mut(key).and_then(Value::as_array_mut) {
                    for row in rows.iter_mut().filter_map(Value::as_object_mut) {
                        for field in ["revision", "title_cursor", "title_key", "scan_cursor", "next_segment"] {
                            row.remove(field);
                        }
                    }
                }
            }
        }
        if banner.capabilities["conversationInput"] == "aisc.conversation-input/v1" {
            return;
        }
        map.insert("input_degraded".into(), Value::Bool(true));
        if let Some(rows) = map.get_mut("messages").and_then(Value::as_array_mut) {
            for row in rows.iter_mut().filter_map(Value::as_object_mut) {
                row.remove("input");
            }
        }
    }
}

// -- commands --

#[tauri::command]
pub async fn conversation_list(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
) -> Result<ConversationListResult, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = conversation_list_argv(&workspace);
    let env: Envelope = run_control_target(&target, argv, CONVERSATION_TIMEOUT, CancellationToken::new())
        .await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ConversationListResult>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("conversation list parse: {e}")))
}

#[tauri::command]
pub async fn conversation_preflight(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    conversation_id: String,
    agent: String,
) -> Result<ConversationPreflightResult, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = conversation_preflight_argv(&workspace, &conversation_id, &agent);
    let env: Envelope = run_control_target(&target, argv, CONVERSATION_TIMEOUT, CancellationToken::new())
        .await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ConversationPreflightResult>(data)
        .map_err(|e| {
            WorkbenchError::cli_protocol()
                .with_detail(format!("conversation preflight parse: {e}"))
        })
}

/// v2.1.8 T4 手测反馈 #4: delete a conversation's session file. The confirm
/// dialog lives in the frontend; this is a captured CLI pass-through.
#[tauri::command]
pub async fn conversation_delete(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    conversation_id: String,
    agent: String,
) -> Result<ConversationDeleteResult, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = conversation_delete_argv(&workspace, &conversation_id, &agent);
    let env: Envelope = run_control_target(&target, argv, CONVERSATION_TIMEOUT, CancellationToken::new())
        .await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ConversationDeleteResult>(data)
        .map_err(|e| {
            WorkbenchError::cli_protocol()
                .with_detail(format!("conversation delete parse: {e}"))
        })
}

/// v2.1.8 T4 手测反馈 #2: set a conversation's Workbench display title
/// (override map under the workspace runtime dir; provider titles untouched).
#[tauri::command]
pub async fn conversation_rename(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    conversation_id: String,
    agent: String,
    title: String,
) -> Result<ConversationRenameResult, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = conversation_rename_argv(&workspace, &conversation_id, &agent, &title);
    let env: Envelope = run_control_target(&target, argv, CONVERSATION_TIMEOUT, CancellationToken::new())
        .await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ConversationRenameResult>(data)
        .map_err(|e| {
            WorkbenchError::cli_protocol()
                .with_detail(format!("conversation rename parse: {e}"))
        })
}

type ReadKey = (String, String);
static READS: LazyLock<Mutex<HashMap<ReadKey, CancellationToken>>> =
    LazyLock::new(Default::default);

struct PendingRead(Option<ReadKey>);

impl Drop for PendingRead {
    fn drop(&mut self) {
        if let Some(key) = &self.0 {
            READS.lock().unwrap().remove(key);
        }
    }
}

#[tauri::command]
pub fn conversation_cancel(window: tauri::WebviewWindow, request_id: String) {
    let key = (window.label().to_owned(), request_id);
    if let Some(token) = READS.lock().unwrap().get(&key) {
        token.cancel();
    }
}

/// 批 2 聊天式 UI: read a conversation as a normalized read-only message
/// stream (captured CLI pass-through, strictly read-only on the provider
/// transcript). The file scan is bounded like the other discovery commands.
#[tauri::command]
pub async fn conversation_read(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    conversation_id: String,
    agent: String,
    tail: Option<u64>,
    before: Option<u64>,
    cursor: Option<String>,
    request_id: Option<String>,
) -> Result<ConversationReadResult, WorkbenchError> {
    if !is_conversation_uuid(&conversation_id) {
        return Err(WorkbenchError::map_aisc("AISC_ERR_CONVERSATION_INVALID_ID"));
    }
    let cancel = CancellationToken::new();
    let _pending = PendingRead(request_id.map(|id| {
        let key = (window.label().to_owned(), id);
        READS.lock().unwrap().insert(key.clone(), cancel.clone());
        key
    }));
    let target = tokio::select! {
        target = crate::target::resolve_target_for_workspace(&app, &window, &workspace) => target?,
        _ = cancel.cancelled() => return Err(WorkbenchError::cli_cancelled()),
    };
    let mut argv = conversation_read_argv(&workspace, &conversation_id, &agent, tail, before);
    if let Some(value) = cursor {
        argv.extend(["--cursor".to_owned(), value]);
    }
    let env = run_control_target(&target, argv, CONVERSATION_TIMEOUT, cancel).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ConversationReadResult>(data)
        .map_err(|e| {
            WorkbenchError::cli_protocol()
                .with_detail(format!("conversation read parse: {e}"))
        })
}

/// b17 (T5): import a local Markdown work record as a new unfiled
/// conversation. The file is chosen in the native dialog; its content rides
/// the CLI's stdin. The CLI stores a read-only copy outside native history.
#[tauri::command]
pub async fn conversation_import(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    agent: String,
    title: String,
) -> Result<Option<ConversationImportResult>, WorkbenchError> {
    use tauri_plugin_dialog::DialogExt;
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let (send, receive) = tokio::sync::oneshot::channel();
    let mut dialog = app
        .dialog()
        .file()
        .set_parent(&window)
        .add_filter("Markdown", &["md"]);
    if std::path::Path::new(&workspace).is_dir() {
        dialog = dialog.set_directory(&workspace);
    }
    dialog.pick_file(move |file| {
        let _ = send.send(file);
    });
    let Some(file) = receive.await.map_err(|_| WorkbenchError::workspace_io())? else {
        return Ok(None);
    };
    let path = file
        .into_path()
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    let markdown = std::fs::read_to_string(&path)
        .map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    let argv = conversation_import_argv(&workspace, &agent, &title);
    let env: Envelope = run_control_input_target(&target, argv, markdown, CONVERSATION_TIMEOUT, CancellationToken::new())
        .await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ConversationImportResult>(data)
        .map(Some)
        .map_err(|e| {
            WorkbenchError::cli_protocol().with_detail(format!("conversation import parse: {e}"))
        })
}

/// Save only to the local file chosen in the native dialog. The transcript
/// itself is read on the workspace target, including remote workspaces.
#[tauri::command]
pub async fn conversation_export_markdown(
    app: AppHandle, window: tauri::WebviewWindow, workspace: String,
    conversation_id: String, agent: String, title: String,
) -> Result<Option<String>, WorkbenchError> {
    use std::io::Write;
    use tauri_plugin_dialog::DialogExt;
    if !is_conversation_uuid(&conversation_id) {
        return Err(WorkbenchError::map_aisc("AISC_ERR_CONVERSATION_INVALID_ID"));
    }
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let safe_title: String = title.chars().filter(|c| c.is_alphanumeric() || " -_".contains(*c)).take(64).collect();
    let filename = format!("{}-{}.md", safe_title.trim(), &conversation_id[..8]);
    let (send, receive) = tokio::sync::oneshot::channel();
    let mut dialog = app.dialog().file().set_parent(&window).add_filter("Markdown", &["md"]).set_file_name(filename);
    if std::path::Path::new(&workspace).is_dir() {
        dialog = dialog.set_directory(&workspace);
    }
    dialog.save_file(move |file| { let _ = send.send(file); });
    let Some(file) = receive.await.map_err(|_| WorkbenchError::workspace_io())? else { return Ok(None); };
    let path = file.into_path().map_err(|e| WorkbenchError::workspace_io().with_detail(e.to_string()))?;
    if !path.extension().and_then(|ext| ext.to_str()).is_some_and(|ext| ext.eq_ignore_ascii_case("md")) {
        return Err(WorkbenchError::workspace_io().with_detail("Choose a Markdown (.md) file"));
    }
    let parent = path.parent().ok_or_else(WorkbenchError::workspace_io)?;
    let io_error = |e: std::io::Error| WorkbenchError::workspace_io().with_detail(e.to_string());
    let mut temporary = tempfile::NamedTempFile::new_in(parent).map_err(io_error)?;
    let mut cursor = String::from("start");
    loop {
        let mut argv = conversation_read_argv(&workspace, &conversation_id, &agent, None, None);
        argv.extend(["--markdown-cursor".into(), cursor.clone()]);
        let envelope = run_control_target(&target, argv, CONVERSATION_TIMEOUT, CancellationToken::new()).await?;
        if let Some(error) = envelope_error(&envelope) { return Err(error); }
        let data = envelope.data.unwrap_or(Value::Null);
        let markdown = data["markdown"].as_str().ok_or_else(WorkbenchError::cli_protocol)?;
        temporary.write_all(markdown.as_bytes()).map_err(io_error)?;
        match data.get("next") {
            Some(Value::Null) => break,
            Some(Value::String(next)) if next != &cursor => cursor.clone_from(next),
            _ => return Err(WorkbenchError::cli_protocol()),
        }
    }
    temporary.persist(&path).map_err(|e| io_error(e.error))?;
    Ok(Some(path.to_string_lossy().into_owned()))
}

// -- tests --

#[cfg(test)]
mod tests {
    #[test]
    fn history_writes_require_the_actual_peers_input_and_paging_contracts() {
        use serde_json::json;
        let mut read = conversation_read_argv("/ws", "id", "codex", None, None);
        read.extend(["--markdown-cursor".into(), "start".into()]);
        for argv in [
            conversation_import_argv("/ws", "claude", ""), read,
            conversation_delete_argv("/ws", "id", "codex"),
            vec!["work-record".into(), "delete".into()],
            conversation_rename_argv("/ws", "id", "codex", "new title"),
        ] {
            for capabilities in [
                json!(null),
                json!({"conversationInput":"aisc.conversation-input/v1"}),
                json!({"conversationPaging":"aisc.conversation-paging/v1"}),
                json!({"conversationInput":"aisc.conversation-input/v1", "conversationPaging":"aisc.conversation-paging/v1"}),
            ] {
                let supported = capabilities.as_object().is_some_and(|caps| caps.len() == 2);
                let peer = crate::serve::ReadyBanner { capabilities, ..Default::default() };
                assert_eq!(peer.check_operation("cli", &json!({"argv":argv})).is_ok(), supported);
                peer.check_operation("cli", &json!({"argv":["conversation", "read"]})).unwrap();
            }
        }
    }

    #[test]
    fn legacy_history_retains_text_and_warns_only_for_the_actual_peer() {
        use serde_json::json;
        for cap in [json!(null), json!("aisc.conversation-input/v2"), json!("aisc.conversation-input/v1")] {
            let banner = crate::serve::ReadyBanner {
                capabilities: json!({"conversationInput": cap}),
                ..Default::default()
            };
            for command in ["list", "read"] {
                let args = json!({"argv": ["conversation", command, "--format", "json"]});
                let mut data = json!({"messages": [{"text":"old", "input": {"future": 1}}],
                                      "conversations":[{"title":"title"}]});
                super::adapt_conversation_result(&banner, "cli", &args, &mut data);
                assert_eq!(data["messages"][0]["text"], "old");
                assert_eq!(data["conversations"][0]["title"], "title");
                let legacy = cap != "aisc.conversation-input/v1";
                assert_eq!(data["input_degraded"] == true, legacy);
                assert_eq!(data["messages"][0]["input"].is_null(), legacy);
            }
        }
    }

    use super::*;

    #[test]
    fn paging_is_negotiated_on_each_peer_and_legacy_only_receives_verified_read_args() {
        use serde_json::json;
        let args = json!({"argv": ["conversation", "read", "--tail", "100", "--format", "json",
                                    "--cursor", "latest"]});
        for capability in [json!(null), json!("v2"), json!("aisc.conversation-paging/v1")] {
            let peer = crate::serve::ReadyBanner {
                capabilities: json!({"conversationPaging": capability}),
                ..Default::default()
            };
            let mut data = json!({"messages": [{"text":"kept"}]});
            super::adapt_conversation_result(&peer, "cli", &args, &mut data);
            let legacy = capability != "aisc.conversation-paging/v1";
            assert_eq!(data["paging_degraded"] == true, legacy);
            let wire = super::conversation_request(&peer, "cli", &args);
            assert_eq!(wire["argv"].as_array().unwrap().len(), if legacy { 6 } else { 8 });
            assert_eq!(data["messages"][0]["text"], "kept");
        }
    }

    #[test]
    fn read_input_preserved_with_legacy_messages() {
        let input = serde_json::json!({
            "originalText": null, "command": "/demo", "arguments": "one",
            "skills": [], "source": "claude.command", "reconstruction": "reconstructed"
        });
        let data = serde_json::json!({"messages": [
            {"role": "user", "kind": "command", "text": "/demo one", "input": input},
            {"role": "user", "kind": "message", "text": "old"}
        ]});
        let page: ConversationReadResult = serde_json::from_value(data).unwrap();
        let wire = serde_json::to_value(page).unwrap();
        assert_eq!(wire["messages"][0]["input"], input);
        assert!(wire["messages"][1].get("input").is_none());
    }

    #[test]
    fn list_argv_shape() {
        let argv = conversation_list_argv("C:/ws");
        assert_eq!(argv[0], "conversation");
        assert_eq!(argv[1], "list");
        assert!(argv.contains(&"--format".into()));
        let i = argv.iter().position(|a| a == "--workspace").unwrap();
        assert_eq!(argv[i + 1], "C:/ws");
    }

    #[test]
    fn preflight_argv_shape() {
        let argv = conversation_preflight_argv("/ws", "24b70882-2d45-4cec-a9e2-66f8c012481f", "codex");
        assert_eq!(argv[1], "preflight");
        let i = argv.iter().position(|a| a == "--conversation-id").unwrap();
        assert_eq!(argv[i + 1], "24b70882-2d45-4cec-a9e2-66f8c012481f");
        let i = argv.iter().position(|a| a == "--agent").unwrap();
        assert_eq!(argv[i + 1], "codex");
    }

    #[test]
    fn conversation_summary_preserves_parent_thread_id() {
        let value = serde_json::json!({
            "conversation_id": "01a1384e-94b7-7012-8cd2-f1afa3dfbc76",
            "agent": "codex",
            "title": "Reply with exactly: CHILD_OK",
            "parent_thread_id": "01a1384e-819d-75c0-a6c5-e7c12d9a45b0"
        });
        let summary = serde_json::from_value::<ConversationSummary>(value).unwrap();
        assert_eq!(
            summary.parent_thread_id.as_deref(),
            Some("01a1384e-819d-75c0-a6c5-e7c12d9a45b0")
        );
    }

    #[test]
    fn conversation_uuid_accepts_any_rfc4122_version() {
        // v4 (Claude) and v7 (Codex) both pass; garbage does not.
        assert!(is_conversation_uuid("24b70882-2d45-4cec-a9e2-66f8c012481f"));
        assert!(is_conversation_uuid("01a04ca9-d3f6-7021-b9e7-50d48d818c65"));
        assert!(!is_conversation_uuid(""));
        assert!(!is_conversation_uuid("not-a-uuid"));
        assert!(!is_conversation_uuid("24b708822d454ceca9e266f8c012481f"));
    }

    #[test]
    fn read_argv_shape_with_and_without_paging() {
        let plain = conversation_read_argv("/ws", "01a04ca9-d3f6-7021-b9e7-50d48d818c65", "codex", None, None);
        assert!(!plain.contains(&"--tail".into()));
        assert!(!plain.contains(&"--before".into()));
        assert_eq!(plain.last().map(|s| s.as_str()), Some("json"));
        let paged = conversation_read_argv("/ws", "01a04ca9-d3f6-7021-b9e7-50d48d818c65", "codex", Some(80), Some(240));
        let i = paged.iter().position(|a| a == "--tail").unwrap();
        assert_eq!(paged[i + 1], "80");
        let j = paged.iter().position(|a| a == "--before").unwrap();
        assert_eq!(paged[j + 1], "240");
    }
}
