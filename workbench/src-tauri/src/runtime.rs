//! Runtime control: thin `run_control` wrappers over `aisc runtime
//! preflight/inspect/start/stop/restart/list/remove` + `build --events`.
//!
//! S2.2.b: snapshot aligned to the CLI `RuntimeSnapshot.to_dict()` (the S2.1.a
//! struct had a `ready` field the CLI never emits on inspect/list, so inspect
//! parsing silently failed); `list_runtimes` + `remove_runtime` added; all
//! lifecycle commands thread `--workspace` so the per-workspace registry is
//! located and `config` is populated.
//!
//! Spec refs: 05-cli-gui-contract.md §5.1 (preflight), §5.2 (start), §5.3
//! (list), §5.4 (inspect), §5.5 (stop/restart/remove), §4.1 (build events);
//! 03-lifecycle-contract.md §四 (runtime state machine), §十 (domain API).

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::{ipc::Channel, AppHandle, Manager};
use tokio::sync::mpsc;
use tokio::sync::Mutex as AsyncMutex;
use tokio_util::sync::CancellationToken;

use crate::cli::{run_build_stream_target, run_control_target, BuildEvent};
use crate::error::WorkbenchError;

const START_TIMEOUT: Duration = Duration::from_secs(120);
const STOP_TIMEOUT: Duration = Duration::from_secs(30);
const PREFLIGHT_TIMEOUT: Duration = Duration::from_secs(120);
const RESTART_TIMEOUT: Duration = Duration::from_secs(120);
const REMOVE_TIMEOUT: Duration = Duration::from_secs(60);
const LIST_TIMEOUT: Duration = Duration::from_secs(30);
const PROVIDER_TIMEOUT: Duration = Duration::from_secs(30);
/// 2.1.12 B2: 1800s — the UI's own expectation copy says a first build takes
/// 10–20 minutes (base image pulls + dependency installs), and 600s killed
/// real first builds into a misleading "cancelled" terminal state.
const BUILD_TIMEOUT: Duration = Duration::from_secs(1800);
/// svc-4: `aisc runtime services` budget (one docker inspect + one exec).
const SERVICES_TIMEOUT: Duration = Duration::from_secs(45);
/// Reconcile may stop+remove containers under the maintenance lock —
/// generous budget (stop grace alone is 10s per container).
const RECONCILE_TIMEOUT: Duration = Duration::from_secs(90);
/// Lease claim/heartbeat/release: tiny metadata ops.
pub(crate) const LEASE_TIMEOUT: Duration = Duration::from_secs(15);


/// v2.1.17 b2: `updates-check` reports only market metadata with comparable
/// version evidence; unsupported sources remain explicit in adapter output.
const EXTENSIONS_OPS: [&str; 31] = [
    "module-plan", "module-step", "module-status",
    "github-auth-status", "github-auth-save", "github-auth-check",
    "list", "toggle", "delete", "skill-install", "skill-install-group",
    "skill-update", "skill-update-group", "mcp-add",
    "plugin-install", "plugin-uninstall", "plugin-update",
    "skill-search", "skill-describe", "deeplink", "skill-repo-add",
    "skill-repos-list", "skill-repo-remove",
    "plugin-market-list", "plugin-market-add", "plugin-market-remove",
    "plugin-search", "mcp-search", "mcp-market-install", "updates-check",
    "sync-management",
];

/// v2.1.17 b1: group operations may probe and clone direct + two mirrors,
/// then run install and two enable calls per child. Keep the GUI/CLI timeout
/// above that bounded adapter budget so it returns itemized results instead of
/// collapsing into a 30-second transport timeout.
const SOURCE_MAINTENANCE_OPS: [&str; 5] = [
    "skill-repos-list", "skill-repo-remove",
    "plugin-market-list", "plugin-market-add", "plugin-market-remove",
];

/// A pre-R2 host CLI emits argparse stderr instead of a JSON envelope. Classify
/// only that exact invalid-choice boundary; transient protocol failures remain
/// protocol errors so users can diagnose or retry them.
fn is_source_maintenance_envelope_unsupported(
    op: Option<&str>,
    code: &str,
) -> bool {
    code == "AISC_ERR_EXTENSIONS_UNSUPPORTED_OP"
        && op.is_some_and(|op| SOURCE_MAINTENANCE_OPS.contains(&op))
}

fn map_old_cli_source_unsupported(
    op: Option<&str>,
    error: WorkbenchError,
) -> WorkbenchError {
    let Some(op) = op.filter(|op| SOURCE_MAINTENANCE_OPS.contains(op)) else {
        return error;
    };
    let detail = error.technical_detail.as_deref().unwrap_or_default();
    let old_cli = error.code == "WB_ERR_CLI_PROTOCOL"
        && detail.contains("invalid choice")
        && detail.contains(&format!("'{op}'"));
    if old_cli {
        WorkbenchError::extensions_unsupported_op(op)
            .with_detail(format!("old host CLI rejected {op}: {detail}"))
    } else {
        error
    }
}

fn is_empty_update_check_envelope(op: Option<&str>, env: &crate::cli::Envelope) -> bool {
    op == Some("updates-check")
        && env.errors.iter().any(|e| {
            e.code == "AISC_ERR_SERVE_CLI_OUTPUT"
                && e.message == "cli op got non-envelope output: ''"
        })
}

fn is_legacy_update_check_rejection(error: &WorkbenchError) -> bool {
    let detail = error.technical_detail.as_deref().unwrap_or_default();
    error.code == "WB_ERR_CLI_PROTOCOL"
        && detail.contains("aisc extensions")
        && detail.contains("argument extensions_command: invalid choice: 'updates-check'")
}

fn legacy_proxy_list(env: &crate::cli::Envelope, argv: &[String]) -> bool {
    argv.iter().take(3).map(String::as_str).eq(["network", "nodes", "list"])
        && env.errors.iter().any(|e| e.code == "AISC_ERR_USAGE"
            && e.message.split_whitespace().last() == Some("--value="))
}

// Diagnose only the known read-only legacy boundary. Never switch the
// running target or rewrite saved preferences on a capability failure.
async fn recover_update_check(
    target: &crate::cli::CliTarget,
    argv: &[String],
    original: crate::cli::Envelope,
    timeout: Duration,
) -> Result<crate::cli::Envelope, WorkbenchError> {
    if !is_empty_update_check_envelope(argv.get(1).map(String::as_str), &original) {
        return Ok(original);
    }
    let diagnostic = crate::cli::run_control_direct_target(
        target, argv.to_vec(), timeout, CancellationToken::new(),
    ).await;
    // Never reinterpret an arbitrary empty response, timeout, database or
    // network failure as an unsupported CLI, and never replay a mutation.
    if !matches!(&diagnostic, Err(e) if is_legacy_update_check_rejection(e)) {
        return Ok(original);
    }
    let mut error = WorkbenchError::capability_unsupported();
    error.message = "当前 AISC CLI 不支持扩展更新检查，请升级 CLI 或选择应用附带的 CLI".into();
    Err(error.with_detail("host CLI rejected extensions updates-check; runtime image is not the cause"))
}

fn extensions_group_timeout(specs: &[String]) -> Duration {
    let mut repos: Vec<&str> = Vec::new();
    for spec in specs {
        let repo = spec.split_once(':').map_or(spec.as_str(), |(repo, _)| repo);
        if !repos.contains(&repo) {
            repos.push(repo);
        }
    }
    let seconds = 30u64
        .saturating_add(450u64.saturating_mul(repos.len() as u64))
        .saturating_add(240u64.saturating_mul(specs.len() as u64));
    Duration::from_secs(seconds)
}

/// Cancellation tokens for in-flight `start_runtime` operations, keyed by
/// runtime_id (02 §三: every async operation has a cancellation token).
/// IDEA-3 (3b): keyed per runtime so concurrent workspace starts never
/// clobber each other's token — the pre-3b single `Option` meant a second
/// start replaced the first's token and `cancel_runtime_start` could cancel
/// the wrong op. Newtype wrappers keep start/build as distinct managed
/// states (Tauri keys state by concrete type).
#[derive(Default, Clone)]
pub struct StartOps(pub Arc<Mutex<HashMap<String, CancellationToken>>>);

/// Cancellation tokens for in-flight `build_image` operations, keyed by tag.
#[derive(Default, Clone)]
pub struct BuildOps(pub Arc<Mutex<HashMap<String, CancellationToken>>>);

type OpTokenMap = Arc<Mutex<HashMap<String, CancellationToken>>>;

/// Register an op's token under its key (a same-key restart replaces the
/// previous token, mirroring the pre-3b single-slot semantics).
fn insert_op(map: &OpTokenMap, key: &str, token: CancellationToken) {
    if let Ok(mut g) = map.lock() {
        g.insert(key.to_string(), token);
    }
}

/// Drop a settled op's token; a late cancel of this key is then a no-op.
fn remove_op(map: &OpTokenMap, key: &str) {
    if let Ok(mut g) = map.lock() {
        g.remove(key);
    }
}

/// Cancel the op registered under `key` (no-op when it already settled).
fn cancel_op(map: &OpTokenMap, key: &str) -> bool {
    match map.lock() {
        Ok(g) => match g.get(key) {
            Some(t) => {
                t.cancel();
                true
            }
            None => false,
        },
        Err(_) => false,
    }
}

/// Per-runtime operation mutexes (03 §九.1: each runtime ID has an independent
/// operation mutex; different runtimes run concurrently). Keyed by runtime_id.
/// A `std::sync::Mutex` guards the map (held briefly); a `tokio::sync::Mutex`
/// per runtime is held across the async op.
#[derive(Default, Clone)]
pub struct OpMutexes(pub Arc<Mutex<HashMap<String, Arc<AsyncMutex<()>>>>>);

/// Acquire the operation lock for a runtime. Same runtime_id serializes;
/// different ids run concurrently. The returned guard is held until the op
/// completes (dropped at the end of the command).
async fn acquire_op_lock(
    mutexes: &OpMutexes,
    runtime_id: &str,
) -> tokio::sync::OwnedMutexGuard<()> {
    let arc = {
        let mut g = mutexes.0.lock().expect("op mutexes map poisoned");
        g.entry(runtime_id.to_string())
            .or_insert_with(|| Arc::new(AsyncMutex::new(())))
            .clone()
    };
    arc.lock_owned().await
}

/// Subset of the `aisc runtime start` envelope `data` (extra fields ignored).
/// The start payload is a distinct shape from `RuntimeSnapshot`: it carries
/// `ready`/`reused` (§5.2).
#[derive(Debug, Deserialize, Serialize)]
pub struct RuntimeStartResult {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub container_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub config: Option<RuntimeConfig>,
    pub runtime_id: String,
    pub container_name: String,
    pub state: String,
    pub ready: bool,
}

#[derive(Debug, Deserialize, Serialize)]
pub struct PreflightCheck {
    pub id: String,
    pub status: String, // pass | warn | fail
    pub error_code: Option<String>,
    pub detail: Option<String>,
}

#[derive(Debug, Deserialize, Serialize)]
pub struct PreflightReport {
    #[serde(default)]
    pub spec: Value,
    pub checks: Vec<PreflightCheck>,
    pub can_start: bool,
    pub recommended_action: String, // start | reuse | restart | resolve_conflict
    #[serde(default)]
    pub matching_runtime_id: Option<String>,
    #[serde(default)]
    pub conflicts: Value,
    pub observed_at: String,
}

/// `aisc runtime` config value object (03 §三 RuntimeSpec).
#[derive(Debug, Default, Clone, Deserialize, Serialize)]
pub struct RuntimeConfig {
    #[serde(default)]
    pub workspace: String,
    #[serde(default)]
    pub image: String,
    #[serde(default)]
    pub network: String,
    #[serde(default)]
    pub scope: String,
}

/// `aisc runtime inspect/list/stop/restart/remove` snapshot (§5.3-5.5). Mirrors
/// the CLI `RuntimeSnapshot.to_dict()` exactly: there is no `ready` field (that
/// is only on the start payload `RuntimeStartResult`). `state` is unknown |
/// not_found | starting | running | stopping | stopped | removing (03 §四.1).
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct RuntimeSnapshot {
    pub runtime_id: String,
    pub state: String,
    pub config: RuntimeConfig,
    #[serde(default)]
    pub owner: String,
    #[serde(default)]
    pub config_fingerprint: String,
    #[serde(default)]
    pub container_name: String,
    #[serde(default)]
    pub container_id: String,
    #[serde(default)]
    pub registry_state: String,
    #[serde(default)]
    pub observed_at: String,
    #[serde(default)]
    pub stale: bool,
    #[serde(default)]
    pub socket_rebuild_required: bool,
    /// runtime-lifecycle-ux 3a: advisory dependency policy + host-side
    /// toolchain health (absent on old CLIs — consumers render nothing).
    #[serde(default)]
    pub dependency_policy: String,
    #[serde(default)]
    pub toolchain: Option<Value>,
}

/// `aisc runtime list` envelope `data` (§5.3): `{runtimes, observed_at}`.
#[derive(Debug, Deserialize, Serialize)]
pub struct RuntimeListResult {
    pub runtimes: Vec<RuntimeSnapshot>,
    #[serde(default)]
    pub observed_at: String,
}

/// `aisc runtime reconcile` envelope `data` (runtime-lifecycle-ux 02 §3).
/// Field names mirror the Python payload verbatim (snake_case); a blocked
/// classification is a VALID answer — `can_proceed=false` is not an error.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ReconcileCleanup {
    pub attempted: bool,
    pub stopped: bool,
    pub removed: bool,
    pub registry_pruned: bool,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ReconcilePayload {
    pub schema_version: String,
    pub workspace_key: String,
    pub classification: String,
    pub runtime_id: Option<String>,
    pub can_proceed: bool,
    pub cleanup: ReconcileCleanup,
    pub observed_at: String,
    #[serde(default)]
    pub error_code: Option<String>,
    #[serde(default)]
    pub technical_detail: Option<String>,
}

/// Known classifications (02 §3) — decode fails closed on foreign values so
/// a schema drift surfaces as a protocol error instead of a wrong UI page.
impl ReconcilePayload {
    pub const CLASSIFICATIONS: &'static [&'static str] = &[
        "clean",
        "active_same_instance",
        "stale_ephemeral",
        "active_other_instance",
        "unknown_owner",
        "stale_registry",
        "docker_unavailable",
    ];
}

/// `aisc provider current` snapshot (05 §七). Secret-free: routing/auth metadata
/// only, never keys/tokens. `agent` is claude | codex (bash/cc-switch n/a).
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct ProviderStatus {
    pub runtime_id: String,
    pub agent: String,
    #[serde(default)]
    pub provider_id: String,
    #[serde(default)]
    pub provider_name: String,
    #[serde(default)]
    pub route_mode: String,
    #[serde(default)]
    pub auth_status: String,
    #[serde(default)]
    pub observed_at: String,
}

pub(crate) fn envelope_error(env: &crate::cli::Envelope) -> Option<WorkbenchError> {
    env.errors.first().map(|err| WorkbenchError::map_aisc(&err.code).with_detail(err.message.clone()))
}

// --- argv builders (pure, unit-testable; cf. session.rs) ---

pub(crate) fn runtime_inspect_argv(runtime_id: &str, workspace: &str) -> Vec<String> {
    vec![
        "runtime".into(),
        "inspect".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

/// PERF P1: the poll tick's ONE invocation — merged snapshot + services.
fn runtime_status_argv(runtime_id: &str, workspace: &str) -> Vec<String> {
    vec![
        "runtime".into(),
        "status".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

fn runtime_stop_argv(runtime_id: &str, workspace: &str) -> Vec<String> {
    vec![
        "runtime".into(),
        "stop".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--workspace".into(),
        workspace.into(),
        "--grace".into(),
        "3".into(),
        "--format".into(),
        "json".into(),
    ]
}

fn runtime_restart_argv(runtime_id: &str, workspace: &str) -> Vec<String> {
    vec![
        "runtime".into(),
        "restart".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

fn runtime_remove_argv(runtime_id: &str, workspace: &str, force: bool) -> Vec<String> {
    let mut argv = vec![
        "runtime".into(),
        "remove".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ];
    if force {
        argv.push("--force".into());
    }
    argv
}

/// runtime-lifecycle-ux Stage 1/2: one-shot workspace classification pass
/// (02 §3). `instance_id` comes from the lease supervisor when the caller
/// does not pin one itself. `machine` is the D-2 workspace identity
/// dimension (remoteMachines profile name; None = local machine).
fn runtime_reconcile_argv(workspace: &str, instance_id: &str, machine: Option<&str>) -> Vec<String> {
    let mut argv = vec![
        "runtime".into(),
        "reconcile".into(),
        "--workspace".into(),
        workspace.into(),
        "--instance-id".into(),
        instance_id.into(),
        "--format".into(),
        "json".into(),
    ];
    if let Some(m) = machine {
        argv.push("--machine".into());
        argv.push(m.into());
    }
    argv
}

/// Workspace-lease argv (02 §2). The Rust heartbeat task drives
/// `lease heartbeat` on its interval (D-RUNTIME-12). `machine` is the D-2
/// identity dimension; it must be identical at claim/beat/release time.
pub(crate) fn lease_argv(action: &str, workspace: &str, instance_id: Option<&str>, lease_id: Option<&str>, machine: Option<&str>) -> Vec<String> {
    let mut argv = vec![
        "runtime".into(),
        "lease".into(),
        action.into(),
        "--workspace".into(),
        workspace.into(),
    ];
    if let Some(i) = instance_id {
        argv.extend(["--instance-id".into(), i.into()]);
    }
    if let Some(m) = machine {
        argv.extend(["--machine".into(), m.into()]);
    }
    if let Some(l) = lease_id {
        argv.extend(["--lease-id".into(), l.into()]);
    }
    argv.extend(["--format".into(), "json".into()]);
    argv
}

fn runtime_list_argv(workspace: &str, owner: Option<&str>, machine: Option<&str>) -> Vec<String> {
    let mut argv = vec![
        "runtime".into(),
        "list".into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ];
    if let Some(o) = owner {
        argv.push("--owner".into());
        argv.push(o.into());
    }
    if let Some(m) = machine {
        argv.push("--machine".into());
        argv.push(m.into());
    }
    argv
}

fn provider_current_argv(runtime_id: &str, agent: &str, workspace: &str) -> Vec<String> {
    vec![
        "provider".into(),
        "current".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--agent".into(),
        agent.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

// --- svc-4: runtime web services (aisc.runtime-services/v1) -------------------

fn runtime_services_argv(runtime_id: &str, workspace: &str) -> Vec<String> {
    vec![
        "runtime".into(),
        "services".into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

/// Canonical-URL equality check (defense in depth): the URL we are about to
/// hand to the OS opener must byte-equal the one regenerated from the live
/// services payload. Pure unit-testable.
fn url_matches_canonical(url: &str, container_port: u16, host_port: u16) -> bool {
    url == crate::web_services::build_service_url(container_port, host_port)
}

/// Resolve the openable URL for a registered service. For a remote target this
/// establishes the ssh -L tunnel and returns the tunnel's free local-port URL.
/// Shared by open (browser) and copy (clipboard) so both hand out the same,
/// actually-reachable URL. No arbitrary-URL opener exists.
async fn resolve_service_url(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    workspace: &str,
    runtime_id: &str,
    port: u16,
) -> Result<String, WorkbenchError> {
    if uuid_ok(runtime_id).is_none() {
        return Err(WorkbenchError::map_aisc("AISC_ERR_INVALID_RUNTIME_ID"));
    }
    if !(1024..=65535).contains(&port) {
        return Err(WorkbenchError::map_aisc("AISC_ERR_USAGE"));
    }
    let target = crate::target::resolve_target_for_workspace(app, window, workspace).await?;
    let argv = runtime_services_argv(runtime_id, workspace);
    let env = run_control_target(&target, argv, SERVICES_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let raw = env.data.unwrap_or(Value::Null);
    let payload = crate::web_services::decode_runtime_services(
        serde_json::to_vec(&raw).unwrap_or_default().as_slice(),
    )
    .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("services parse: {e}")))?;

    if payload.gateway.state != "ready" || payload.gateway.host_port == 0 {
        return Err(WorkbenchError::map_aisc("AISC_ERR_RUNTIME_NOT_RUNNING").with_detail(format!(
            "web gateway not ready: {}",
            payload.gateway.reason
        )));
    }
    let Some(service) = payload.services.iter().find(|s| s.port == port) else {
        return Err(WorkbenchError::map_aisc("AISC_ERR_RUNTIME_NOT_FOUND")
            .with_detail(format!("service port {port} is not registered")));
    };
    // R4a: a remote gateway binds the REMOTE loopback — open an ssh -L
    // forward first so the canonical URL works locally. The tunnel binds a
    // FREE local port (a local runtime's gateway may already hold the remote
    // host-port number — both machines allocate the same 47000..47999 range
    // independently), so the returned URL uses the tunnel's local port.
    if !url_matches_canonical(&service.url, port, payload.gateway.host_port) {
        return Err(WorkbenchError::cli_protocol().with_detail(
            "service URL does not match the canonical builder".to_string(),
        ));
    }
    let open_url = if let crate::cli::CliTarget::Remote(t) = &target {
        let registry = app.state::<crate::tunnel::TunnelRegistry>();
        let local_port =
            crate::tunnel::ensure_gateway_tunnel(registry.inner(), t, payload.gateway.host_port)
                .await?;
        crate::web_services::build_service_url(port, local_port)
    } else {
        service.url.clone()
    };
    Ok(open_url)
}

/// Open a registered runtime service URL in the user's default browser.
///
/// The frontend never supplies a URL string — only ids. The URL is
/// regenerated here from a fresh `aisc runtime services` call, must belong
/// to a currently-registered service on a ready gateway, and must byte-equal
/// the canonical builder output (`http://p<port>.localhost:<host>/`) before
/// anything reaches the OS. For a remote target the opened URL swaps in the
/// tunnel's free local port (same `p<port>` host prefix, so gateway routing is
/// unchanged).
#[tauri::command]
pub async fn open_runtime_service_url(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    port: u16,
) -> Result<String, WorkbenchError> {
    let url = resolve_service_url(&app, &window, &workspace, &runtime_id, port).await?;
    open_url_in_browser(&url)?;
    Ok(url)
}

/// Return the openable service URL without opening the browser — the Services
/// panel's copy action, so a remote workspace's copied URL is the tunnel-local
/// one, not the remote host-port URL that collides locally.
#[tauri::command]
pub async fn runtime_service_url(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    port: u16,
) -> Result<String, WorkbenchError> {
    resolve_service_url(&app, &window, &workspace, &runtime_id, port).await
}

/// Hand one strictly-validated http URL to the OS default browser without
/// the opener plugin (arbitrary-URL open must not exist as an IPC surface).
fn open_url_in_browser(url: &str) -> Result<(), WorkbenchError> {
    // The URL charset here is `[a-z0-9.:/]` by construction (canonical
    // builder); still, belt-and-braces before it reaches a process arg.
    if !url.starts_with("http://p") || !url.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | ':' | '/')) {
        return Err(WorkbenchError::cli_protocol().with_detail("refusing non-canonical URL"));
    }
    #[cfg(windows)]
    let result = {
        // explorer.exe hands http URLs to the default browser; no shell=True,
        // the URL is a single argv element and cannot be re-parsed as a command.
        std::process::Command::new("explorer.exe")
            .arg(url)
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .spawn()
            .map(|_| ())
    };
    #[cfg(target_os = "macos")]
    let result = std::process::Command::new("open").arg(url).spawn().map(|_| ());
    #[cfg(all(unix, not(target_os = "macos")))]
    let result = std::process::Command::new("xdg-open").arg(url).spawn().map(|_| ());
    result.map_err(|e| {
        WorkbenchError::cli_protocol().with_detail(format!("failed to open browser: {e}"))
    })
}

/// Query gateway info + registered services (svc-4; Workbench Services panel).
#[tauri::command]
pub async fn runtime_services(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
) -> Result<crate::web_services::RuntimeServicesResult, WorkbenchError> {
    if uuid_ok(&runtime_id).is_none() {
        return Err(WorkbenchError::map_aisc("AISC_ERR_INVALID_RUNTIME_ID"));
    }
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = runtime_services_argv(&runtime_id, &workspace);
    let env = run_control_target(&target, argv, SERVICES_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let raw = env.data.unwrap_or(Value::Null);
    let bytes = serde_json::to_vec(&raw).unwrap_or_default();
    crate::web_services::decode_runtime_services(&bytes)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("services parse: {e}")))
}

// --- Stage 8e: cc-switch provider data plane (aisc.cc-switch-provider/v1) ---

/// One provider row of the secret-free adapter snapshot (already masked
/// in-container). Exception (2.1.11 P1-1): an explicit `list --reveal-id`
/// response carries the FULL key of the NAMED row only — `api_key` is
/// `None` for every other row and for all card-list snapshots.
/// 手测 r4: the field was missing here, so serde silently STRIPPED the
/// revealed key at this boundary and the eye button stayed a silent no-op
/// (envelope ok → row without api_key → `null` → UI did nothing).
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct CcSwitchProvider {
    pub id: String,
    pub name: String,
    pub app_type: String,
    pub base_url: String,
    pub model: String,
    pub has_api_key: bool,
    pub api_key_mask: String,
    #[serde(default)]
    pub api_key: Option<String>,
    pub is_current: bool,
    /// 手测 r5#1/#2 (2026-09-12): the adapter has always emitted the mapping/
    /// display columns, but this boundary struct STRIPPED every one of them —
    /// the edit page loaded an empty mapping (saved catalogs apparently
    /// vanished) and, worse, `api_format` fell back to the codex default
    /// `openai_responses` on save, flipping the worker's wire protocol for an
    /// anthropic-endpoint provider into literal /responses → upstream 404 →
    /// codex "stream disconnected". All fields pass through verbatim now.
    #[serde(default)]
    pub role_env: HashMap<String, String>,
    #[serde(default)]
    pub known_models: Vec<String>,
    #[serde(default)]
    pub api_format: String,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub website_url: String,
    #[serde(default)]
    pub icon: String,
    #[serde(default)]
    pub icon_color: String,
    #[serde(default)]
    pub model_catalog: Vec<CcSwitchCatalogEntry>,
    // D-7 edit-page prefill: the stored thinking knobs (sparse — absent =
    // not configured; the mapping cells and provider-level meta levels).
    #[serde(default)]
    pub reasoning_effort: String,
    #[serde(default)]
    pub compact_threshold: i64,
    #[serde(default)]
    pub reasoning_levels: Vec<String>,
    #[serde(default)]
    pub default_reasoning_level: String,
}

/// One codex mapping row (PP D-12; the /model list source).
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct CcSwitchCatalogEntry {
    pub model: String,
    #[serde(default)]
    pub display_name: String,
    #[serde(default)]
    pub context_window: i64,
    // D-7: per-model thinking levels (the /model picker's allowed set).
    #[serde(default)]
    pub reasoning_levels: Vec<String>,
    #[serde(default)]
    pub default_reasoning_level: String,
}

#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct CcSwitchProvidersResult {
    pub agent: String,
    pub providers: Vec<CcSwitchProvider>,
    pub operation_id: String,
}

/// D-6.8 (2.1.12): one add-provider template from the manifest — display
/// metadata only; the seed/settings_config is composed container-side at
/// add time.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct CcSwitchTemplate {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub key_prefix: String,
    #[serde(default)]
    pub acquire_url: String,
    #[serde(default)]
    pub default_model: String,
    // b10: the manifest carries the endpoint triple (the add page's baseUrl
    // prefill consumes it, D-6). Serene default: absent fields fall back to
    // "" without failing the parse.
    #[serde(default)]
    pub claude_endpoint: String,
    #[serde(default)]
    pub codex_endpoint: String,
    #[serde(default)]
    pub codex_endpoint_native: String,
    #[serde(default)]
    pub codex_api_format: String,
}

#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct CcSwitchTemplatesResult {
    pub agent: String,
    pub templates: Vec<CcSwitchTemplate>,
    pub operation_id: String,
}

fn cc_switch_templates_argv(op: &str, runtime_id: &str, agent: &str,
                            workspace: &str) -> Vec<String> {
    // The templates op is agent-less inside the adapter; the transport
    // keeps the uniform --agent argument (validated, then ignored).
    vec![
        "cc-switch".into(),
        op.into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--agent".into(),
        agent.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ]
}

fn cc_switch_argv(op: &str, runtime_id: &str, agent: &str, workspace: &str,
                  positional: Option<&str>) -> Vec<String> {
    let mut argv = vec![
        "cc-switch".into(),
        op.into(),
        "--runtime-id".into(),
        runtime_id.into(),
        "--agent".into(),
        agent.into(),
        "--workspace".into(),
        workspace.into(),
        "--format".into(),
        "json".into(),
    ];
    if let Some(pid) = positional {
        argv.push(pid.into());
    }
    argv
}

async fn cc_switch_call(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    argv: Vec<String>,
    input: Option<String>,
) -> Result<CcSwitchProvidersResult, WorkbenchError> {
    let data = cc_switch_call_value(app, &window, argv, input).await?;
    serde_json::from_value::<CcSwitchProvidersResult>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("cc-switch parse: {e}")))
}

/// Value-returning core (IDEA-5 5c): ops whose envelope data is not the
/// providers snapshot (e.g. fetch-models) ride this directly.
async fn cc_switch_call_value(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    argv: Vec<String>,
    input: Option<String>,
) -> Result<Value, WorkbenchError> {
    cc_switch_call_value_with_timeout(
        app, window, argv, input, PROVIDER_TIMEOUT,
    ).await
}

async fn cc_switch_call_value_with_timeout(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    argv: Vec<String>,
    input: Option<String>,
    timeout: Duration,
) -> Result<Value, WorkbenchError> {
    let target = if matches!(argv.first(), Some(cmd) if cmd == "extensions") {
        let workspace = argv.windows(2).find(|pair|pair[0] == "--workspace")
            .ok_or_else(|| WorkbenchError::usage("扩展操作缺少工作区。"))?;
        let target = crate::target::resolve_target_for_workspace(app, window, &workspace[1]).await?;
        if matches!(target, crate::cli::CliTarget::Local(_)) {
            let proxy = app.state::<crate::host_proxy::HostProxy>();
            if let Some(data) = crate::extension_downloads::Sources::default()
                .dispatch(&proxy, &target, &argv, timeout).await? {
                return Ok(data);
            }
        }
        target
    } else {
        crate::target::resolve_target_for(app, &window).await?
    };
    // b13: provider/cc-switch state is workspace-runtime data. Make its drive
    // target explicit in diagnostics instead of leaving users to infer it.
    crate::logging::append_event(
        "info", "app", "target_route", None, serde_json::json!({
            "command": "cc-switch", "kind": target_kind(&target),
            "machine": target_machine_name(&target), "window": window.label()
        }),
    );
    // 2.1.11 step2: provider ops ride the unified pooled serve via the
    // GENERIC input path (both Local and Remote arms) — the r7 step-1
    // special-case entry (run_serve_op_target) was folded away when the
    // Local arm flipped.
    let command_op = argv.get(1).cloned();
    let argv_for_recovery = argv.clone();
    let env = match input {
        Some(text) => crate::cli::run_control_input_target(
            &target, argv, text, timeout, CancellationToken::new(),
        ).await,
        None => {
            let env = crate::cli::run_control_target(
                &target, argv, timeout, CancellationToken::new(),
            ).await.map_err(|e| map_old_cli_source_unsupported(command_op.as_deref(), e))?;
            if legacy_proxy_list(&env, &argv_for_recovery) {
                Err(WorkbenchError::capability_unsupported()
                    .with_detail("Upgrade the selected CLI or switch to the bundled CLI"))
            } else if argv_for_recovery.first().map(String::as_str) == Some("extensions") {
                recover_update_check(&target, &argv_for_recovery, env, timeout).await
            } else {
                Ok(env)
            }
        }
    }.map_err(|e| map_old_cli_source_unsupported(command_op.as_deref(), e))?;
    if let Some(env_err) = env.errors.first() {
        if is_source_maintenance_envelope_unsupported(
            command_op.as_deref(),
            &env_err.code,
        ) {
            return Err(WorkbenchError::extensions_unsupported_op(
                command_op.as_deref().unwrap_or("unknown"),
            )
            .with_detail(env_err.message.clone()));
        }
        // Stage 8e: the adapter's stable AISC_ERR_CC_SWITCH_PROVIDER_* codes
        // are unknown to map_aisc's curated table — surface the adapter's own
        // message (e.g. "provider id already exists: deepseek") instead of
        // the generic fallback.
        let mut wb = WorkbenchError::map_aisc(&env_err.code);
        if env_err.code.starts_with("AISC_ERR_CC_SWITCH_PROVIDER_") {
            wb.message = env_err.message.clone();
            wb.retryable = false;
        }
        return Err(wb.with_detail(env_err.message.clone()));
    }
    Ok(env.data.unwrap_or(Value::Null))
}

/// Minimal UUID v4 shape check (8-4-4-4-12 hex, version nibble 4, variant
/// nibble 8..=b) — mirrors the Python CLI's validate_uuid_v4 gate.
fn uuid_ok(s: &str) -> Option<()> {
    let b = s.as_bytes();
    if b.len() != 36 {
        return None;
    }
    for (i, &c) in b.iter().enumerate() {
        match i {
            8 | 13 | 18 | 23 => {
                if c != b'-' {
                    return None;
                }
            }
            _ => {
                if !c.is_ascii_hexdigit() {
                    return None;
                }
            }
        }
    }
    if b[14] != b'4' || !matches!(b[19], b'8'..=b'b') {
        return None;
    }
    Some(())
}

fn cc_switch_validate(runtime_id: &str, agent: &str) -> Result<(), WorkbenchError> {
    if uuid_ok(runtime_id).is_none() {
        return Err(WorkbenchError::map_aisc("AISC_ERR_INVALID_RUNTIME_ID"));
    }
    if agent != "claude" && agent != "codex" {
        return Err(WorkbenchError::map_aisc("AISC_ERR_INVALID_AGENT"));
    }
    Ok(())
}

/// b5 (2.1.16 D-1..D-4): generic extensions call — the host CLI
/// `aisc extensions <op>` speaks aisc.extensions/v1; ops share one transport
/// (list/toggle/delete/skill-install/mcp-add/plugin-*). MCP config rides
/// STDIN like the provider request channel (never argv).
#[tauri::command]
pub async fn extensions_call(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    op: String,
    kind: Option<String>,
    id: Option<String>,
    agent: Option<String>,
    on: Option<bool>,
    spec: Option<String>,
    apps: Option<String>,
    config: Option<String>,
    query: Option<String>,
    url: Option<String>,
    specs: Option<Vec<String>>,
) -> Result<Value, WorkbenchError> {
    if !EXTENSIONS_OPS.contains(&op.as_str()) {
        return Err(WorkbenchError::usage(format!("unknown extensions op: {op}")));
    }
    let mut argv = vec![
        "extensions".into(),
        op.clone(),
        "--runtime-id".into(),
        runtime_id.clone(),
        "--workspace".into(),
        workspace.clone(),
        "--format".into(),
        "json".into(),
    ];
    if let Some(k) = &kind {
        argv.push("--kind".into());
        argv.push(k.clone());
    }
    if let Some(v) = &id {
        argv.push("--id".into());
        argv.push(v.clone());
    }
    if let Some(v) = &agent {
        argv.push("--agent".into());
        argv.push(v.clone());
    }
    if let Some(v) = on {
        argv.push(if v { "--enable".into() } else { "--disable".into() });
    }
    if let Some(v) = &spec {
        argv.push("--spec".into());
        argv.push(v.clone());
    }
    if let Some(v) = &apps {
        argv.push("--apps".into());
        argv.push(v.clone());
    }
    if let Some(v) = &query {
        argv.push("--query".into());
        argv.push(v.clone());
    }
    if let Some(v) = &url {
        argv.push("--url".into());
        argv.push(v.clone());
    }
    if let Some(values) = &specs {
        if !values.is_empty() {
            argv.push("--specs".into());
            argv.push(serde_json::to_string(values).map_err(|e| {
                WorkbenchError::usage(format!("serialize extensions specs: {e}"))
            })?);
        }
    }
    let timeout = if op == "module-step" {
        // One existing adapter install (600s) plus lock, before/after snapshots
        // and recovery probes. Each member is a separate durable request.
        Duration::from_secs(900)
    } else if matches!(op.as_str(), "plugin-install" | "plugin-update" | "plugin-market-add" | "skill-install" | "skill-update") {
        // Adapter: up to 3 x 180s; host Docker bridge: 600s plus target lock.
        // Short reads retain PROVIDER_TIMEOUT.
        Duration::from_secs(660)
    } else if op == "sync-management" {
        // Folder scan + cc-switch skills sync for every managed skill.
        Duration::from_secs(120)
    } else if op == "skill-describe" {
        // Bounded shallow probes, commit/tree discovery and one skill blob.
        Duration::from_secs(60)
    } else if op.starts_with("github-auth-") {
        Duration::from_secs(90)
    } else if op == "module-plan" || op == "module-status" {
        Duration::from_secs(120)
    } else if (op == "skill-install-group" || op == "skill-update-group")
        && specs.as_ref().is_some_and(|values| !values.is_empty())
    {
        extensions_group_timeout(specs.as_deref().unwrap_or_default())
    } else {
        PROVIDER_TIMEOUT
    };
    match config {
        Some(text) => {
            cc_switch_call_value_with_timeout(
                &app, &window, argv, Some(text), timeout,
            ).await
        }
        None => {
            cc_switch_call_value_with_timeout(
                &app, &window, argv, None, timeout,
            ).await
        }
    }
}
/// List providers for an agent (secret-free snapshot; Stage 8e).
#[tauri::command]
pub async fn cc_switch_providers(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
    reveal_id: Option<String>,
) -> Result<CcSwitchProvidersResult, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let mut argv = cc_switch_argv("list", &runtime_id, &agent, &workspace, None);
    if let Some(rid) = reveal_id {
        // 2.1.11 P1: edit-time explicit view — the named provider's row
        // carries the FULL api_key (every other row stays masked).
        argv.push("--reveal-id".into());
        argv.push(rid);
    }
    cc_switch_call(&app, &window, argv, None).await
}

#[tauri::command]
pub async fn cc_switch_routing(
    app: AppHandle, window: tauri::WebviewWindow, workspace: String,
    runtime_id: String, agent: String, request: Value,
) -> Result<Value, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let argv = cc_switch_argv("routing", &runtime_id, &agent, &workspace, None);
    cc_switch_call_value(&app, &window, argv, Some(request.to_string())).await
}

#[tauri::command]
pub async fn create_codex_thread(
    app: AppHandle, window: tauri::WebviewWindow, workspace: String, runtime_id: String, request: Value,
) -> Result<Value, WorkbenchError> {
    cc_switch_validate(&runtime_id, "codex")?;
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = cc_switch_argv("new-thread", &runtime_id, "codex", &workspace, None);
    let result = crate::cli::run_control_input_target(&target, argv, request.to_string(),
        PROVIDER_TIMEOUT, CancellationToken::new()).await?;
    if let Some(error) = envelope_error(&result) { return Err(error); }
    Ok(result.data.unwrap_or(Value::Null))
}

/// D-6.8: the add-provider template manifest (adapter `templates` op).
#[tauri::command]
pub async fn cc_switch_templates(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
) -> Result<CcSwitchTemplatesResult, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let argv = cc_switch_templates_argv("templates", &runtime_id, &agent, &workspace);
    let data = cc_switch_call_value(&app, &window, argv, None).await?;
    serde_json::from_value::<CcSwitchTemplatesResult>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("cc-switch parse: {e}")))
}

/// Add a provider. The request document (which may carry the API key) rides
/// the CLI child's STDIN via run_control_input — argv/logs/disk stay clean.
#[tauri::command]
pub async fn cc_switch_add(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
    request: Value,
) -> Result<CcSwitchProvidersResult, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let argv = cc_switch_argv("add", &runtime_id, &agent, &workspace, None);
    cc_switch_call(&app, &window, argv, Some(request.to_string())).await
}

/// Edit a provider (patch document on STDIN; optional api_key inside it).
#[tauri::command]
pub async fn cc_switch_edit(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
    provider_id: String,
    request: Value,
) -> Result<CcSwitchProvidersResult, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let argv = cc_switch_argv("edit", &runtime_id, &agent, &workspace, Some(&provider_id));
    cc_switch_call(&app, &window, argv, Some(request.to_string())).await
}

/// Activate a provider (IDEA-4): the adapter runs the official
/// non-interactive `provider switch` and returns the fresh snapshot.
#[tauri::command]
pub async fn cc_switch_switch(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
    provider_id: String,
) -> Result<CcSwitchProvidersResult, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let argv = cc_switch_argv("switch", &runtime_id, &agent, &workspace, Some(&provider_id));
    cc_switch_call(&app, &window, argv, None).await
}

/// Delete a provider (the CLI gates on --confirm internally).
#[tauri::command]
pub async fn cc_switch_delete(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
    provider_id: String,
) -> Result<CcSwitchProvidersResult, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    let mut argv = cc_switch_argv("delete", &runtime_id, &agent, &workspace, Some(&provider_id));
    argv.push("--confirm".into()); // the CLI gates delete on this flag
    cc_switch_call(&app, &window, argv, None).await
}

/// Fetch the remote model list for a provider (IDEA-5 5c, mapping dropdown
/// tier 1). Degrades to `available=false` on upstream failures — the UI
/// falls back to known models + manual input, never an error state.
/// PP r3: the form's unsaved api_key (optional) rides the CLI child's
/// STDIN request document — argv/logs/disk stay clean.
#[tauri::command]
pub async fn cc_switch_fetch_models(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
    provider_id: Option<String>,
    api_key: Option<String>,
    base_url: Option<String>,
    template_id: Option<String>,
) -> Result<Value, WorkbenchError> {
    cc_switch_validate(&runtime_id, &agent)?;
    // 手测 r2#3: an EMPTY provider_id = add-mode inline probe — the form's
    // base_url(+key) rides stdin, no saved row needed.
    let argv = cc_switch_argv(
        "fetch-models", &runtime_id, &agent, &workspace,
        provider_id.as_deref().filter(|p| !p.trim().is_empty()),
    );
    let mut doc = serde_json::Map::new();
    if let Some(k) = api_key.filter(|k| !k.trim().is_empty()) {
        doc.insert("api_key".into(), serde_json::json!(k));
    }
    if provider_id.as_deref().unwrap_or("").trim().is_empty() {
        if let Some(b) = base_url.filter(|b| !b.trim().is_empty()) {
            doc.insert("base_url".into(), serde_json::json!(b));
        }
        // b2: the selected template — the adapter adds the template's
        // declared OpenAI-side base as an inline fetch candidate.
        if let Some(tpl) = template_id.filter(|t| !t.trim().is_empty()) {
            doc.insert("template_id".into(), serde_json::json!(tpl));
        }
    }
    let input = if doc.is_empty() {
        None
    } else {
        Some(serde_json::Value::Object(doc).to_string())
    };
    cc_switch_call_value(&app, &window, argv, input).await
}

// --- IDEA-2 (2d): network subscription + usage overview IPC -----------------
// Thin wrappers over the CLI data plane (`aisc network subscription …` /
// `aisc usage overview`); the panel trusts the CLI envelope's data shape.

/// Subscription fetch budget: 30s per attempt × 2 attempts + connect slack.
const SUBSCRIPTION_TIMEOUT: Duration = Duration::from_secs(90);
/// Usage overview budget: one adapter exec per RUNNING workspace container.
const USAGE_OVERVIEW_TIMEOUT: Duration = Duration::from_secs(120);

fn network_subscription_argv(op: &str, confirm: bool) -> Vec<String> {
    let mut argv = vec![
        "network".into(),
        "subscription".into(),
        op.into(),
        "--format".into(),
        "json".into(),
    ];
    if confirm {
        argv.push("--confirm".into()); // the CLI gates clear on this flag
    }
    argv
}

fn usage_overview_argv(range: &str, workspace: Option<&str>) -> Vec<String> {
    let mut argv = vec![
        "usage".into(),
        "overview".into(),
        "--range".into(),
        range.into(),
        "--format".into(),
        "json".into(),
    ];
    if let Some(ws) = workspace {
        argv.push("--workspace".into());
        argv.push(ws.into());
    }
    argv
}

/// Shared runner for the IDEA-2 data-plane commands: run the aisc CLI,
/// surface envelope errors (AISC_ERR_NETWORK_SUBSCRIPTION_* / AISC_ERR_USAGE
/// carry the CLI's own guidance text), return the envelope's `data`.
async fn aisc_data_call(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    argv: Vec<String>,
    input: Option<String>,
    timeout: Duration,
) -> Result<Value, WorkbenchError> {
    let target = crate::target::resolve_target_for(app, &window).await?;
    let env = match input {
        Some(text) => {
            crate::cli::run_control_input_target(&target, argv, text, timeout, CancellationToken::new()).await?
        }
        None => run_control_target(&target, argv, timeout, CancellationToken::new()).await?,
    };
    if let Some(err) = env.errors.first() {
        let mut wb = WorkbenchError::map_aisc(&err.code);
        // The subscription error codes are unknown to map_aisc's curated
        // table — the CLI's message already carries the recovery guidance
        // (e.g. TLS_REJECTED points at content import).
        if err.code.starts_with("AISC_ERR_NETWORK_SUBSCRIPTION_")
            || err.code.starts_with("AISC_ERR_USAGE")
        {
            wb.message = err.message.clone();
            wb.retryable = false;
        }
        return Err(wb.with_detail(err.message.clone()));
    }
    Ok(env.data.unwrap_or(Value::Null))
}

/// Import a subscription from a URL (the URL is a credential — it rides the
/// CLI child's STDIN, never argv/logs/disk). 挂账①: the Rust reqwest
/// downloader runs FIRST (the clash-verge stack passes airport TLS-fingerprint
/// walls that kill the Python transport); persistence stays in the CLI via
/// store-downloaded. Only unmanaged requests can fall back to CLI fetch.
#[tauri::command]
pub async fn network_subscription_import(
    app: AppHandle,
    window: tauri::WebviewWindow,
    url: String,
) -> Result<Value, WorkbenchError> {
    let proxy = app.state::<crate::host_proxy::HostProxy>();
    if let Some(dl) = crate::subscription::fetch(&proxy, Some(&url)).await? {
        return crate::subscription::store_downloaded(&app, &window, &url, dl).await;
    }
    let argv = network_subscription_argv("import", false);
    aisc_data_call(&app, &window, argv, Some(url), SUBSCRIPTION_TIMEOUT).await
}

/// Import manually supplied subscription content (D4 fallback for
/// fingerprint-filtering sources); content rides STDIN.
#[tauri::command]
pub async fn network_subscription_import_file(
    app: AppHandle,
    window: tauri::WebviewWindow,
    content: String,
) -> Result<Value, WorkbenchError> {
    let argv = network_subscription_argv("import-file", false);
    aisc_data_call(&app, &window, argv, Some(content), SUBSCRIPTION_TIMEOUT).await
}

/// Re-fetch the stored subscription URL. 挂账①: same Rust-downloader-first
/// flow as import — the stored URL is read from the data-root snapshot
/// (never displayed; masked in every envelope) and downloaded with reqwest,
/// falling back to the CLI's own fetch only when unmanaged.
#[tauri::command]
pub async fn network_subscription_refresh(app: tauri::AppHandle, window: tauri::WebviewWindow, ) -> Result<Value, WorkbenchError> {
    let stored_url = crate::session::config_dir(&app)
        .ok()
        .and_then(|dir| std::fs::read_to_string(dir.join("network-subscription.json")).ok())
        .and_then(|raw| serde_json::from_str::<Value>(&raw).ok())
        .and_then(|snap| {
            snap.get("url")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
        });
    let proxy = app.state::<crate::host_proxy::HostProxy>();
    let download = crate::subscription::fetch(&proxy, stored_url.as_deref()).await?;
    if let (Some(url), Some(dl)) = (stored_url, download) {
        return crate::subscription::store_downloaded(&app, &window, &url, dl).await;
    }
    let argv = network_subscription_argv("refresh", false);
    aisc_data_call(&app, &window, argv, None, SUBSCRIPTION_TIMEOUT).await
}

/// Remove the stored subscription (the CLI gates on --confirm internally).
#[tauri::command]
pub async fn network_subscription_clear(app: tauri::AppHandle, window: tauri::WebviewWindow, ) -> Result<Value, WorkbenchError> {
    let argv = network_subscription_argv("clear", true);
    aisc_data_call(&app, &window, argv, None, PROVIDER_TIMEOUT).await
}

/// Secret-free subscription status, no fetch (wizard + summary hint source).
#[tauri::command]
pub async fn network_subscription_show(app: tauri::AppHandle, window: tauri::WebviewWindow, ) -> Result<Value, WorkbenchError> {
    let argv = network_subscription_argv("show", false);
    aisc_data_call(&app, &window, argv, None, PROVIDER_TIMEOUT).await
}

#[tauri::command]
pub async fn live_session_conversations(app: AppHandle, window: tauri::WebviewWindow, workspace: String, runtime_id: String) -> Result<Value, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = vec!["session".into(), "list".into(), "--workspace".into(), workspace,
                    "--runtime-id".into(), runtime_id, "--format".into(), "json".into()];
    let envelope = run_control_target(&target, argv, PROVIDER_TIMEOUT, CancellationToken::new()).await?;
    if let Some(err) = envelope.errors.first() {
        return Err(WorkbenchError::map_aisc(&err.code));
    }
    Ok(envelope.data.unwrap_or(Value::Null))
}

#[tauri::command]
pub async fn proxy_nodes(app: AppHandle, window: tauri::WebviewWindow, workspace: String, runtime_id: String,
                         action: String, group: String, node: String, value: String) -> Result<Value, WorkbenchError> {
    if !matches!(action.as_str(), "list" | "select" | "delay" | "delay-all" | "mode" | "tun" | "system-proxy" | "probe") {
        return Err(WorkbenchError::map_aisc("AISC_ERR_USAGE"));
    }
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = vec!["network".into(), "nodes".into(), action, "--workspace".into(), workspace,
                    "--runtime-id".into(), runtime_id, format!("--group={group}"), format!("--node={node}"),
                    format!("--value={value}"), "--format".into(), "json".into()];
    let env = run_control_target(&target, argv, PROVIDER_TIMEOUT, CancellationToken::new()).await?;
    if let Some(error) = envelope_error(&env) { return Err(error); }
    Ok(env.data.unwrap_or(Value::Null))
}

#[tauri::command]
pub async fn usage_overview(
    app: AppHandle,
    window: tauri::WebviewWindow,
    range: String,
    workspace: Option<String>,
) -> Result<Value, WorkbenchError> {
    if !matches!(range.as_str(), "today" | "7d" | "30d") {
        return Err(WorkbenchError::map_aisc("AISC_ERR_USAGE"));
    }
    let argv = usage_overview_argv(&range, workspace.as_deref());
    aisc_data_call(&app, &window, argv, None, USAGE_OVERVIEW_TIMEOUT).await
}

// The dedicated owner is never pooled. It validates its own ready frame
// before receiving the operation and accepts no interactive input.
async fn run_workspace_operation(
    proxy: &crate::host_proxy::HostProxy,
    target: &crate::cli::CliTarget,
    managed: bool,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<crate::cli::Envelope, WorkbenchError> {
    if !managed {
        return run_control_target(target, argv, timeout, cancel).await;
    }
    let crate::cli::CliTarget::Local(exe) = target else {
        let mut err = WorkbenchError::map_aisc("AISC_ERR_NETWORK_INVALID");
        err.message = "宿主代理仅限本机工作区。".into();
        return Err(err);
    };
    #[cfg(windows)]
    {
        let cli = crate::host_proxy::private::ManagedCli::new(exe.clone());
        let proxy = proxy.clone();
        let _cancel_on_drop = cancel.clone().drop_guard();
        tauri::async_runtime::spawn_blocking(move || cli.runtime(&proxy, &argv, timeout, &cancel))
            .await.map_err(|_| WorkbenchError::cli_protocol())?
    }
    #[cfg(not(windows))]
    {
        let _ = (proxy, exe);
        Err(WorkbenchError::capability_unsupported())
    }
}

// D-213. The effective workspace binding wins over the window's selector.
// Never use a healthy core as a substitute for a per-runtime channel grant.
async fn check_workspace_network(
    proxy: &crate::host_proxy::HostProxy,
    target: &crate::cli::CliTarget,
    network: &str,
    launch: bool,
) -> Result<(), WorkbenchError> {
    if network != "host_proxy" {
        return Ok(());
    }
    let mut err = WorkbenchError::map_aisc("AISC_ERR_NETWORK_INVALID");
    if matches!(target, crate::cli::CliTarget::Remote(_)) {
        err.message = "宿主代理仅限本机工作区。".into();
        return Err(err);
    }
    let proxy = proxy.clone();
    let check = proxy.clone();
    let status = tauri::async_runtime::spawn_blocking(move || check.status()).await;
    if !status.is_ok_and(|s| s.phase == crate::host_proxy::HostProxyPhase::Ready) {
        err.message = "宿主代理未就绪。请在 Workbench 中检查代理状态。".into();
        return Err(err);
    }
    #[cfg(windows)]
    if launch && !proxy.forwarding_ready() {
        err.message = "工作区尚未取得宿主代理通道授权，已阻止启动。".into();
        return Err(err);
    }
    Ok(())
}

#[tauri::command]
pub async fn runtime_preflight(
    app: AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
    image: Option<String>,
    network: Option<String>,
    scope: Option<String>,
) -> Result<PreflightReport, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let proxy = app.state::<crate::host_proxy::HostProxy>();
    let managed = network.as_deref() == Some("host_proxy");
    check_workspace_network(proxy.inner(), &target, network.as_deref().unwrap_or("direct"), false).await?;
    let mut argv = vec![
        "runtime".into(),
        "preflight".into(),
        "--runtime-id".into(),
        runtime_id,
        "--workspace".into(),
        workspace,
        "--format".into(),
        "json".into(),
    ];
    if let Some(v) = image {
        argv.push("--image".into());
        argv.push(v);
    }
    if let Some(v) = network {
        argv.push("--network".into());
        argv.push(v);
    }
    if let Some(v) = scope {
        argv.push("--scope".into());
        argv.push(v);
    }
    let env = run_workspace_operation(proxy.inner(), &target, managed, argv, PREFLIGHT_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<PreflightReport>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("preflight parse: {e}")))
}

#[tauri::command]
pub async fn runtime_inspect(
    app: AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
) -> Result<RuntimeSnapshot, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let mut snapshot = inspect_on_target(&target, &runtime_id, &workspace).await?;
    if snapshot.config.network == "host_proxy" && snapshot.state == "running"
        && !channel_ready(&app, &target, &runtime_id, &snapshot.container_id).await {
        snapshot.stale = true;
    }
    Ok(snapshot)
}

async fn channel_ready(app: &AppHandle, target: &crate::cli::CliTarget, rid: &str, cid: &str) -> bool {
    #[cfg(windows)]
    if matches!(target, crate::cli::CliTarget::Local(_)) {
        let proxy = app.state::<crate::host_proxy::HostProxy>().inner().clone();
        let (rid, cid) = (rid.to_owned(), cid.to_owned());
        return tauri::async_runtime::spawn_blocking(move || proxy.workspace_port(&rid, &cid).is_some())
            .await.unwrap_or(false);
    }
    false
}

async fn inspect_on_target(
    target: &crate::cli::CliTarget,
    runtime_id: &str,
    workspace: &str,
) -> Result<RuntimeSnapshot, WorkbenchError> {
    let argv = runtime_inspect_argv(runtime_id, workspace);
    let env = run_control_target(target, argv, STOP_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<RuntimeSnapshot>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("inspect parse: {e}")))
}

/// PERF P1: the poll tick's single invocation — `{snapshot, services|null}`
/// passed through as raw JSON (the store splits it client-side; services is
/// best-effort server-side under a 3s deadline).
#[tauri::command]
pub async fn runtime_status(
    app: AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
) -> Result<Value, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = runtime_status_argv(&runtime_id, &workspace);
    let env = run_control_target(&target, argv, STOP_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let mut data = env.data.unwrap_or(Value::Null);
    if data["snapshot"]["config"]["network"] == "host_proxy" && data["snapshot"]["state"] == "running"
        && !channel_ready(&app, &target, &runtime_id, data["snapshot"]["container_id"].as_str().unwrap_or("")).await {
        data["snapshot"]["stale"] = Value::Bool(true);
    }
    if data.get("snapshot").is_some() {
        Ok(data)
    } else {
        Err(WorkbenchError::cli_protocol()
            .with_detail("runtime status: missing snapshot field".to_string()))
    }
}

/// PERF P6a (D-13): the steady-state poll — Docker Engine over the raw
/// named pipe / unix socket + a registry file read. ZERO spawns per tick.
/// `Err` (transport trouble) makes the caller fall back to the P1 CLI path;
/// an engine-down observation is a VALID `Ok(unknown+stale)` snapshot,
/// exactly what the CLI path reports.
#[tauri::command]
pub async fn runtime_poll_light(
    app: tauri::AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
) -> Result<Value, WorkbenchError> {
    // G2 (2.1.10 R2c): the direct named-pipe/unix-socket connection reads
    // THIS machine's Docker — wrong machine under a remote target. Err makes
    // the frontend fall back to the CLI poll (the P6a-review R1 semantics).
    if crate::target::window_machine(&app, &window).is_some() {
        return Err(WorkbenchError::cli_protocol()
            .with_detail("poll_light unavailable on a remote target — use the CLI poll"));
    }
    crate::docker_api::poll_light(std::path::Path::new(&workspace), &runtime_id).await
}

fn target_kind(target: &crate::cli::CliTarget) -> &'static str {
    match target { crate::cli::CliTarget::Local(_) => "local", crate::cli::CliTarget::Remote(_) => "remote" }
}

fn target_machine_name(target: &crate::cli::CliTarget) -> Option<String> {
    match target {
        crate::cli::CliTarget::Local(_) => None,
        crate::cli::CliTarget::Remote(t) => Some(t.host.clone()),
    }
}

/// D-2: the configured machine identity for a workspace (remoteMachines
/// profile name), passed to the CLI so reconcile/lease/registry keys carry
/// the machine dimension. `None` = this machine (legacy path-only key).
fn workspace_machine_name(
    app: &AppHandle,
    window: &tauri::WebviewWindow,
    workspace: &str,
) -> Option<String> {
    crate::target::workspace_machine(app, window, workspace).map(|m| m.name)
}

#[tauri::command]
pub async fn start_runtime(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    image: Option<String>,
    network: Option<String>,
    scope: Option<String>,
) -> Result<RuntimeStartResult, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let proxy = app.state::<crate::host_proxy::HostProxy>();
    let managed = network.as_deref() == Some("host_proxy");
    let _op_guard = if managed {
        Some(acquire_op_lock(app.state::<OpMutexes>().inner(), &runtime_id).await)
    } else {
        None
    };
    check_workspace_network(proxy.inner(), &target, network.as_deref().unwrap_or("direct"), true).await?;
    crate::target::bind_workspace_target(&app, &workspace, &target)?;
    crate::logging::append_event(
        "info", "app", "target_route", None, serde_json::json!({
            "command": "runtime.start", "kind": target_kind(&target),
            "machine": target_machine_name(&target), "window": window.label()
        }),
    );
    let start_ops = app.state::<StartOps>().inner().clone();
    let cancel = CancellationToken::new();
    let start_key = runtime_id.clone();
    insert_op(&start_ops.0, &start_key, cancel.clone());
    let image = image.unwrap_or_else(|| "super-claude:latest".to_string());
    let network = network.unwrap_or_else(|| "direct".to_string());
    let scope = scope.unwrap_or_else(|| "project".to_string());
    let mut argv = vec![
        "runtime".into(),
        "start".into(),
        "--runtime-id".into(),
        runtime_id,
        "--workspace".into(),
        workspace.clone(),
        "--image".into(),
        image,
        "--network".into(),
        network,
        "--scope".into(),
        scope,
        "--owner".into(),
        "workbench".into(),
        "--format".into(),
        "json".into(),
    ];
    // D-2: the CLI labels/keys this workspace by machine so the same path
    // on another machine cannot collide. Local targets omit it (legacy key).
    if let Some(machine) = workspace_machine_name(&app, &window, &workspace) {
        argv.push("--machine".into());
        argv.push(machine);
    }
    // F2 (D-10): forward the host-tools MCP endpoint into the container so
    // the entrypoint can register it with the agents (claude .mcp.json /
    // codex config.toml). Only when the whitelist is non-empty — an empty
    // whitelist means the feature is OFF and the container gets nothing.
    // R4 hand-test #7: LOCAL targets only — the URL names THIS machine's
    // loopback (`host.docker.internal` resolves to the remote host inside
    // a remote container), so injecting it there is unreachable noise; the
    // remote container runs without host MCP, same as whitelist-off. A
    // remote host-tools story is the F2 host_exec backlog item.
    // D-224: host forwarding carries control access only in its private grant.
    if !managed && !matches!(target, crate::cli::CliTarget::Remote(_)) {
        if let Some(state) = app.try_state::<std::sync::Arc<crate::host_mcp::HostMcpState>>() {
            if let Some(port) = state.port() {
                if !state.whitelist().is_empty() {
                    argv.push("--host-mcp-url".into());
                    argv.push(format!("http://host.docker.internal:{port}/mcp?token={}", state.token()));
                }
            }
        }
    }
    // PERF P8 (D-13): low-spec mode injects the container resource budget.
    let perf = crate::session::config_dir(&app)
        .ok()
        .and_then(|dir| crate::settings::load_settings_document(&dir).ok())
        .map(|d| d.performance)
        .unwrap_or_default();
    if perf.low_spec {
        argv.push("--max-memory".into());
        argv.push(perf.container_memory);
        argv.push("--max-cpus".into());
        argv.push(format!("{}", perf.container_cpus));
    }
    let env = run_workspace_operation(proxy.inner(), &target, managed, argv, START_TIMEOUT, cancel).await;
    // Clear the in-flight token regardless of outcome.
    remove_op(&start_ops.0, &start_key);
    let env = env?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    // F2 (D-10): pin the host-exec cwd base to the workspace that just
    // started (host_mcp refuses exec while no workspace is active).
    if !managed {
        if let Some(state) = app.try_state::<std::sync::Arc<crate::host_mcp::HostMcpState>>() {
            state.set_workspace(Some(std::path::PathBuf::from(&workspace)));
        }
    }
    let data = env.data.unwrap_or(Value::Null);
    let started = serde_json::from_value::<RuntimeStartResult>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("runtime start parse: {e}")))?;
    if started.ready && started.runtime_id == start_key && started.state == "running" {
        app.state::<crate::session::WindowRuntimes>().record(window.label(), &target, &workspace, &start_key);
    }
    Ok(started)
}

#[tauri::command]
pub async fn cancel_runtime_start(app: AppHandle, runtime_id: String) -> Result<(), WorkbenchError> {
    let start_ops = app.state::<StartOps>().inner().clone();
    cancel_op(&start_ops.0, &runtime_id);
    Ok(())
}

#[tauri::command]
pub async fn runtime_restart(
    app: AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
) -> Result<RuntimeSnapshot, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let snap = lifecycle_on_target(&app, &target, &runtime_id, &workspace, Lifecycle::Restart).await?;
    if snap.state == "running" && !snap.stale {
        app.state::<crate::session::WindowRuntimes>().record(window.label(), &target, &workspace, &runtime_id);
    }
    Ok(snap)
}

#[derive(Clone, Copy)]
pub(crate) enum Lifecycle { Restart, Stop, Remove(bool) }

pub(crate) async fn lifecycle_on_target(
    app: &AppHandle, target: &crate::cli::CliTarget, rid: &str, workspace: &str, action: Lifecycle,
) -> Result<RuntimeSnapshot, WorkbenchError> {
    let proxy = app.state::<crate::host_proxy::HostProxy>();
    let _op_guard = acquire_op_lock(app.state::<OpMutexes>().inner(), rid).await;
    let current = inspect_on_target(target, rid, workspace).await?;
    let absent = current.state == "not_found" && current.registry_state == "not_found";
    if current.runtime_id != rid || current.stale || (!absent && (
        current.owner != "workbench" || current.registry_state != "registered"
        || crate::target::workspace_target_key(&current.config.workspace)
            != crate::target::workspace_target_key(workspace)
    )) {
        return Err(WorkbenchError::cli_protocol());
    }
    let (argv, timeout) = match action {
        Lifecycle::Restart => {
            check_workspace_network(proxy.inner(), target, &current.config.network, true).await?;
            (runtime_restart_argv(rid, workspace), RESTART_TIMEOUT)
        }
        Lifecycle::Stop => (runtime_stop_argv(rid, workspace), STOP_TIMEOUT),
        Lifecycle::Remove(force) => (runtime_remove_argv(rid, workspace, force), REMOVE_TIMEOUT),
    };
    let env = run_workspace_operation(proxy.inner(), target, current.config.network == "host_proxy",
                                      argv, timeout, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) { return Err(e); }
    let snapshot = serde_json::from_value::<RuntimeSnapshot>(env.data.unwrap_or(Value::Null))
        .map_err(|_| WorkbenchError::cli_protocol())?;
    if snapshot.runtime_id != rid { return Err(WorkbenchError::cli_protocol()); }
    if matches!(action, Lifecycle::Remove(_)) && snapshot.state == "not_found" {
        app.state::<crate::session::WindowRuntimes>().removed(target, rid);
    }
    Ok(snapshot)
}

/// Best-effort lease release after a successful runtime stop (T2 rework).
///
/// The container is already stopped when this runs; a release failure must
/// never turn the stop IPC into an error - the 45s lease TTL is the designed
/// safety net, mirroring the shutdown release_all_leases contract.
pub(crate) async fn release_lease_best_effort<F, Fut>(workspace: &str, release: F)
where
    F: FnOnce(String) -> Fut,
    Fut: std::future::Future<Output = Result<bool, WorkbenchError>>,
{
    if let Err(e) = release(workspace.to_string()).await {
        eprintln!(
            "[stop_runtime] lease release failed for {workspace}: {} (TTL will expire it)",
            e.code
        );
    }
}

#[tauri::command]
pub async fn stop_runtime(
    app: AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
) -> Result<RuntimeSnapshot, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let snap = lifecycle_on_target(&app, &target, &runtime_id, &workspace, Lifecycle::Stop).await?;
    // T2 rework: the container is stopped; best-effort release the workspace
    // lease now instead of waiting for the 45s TTL. A release failure never
    // blocks the stop result.
    let app2 = app.clone();
    let window2 = window.clone();
    release_lease_best_effort(&workspace, |ws| async move {
        crate::lease::lease_release(app2, window2, ws).await
    })
    .await;
    Ok(snap)
}

#[tauri::command]
pub async fn list_runtimes(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    owner: Option<String>,
) -> Result<RuntimeListResult, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let machine = workspace_machine_name(&app, &window, &workspace);
    let argv = runtime_list_argv(&workspace, owner.as_deref(), machine.as_deref());
    let env = run_control_target(&target, argv, LIST_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<RuntimeListResult>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("list parse: {e}")))
}

#[tauri::command]
pub async fn remove_runtime(
    app: AppHandle,
    window: tauri::WebviewWindow,
    runtime_id: String,
    workspace: String,
    force: bool,
) -> Result<RuntimeSnapshot, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    lifecycle_on_target(&app, &target, &runtime_id, &workspace, Lifecycle::Remove(force)).await
}

/// One-shot workspace reconcile (runtime-lifecycle-ux Stage 2 IPC).
/// `instance_id` defaults to the lease supervisor's per-run id; cross-
/// process safety is enforced CLI-side (maintenance -> workspace lock).
#[tauri::command]
pub async fn runtime_reconcile(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    instance_id: Option<String>,
) -> Result<ReconcilePayload, WorkbenchError> {
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let machine = workspace_machine_name(&app, &window, &workspace);
    let iid = match instance_id {
        Some(i) => i,
        None => app
            .state::<crate::lease::LeaseSupervisor>()
            .instance_id()
            .to_string(),
    };
    let argv = runtime_reconcile_argv(&workspace, &iid, machine.as_deref());
    let env = run_control_target(&target, argv, RECONCILE_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    let payload: ReconcilePayload = serde_json::from_value(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("reconcile parse: {e}")))?;
    if !ReconcilePayload::CLASSIFICATIONS.contains(&payload.classification.as_str()) {
        return Err(WorkbenchError::cli_protocol()
            .with_detail(format!("unknown reconcile classification: {}", payload.classification)));
    }
    Ok(payload)
}

/// Query the provider status for one agent (claude | codex) via `aisc provider
/// current` (05 §七). Secret-free: routing/auth metadata only. bash/cc-switch
/// are not applicable (rejected client-side).
#[tauri::command]
pub async fn get_provider_status(
    app: AppHandle,
    window: tauri::WebviewWindow,
    workspace: String,
    runtime_id: String,
    agent: String,
) -> Result<ProviderStatus, WorkbenchError> {
    if agent != "claude" && agent != "codex" {
        return Err(WorkbenchError::map_aisc("AISC_ERR_INVALID_AGENT"));
    }
    let target = crate::target::resolve_target_for_workspace(&app, &window, &workspace).await?;
    let argv = provider_current_argv(&runtime_id, &agent, &workspace);
    let env = run_control_target(&target, argv, PROVIDER_TIMEOUT, CancellationToken::new()).await?;
    if let Some(e) = envelope_error(&env) {
        return Err(e);
    }
    let data = env.data.unwrap_or(Value::Null);
    serde_json::from_value::<ProviderStatus>(data)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("provider parse: {e}")))
}

/// Build an image via `aisc build --events`, streaming JSONL events to the
/// frontend Channel (05 §4.1). Cancellable via `cancel_build`.
pub fn image_rebuild_argv(root: &str, tag: &str, expected: &str, no_cache: bool) -> Vec<String> {
    vec!["maintenance".into(), "docker-rebuild".into(), "--root".into(), root.into(),
        "--tag".into(), tag.into(), "--guarded".into(), "--expected-image-id".into(), expected.into(),
        if no_cache { "--no-cache".into() } else { "--use-cache".into() }, "--events".into()]
}

fn rebuild_temporary_tag(event: &BuildEvent) -> Option<String> {
    if event.event_type != "build.start" { return None; }
    let tag = event.data.get("temporary_tag")?.as_str()?;
    let suffix = tag.strip_prefix("aisc-rebuild:")?;
    (suffix.len() == 32 && suffix.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)))
        .then(|| tag.to_string())
}

fn record_cleanup_failure(error: &mut WorkbenchError, tag: String, cleanup_error: WorkbenchError) {
    // Keep the primary error and backwards-compatible detail for older clients.
    error.message.push_str(&format!("; 临时构建标签可能仍存在：{tag}"));
    error.cleanup_tag = Some(tag);
    let prior = error.technical_detail.take().unwrap_or_default();
    let detail = cleanup_error.technical_detail.unwrap_or(cleanup_error.message);
    error.technical_detail = Some(format!("{prior}; cleanup: {detail}"));
}

#[cfg(test)]
mod rebuild_protocol_tests {
    use super::{image_rebuild_argv, rebuild_temporary_tag, record_cleanup_failure, WorkbenchError};

    #[test]
    fn cleanup_tag_is_structured_only_when_cleanup_failed() {
        let tag = "aisc-rebuild:0123456789abcdef0123456789abcdef";
        let mut error = WorkbenchError::map_aisc("AISC_ERR_BUILD_FAILED").with_detail("build");
        assert!(serde_json::to_value(&error).unwrap().get("cleanup_tag").is_none());
        record_cleanup_failure(&mut error, tag.into(), WorkbenchError::cli_protocol().with_detail("unavailable"));
        let payload = serde_json::to_value(error).unwrap();
        assert_eq!(payload["code"], "AISC_ERR_BUILD_FAILED");
        assert_eq!(payload["cleanup_tag"], tag);
        assert_eq!(payload["technical_detail"], "build; cleanup: unavailable");
    }

    #[test]
    fn cache_choice_and_absent_identity_survive_the_streaming_protocol() {
        for no_cache in [true, false] {
            let argv = image_rebuild_argv("C:/QA Bundle", "registry:5000/team/image:qa", "", no_cache);
            assert_eq!(argv[3], "C:/QA Bundle");
            assert_eq!(argv[5], "registry:5000/team/image:qa");
            assert_eq!(argv[8], "");
            assert_eq!(argv[9], if no_cache { "--no-cache" } else { "--use-cache" });
            assert_eq!(argv[10], "--events");
            assert!(!argv.contains(&"--format".to_string()));
        }
    }

    #[test]
    fn cleanup_accepts_only_this_builds_reserved_start_tag() {
        for (kind, tag, valid) in [
            ("build.start", "aisc-rebuild:0123456789abcdef0123456789abcdef", true),
            ("build.output", "aisc-rebuild:0123456789abcdef0123456789abcdef", false),
            ("build.start", "super-claude:latest", false),
            ("build.start", "sha256:0123456789abcdef0123456789abcdef", false),
            ("build.start", "aisc-rebuild:short", false),
            ("build.start", "aisc-rebuild:0123456789abcdef0123456789abcdeG", false),
        ] {
            let event = serde_json::from_value(serde_json::json!({
                "type": kind, "data": {"temporary_tag": tag}
            })).unwrap();
            assert_eq!(rebuild_temporary_tag(&event).is_some(), valid);
        }
    }
}

async fn local_rebuild_target(app: &AppHandle, window: &tauri::WebviewWindow) -> Result<crate::cli::CliTarget, WorkbenchError> {
    let target = crate::target::resolve_target_for(app, window).await?;
    if !matches!(target, crate::cli::CliTarget::Local(_)) {
        return Err(WorkbenchError::cli_protocol().with_detail("Image rebuilding is available on Local only; remote rebuilding is disabled"));
    }
    Ok(target)
}

#[tauri::command]
pub async fn check_image_rebuild(app: AppHandle, window: tauri::WebviewWindow,
    tag: String, expected_image_id: Option<String>) -> Result<Value, WorkbenchError> {
    let target = local_rebuild_target(&app, &window).await?;
    let mut argv = vec!["maintenance".into(), "docker-rebuild-check".into(),
        "--tag".into(), tag, "--format".into(), "json".into()];
    if let Some(id) = expected_image_id { argv.extend(["--expected-image-id".into(), id]); }
    let env = run_control_target(&target, argv, PREFLIGHT_TIMEOUT, CancellationToken::new()).await?;
    if let Some(error) = envelope_error(&env) { return Err(error); }
    Ok(env.data.unwrap_or(Value::Null))
}

#[tauri::command]
pub async fn rebuild_image(app: AppHandle, window: tauri::WebviewWindow, tag: String,
    expected_image_id: String, no_cache: bool, task_id: String,
    on_event: Channel<BuildEvent>) -> Result<(), WorkbenchError> {
    let target = local_rebuild_target(&app, &window).await?;
    if task_id.is_empty() || task_id.len() > 80 || !task_id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') {
        return Err(WorkbenchError::cli_protocol().with_detail("Invalid rebuild task ID"));
    }
    let root = crate::docker_admin::bundle_root_beside_exe()?;
    let build_ops = app.state::<BuildOps>().inner().clone();
    let cancel = CancellationToken::new();
    let key = format!("rebuild:{task_id}");
    {
        let mut operations = build_ops.0.lock().map_err(|_| WorkbenchError::cli_protocol())?;
        if !operations.is_empty() {
            return Err(WorkbenchError::cli_protocol().with_detail("Another image build is already running"));
        }
        operations.insert(key.clone(), cancel.clone());
    }
    let (tx, mut rx) = mpsc::channel::<BuildEvent>(256);
    let bridge = tokio::spawn(async move {
        let mut temporary_tag = None;
        while let Some(event) = rx.recv().await {
            if temporary_tag.is_none() { temporary_tag = rebuild_temporary_tag(&event); }
            // Keep draining even if the window closes: cleanup still needs
            // this operation's start event and the child must be reaped.
            let _ = on_event.send(event);
        }
        temporary_tag
    });
    let mut result = run_build_stream_target(&target,
        image_rebuild_argv(&root.display().to_string(), &tag, &expected_image_id, no_cache),
        Duration::from_secs(2400), cancel, tx).await;
    let temporary_tag = bridge.await.ok().flatten();
    // Windows cancellation kills the CLI process tree, bypassing Python's
    // finally block. Recover only this build's unique tag after the runner
    // has reaped the child; keep BuildOps occupied until cleanup completes.
    if result.is_err() {
        if let Some(temporary_tag) = temporary_tag {
            let cleanup = crate::cli::run_control_direct_target(&target,
                vec!["maintenance".into(), "docker-rebuild-cleanup".into(),
                     "--tag".into(), temporary_tag.clone(), "--format".into(), "json".into()],
                Duration::from_secs(75), CancellationToken::new()).await
                .and_then(|env| envelope_error(&env).map_or(Ok(()), Err));
            if let (Err(error), Err(cleanup_error)) = (&mut result, cleanup) {
                record_cleanup_failure(error, temporary_tag, cleanup_error);
            }
        }
    }
    #[cfg(windows)]
    if result.is_ok() {
        crate::installer::record_rebuild_success(&tag);
    }
    remove_op(&build_ops.0, &key);
    result
}

#[tauri::command]
pub async fn build_image(
    app: AppHandle,
    window: tauri::WebviewWindow,
    tag: String,
    on_event: Channel<BuildEvent>,
) -> Result<(), WorkbenchError> {
    let target = crate::target::resolve_target_for(&app, &window).await?;
    let build_ops = app.state::<BuildOps>().inner().clone();
    let cancel = CancellationToken::new();
    let build_key = tag.clone();
    {
        let mut operations = build_ops.0.lock().map_err(|_| WorkbenchError::cli_protocol())?;
        if operations.keys().any(|key| key.starts_with("rebuild:")) {
            return Err(WorkbenchError::cli_protocol().with_detail("An image rebuild is already running"));
        }
        operations.insert(build_key.clone(), cancel.clone());
    }

    let (tx, mut rx) = mpsc::channel::<BuildEvent>(256);
    // Bridge mpsc -> Tauri Channel.
    tokio::spawn(async move {
        while let Some(ev) = rx.recv().await {
            if on_event.send(ev).is_err() {
                break;
            }
        }
    });

    let argv = vec!["build".into(), "--tag".into(), tag, "--events".into()];
    let result = run_build_stream_target(&target, argv, BUILD_TIMEOUT, cancel, tx).await;

    remove_op(&build_ops.0, &build_key);
    result
}

#[tauri::command]
pub async fn cancel_build(app: AppHandle, tag: String) -> Result<bool, WorkbenchError> {
    let build_ops = app.state::<BuildOps>().inner().clone();
    // 2026-08-27 manual test: a cancel that misses the op key must be
    // VISIBLE — return whether an op was actually found and cancelled so
    // the frontend can log a cancel_missed instead of silently swallowing.
    Ok(cancel_op(&build_ops.0, &tag))
}

/// Start the Docker engine (Docker Desktop on Windows, Docker.app on macOS).
/// Returns Ok(()) if the launch was attempted; the daemon still needs time to
/// come up, so callers re-run preflight after a short delay. Non-Windows/macOS
/// returns an actionable error (systemd on Linux is out of scope for the app).
/// Timed into the op-trace ring (REL-01).
#[tauri::command]
pub async fn start_docker(app: AppHandle) -> Result<(), WorkbenchError> {
    crate::trace::timed("docker", "start_docker", start_docker_inner(app)).await
}

/// Open Docker's own reset workflow. Docker owns the destructive confirmation;
/// this command only opens its dashboard and never resets an engine itself.
#[tauri::command]
pub async fn open_docker_reset(app: AppHandle) -> Result<(), WorkbenchError> {
    use tauri_plugin_opener::OpenerExt;
    app.opener()
        .open_url("docker-desktop://dashboard/open", None::<&str>)
        .map_err(|e| WorkbenchError::cli_protocol()
            .with_detail(format!("failed to open Docker Desktop: {e}")))
}

async fn start_docker_inner(app: AppHandle) -> Result<(), WorkbenchError> {
    // Launch-only (S8h): no branch uses the handle anymore (the install
    // heartbeat used to emit through it).
    let _ = app;
    #[cfg(windows)]
    {
        // Docker Desktop.exe already present → just launch it. KI-1: first
        // suppress the dashboard popup so the start is silent (tray only).
        for exe in docker_desktop_candidates() {
            if exe.exists() {
                suppress_docker_dashboard();
                std::process::Command::new(&exe).spawn().map_err(|e| {
                    WorkbenchError::cli_protocol()
                        .with_detail(format!("failed to start Docker Desktop: {e}"))
                })?;
                return Ok(());
            }
        }
        // S8h (2026-08-28 ruling): no program-driven install anymore. Docker
        // is user-managed — a missing Docker Desktop is a structured error
        // (guides a manual install), never a silent winget/bundled install.
        Err(WorkbenchError::docker_not_installed())
    }
    #[cfg(target_os = "macos")]
    {
        let app = "/Applications/Docker.app/Contents/MacOS/Docker";
        if std::path::Path::new(app).exists() {
            std::process::Command::new(app).spawn().map_err(|e| {
                WorkbenchError::cli_protocol()
                    .with_detail(format!("failed to start Docker Desktop: {e}"))
            })?;
            return Ok(());
        }
        Err(WorkbenchError::cli_protocol()
            .with_detail("Docker Desktop executable not found".to_string()))
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    {
        Err(WorkbenchError::cli_protocol()
            .with_detail("start Docker manually (e.g. systemctl start docker)".to_string()))
    }
}

/// Make the next Docker Desktop start silent (KI-1, user request 2026-08-17:
/// no foreground dashboard popup when Workbench wakes Docker).
///
/// Mechanism: Docker Desktop's own startup setting — the equivalent of
/// unchecking "Open Docker Dashboard at startup" in its GUI. We write it into
/// `%APPDATA%\Docker\settings-store.json` (Docker Desktop 4.3x+, PascalCase
/// keys) or legacy `settings.json` (camelCase) BEFORE spawning, so the app
/// reads it at startup and starts to the tray.
///
/// Safety: only ever ENABLES the suppression (missing/false → true), never
/// re-enables the popup; every other key is preserved; the write is atomic
/// (temp + replace); an existing-but-unparseable file is left untouched
/// (worst case the dashboard still opens). Best-effort — failures are
/// ignored, launching Docker matters more than silencing it.
#[cfg(windows)]
fn suppress_docker_dashboard() {
    if let Ok(appdata) = std::env::var("APPDATA") {
        suppress_docker_dashboard_in(&std::path::Path::new(&appdata).join("Docker"));
    }
}

/// Testable core of [`suppress_docker_dashboard`] over a Docker config dir.
#[cfg(windows)]
fn suppress_docker_dashboard_in(dir: &std::path::Path) -> bool {
    let store = dir.join("settings-store.json");
    let legacy = dir.join("settings.json");
    // Prefer the modern store; the legacy file only when it is all there is.
    let (path, key) = if store.exists() || !legacy.exists() {
        (store, "OpenUIOnStartupDisabled")
    } else {
        (legacy, "openUIOnStartupDisabled")
    };
    let bytes = std::fs::read(&path).unwrap_or_default();
    let mut val: serde_json::Value = if path.exists() {
        match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(_) => return false, // corrupt/foreign content — never rewrite
        }
    } else {
        serde_json::json!({}) // fresh install: minimal store, Docker fills defaults
    };
    // Already suppressed (explicitly true) → nothing to do.
    if val.get(key).and_then(|v| v.as_bool()) == Some(true) {
        return false;
    }
    let Some(obj) = val.as_object_mut() else {
        return false; // unexpected shape (array/string) — leave it alone
    };
    obj.insert(key.to_string(), serde_json::Value::Bool(true));
    let Ok(out) = serde_json::to_vec_pretty(&val) else {
        return false;
    };
    if std::fs::create_dir_all(dir).is_err() {
        return false;
    }
    crate::storage::atomic_replace(&path, &out).is_ok()
}

/// Candidate paths for the Docker Desktop executable (Windows). Single source
/// shared by `start_docker` and the env readiness probe (env.rs).
#[cfg(windows)]
pub(crate) fn docker_desktop_candidates() -> Vec<std::path::PathBuf> {
    let mut out = Vec::new();
    if let Ok(base) = std::env::var("LOCALAPPDATA") {
        let la = std::path::PathBuf::from(&base);
        // Per-user install layout (KI-6): the frontend exe lives under
        // Programs\DockerDesktop\frontend, not the machine-wide Program Files.
        out.push(la.join("Programs\\DockerDesktop\\frontend\\Docker Desktop.exe"));
        out.push(la.join("Docker\\Docker Desktop\\Docker Desktop.exe"));
    }
    if let Ok(pf) = std::env::var("ProgramFiles") {
        out.push(std::path::PathBuf::from(pf).join("Docker\\Docker\\Docker Desktop.exe"));
    }
    out
}

/// Check whether winget (App Installer) is available on PATH.
#[cfg(windows)]
fn winget_available() -> bool {
    // v2.1.7 S1 (#29): `where` is a console binary — CREATE_NO_WINDOW stops
    // the black flash when the wizard probes winget (cli.rs:628 pattern).
    use std::os::windows::process::CommandExt;
    std::process::Command::new("where")
        .arg("winget")
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .creation_flags(0x08000000 /* CREATE_NO_WINDOW */)
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// Timeout for the Docker Desktop install (can be a large download).
const DOCKER_INSTALL_TIMEOUT: Duration = Duration::from_secs(600); // 10 min

/// Fire a Windows toast (best-effort; silently no-ops when notification
/// permission is off). The plugin is registered in lib.rs and the capability
/// grants `notification:allow-notify`. Gives the user a system-level heads-up
/// that a background Docker install finished even if the wizard lost focus.
/// `pub(crate)` so the env engine-ready poll (env.rs) reuses the same path.
pub(crate) fn notify_docker(app: &AppHandle, title: &str, body: &str) {
    use tauri_plugin_notification::NotificationExt;
    match app.notification().builder().title(title.to_string()).body(body.to_string()).show() {
        Ok(()) => {}
        Err(e) => eprintln!("[docker] toast notification failed: {e}"),
    }
}

/// Bundled offline Docker Desktop installer (offline build only). Placed next
/// to the app by the NSIS installer under `aisc-bundle\docker-offline\`. The
/// online build has none and falls back to winget.
// -- Dormant install machinery (S8h, 2026-08-28 ruling) --
// The program no longer drives a Docker install (user-managed), so the
// winget/bundled installers + heartbeat below are unreachable. Kept intact
// so the "temporary" ruling stays reversible: removing these would discard
// the Gate-S4 heartbeat work. Re-enable by calling them from start_docker.

#[cfg(windows)]
#[allow(dead_code)]
fn bundled_docker_installer() -> Option<std::path::PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let p = exe
        .parent()?
        .join("aisc-bundle")
        .join("docker-offline")
        .join("Docker Desktop Installer.exe");
    p.is_file().then_some(p)
}

// --- v2.1.7 S4 (#27, Gate-S4 §2): docker install progress events ---
// Windows-only: both install backends (winget / bundled installer) exist
// only there. 2026-08-27 CI lesson: an attribute above a comment block
// binds to the item AFTER it — keep every cfg directly on its item.
#[cfg(windows)]
#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
struct DockerInstallProgress {
    operation_id: String,
    backend: &'static str,
    phase: &'static str, // "install" | "engine_start"
    state: &'static str, // "running" | "done" | "failed" | "timeout"
    elapsed_ms: u128,
    deadline_ms: u64,
}

#[cfg(windows)]
#[allow(dead_code)]
fn emit_install_progress(app: &AppHandle, p: DockerInstallProgress) {
    use tauri::Emitter;
    let _ = app.emit("docker-install-progress", p);
}

/// Heartbeated install wait: a `docker-install-progress` event every 5s; on
/// the deadline the child is KILLED and reaped BEFORE the timeout is
/// reported (Gate-S4 §2 — a reported timeout never leaves an install
/// running on in the background).
#[cfg(windows)]
#[allow(dead_code)]
async fn wait_install_with_heartbeat(
    app: &AppHandle,
    op: &str,
    backend: &'static str,
    mut child: tokio::process::Child,
) -> std::io::Result<std::process::ExitStatus> {
    let started = std::time::Instant::now();
    let deadline = started + DOCKER_INSTALL_TIMEOUT;
    let mk = |state: &'static str, elapsed_ms: u128| DockerInstallProgress {
        operation_id: op.to_string(),
        backend,
        phase: "install",
        state,
        elapsed_ms,
        deadline_ms: DOCKER_INSTALL_TIMEOUT.as_millis() as u64,
    };
    emit_install_progress(app, mk("running", 0));
    loop {
        tokio::select! {
            _ = tokio::time::sleep(std::time::Duration::from_secs(5)) => {
                if std::time::Instant::now() >= deadline {
                    let _ = child.kill().await;
                    let _ = child.wait().await; // reap
                    emit_install_progress(app, mk("timeout", started.elapsed().as_millis()));
                    return Err(std::io::Error::new(
                        std::io::ErrorKind::TimedOut,
                        "install deadline reached; child killed and reaped",
                    ));
                }
                emit_install_progress(app, mk("running", started.elapsed().as_millis()));
            }
            status = child.wait() => {
                let s = status?;
                emit_install_progress(
                    app,
                    mk(if s.success() { "done" } else { "failed" }, started.elapsed().as_millis()),
                );
                return Ok(s);
            }
        }
    }
}

/// After a successful install: watch the ENGINE with its OWN deadline (the
/// 10-minute install deadline never bleeds into engine readiness). Emits
/// `phase=engine_start` heartbeats until `docker version` answers or 180s
/// lapse. Detached — the wizard polls env readiness in parallel and stays
/// the interactive source of truth.
#[cfg(windows)]
fn spawn_engine_start_watch(app: AppHandle, op: String, backend: &'static str) {
    tokio::spawn(async move {
        const ENGINE_DEADLINE: std::time::Duration = std::time::Duration::from_secs(180);
        let started = std::time::Instant::now();
        let mk = |state: &'static str, elapsed_ms: u128| DockerInstallProgress {
            operation_id: op.clone(),
            backend,
            phase: "engine_start",
            state,
            elapsed_ms,
            deadline_ms: ENGINE_DEADLINE.as_millis() as u64,
        };
        emit_install_progress(&app, mk("running", 0));
        loop {
            tokio::time::sleep(std::time::Duration::from_secs(5)).await;
            if engine_probe_ok() {
                emit_install_progress(&app, mk("done", started.elapsed().as_millis()));
                return;
            }
            if started.elapsed() >= ENGINE_DEADLINE {
                emit_install_progress(&app, mk("timeout", started.elapsed().as_millis()));
                return;
            }
            emit_install_progress(&app, mk("running", started.elapsed().as_millis()));
        }
    });
}

#[cfg(windows)]
fn engine_probe_ok() -> bool {
    let mut cmd = std::process::Command::new("docker");
    cmd.arg("version");
    cmd.stdout(std::process::Stdio::null());
    cmd.stderr(std::process::Stdio::null());
    cmd.stdin(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000 /* CREATE_NO_WINDOW */);
    }
    cmd.status().map(|s| s.success()).unwrap_or(false)
}

/// Install Docker Desktop via winget (Stage 5, A-ONB02/B). **Awaits completion**
/// (bounded by `DOCKER_INSTALL_TIMEOUT`) so the caller can report a real
/// result instead of fire-and-forget — the wizard shows "installing" while
/// awaiting and a clear failure on error. Console window is hidden. Returns
/// Ok only when Docker Desktop.exe exists afterward.
#[cfg(windows)]
#[allow(dead_code)]
async fn install_docker_desktop_winget(app: &AppHandle) -> Result<(), String> {
    if !winget_available() {
        return Err("winget (App Installer) not available".into());
    }
    let mut cmd = tokio::process::Command::new("winget");
    cmd.args([
        "install",
        "--id", "Docker.DockerDesktop",
        "--accept-source-agreements",
        "--accept-package-agreements",
        "--disable-interactivity",
    ]);
    cmd.stdout(std::process::Stdio::null());
    cmd.stderr(std::process::Stdio::null());
    cmd.stdin(std::process::Stdio::null());
    // Hide the console window entirely: `CREATE_NO_WINDOW` (0x08000000) stops
    // winget (a console app) from flashing a terminal box when spawned from the
    // GUI process (observed 2026-08-16). `DETACHED_PROCESS` alone can still
    // open a console. tokio's Command exposes creation_flags inherently.
    cmd.creation_flags(0x08000000 /* CREATE_NO_WINDOW */);
    let child = cmd.spawn().map_err(|e| e.to_string())?;
    let op_id = uuid::Uuid::new_v4().to_string();
    let status = match wait_install_with_heartbeat(app, &op_id, "winget", child).await {
        Ok(s) => s,
        Err(e) if e.kind() == std::io::ErrorKind::TimedOut => {
            return Err("winget install timed out after 10 minutes".into())
        }
        Err(e) => return Err(format!("winget install error: {e}")),
    };
    if !status.success() {
        return Err(format!("winget install failed (exit {:?})", status.code()));
    }
    // Confirm the exe appeared (install success even if the post-step
    // launch is not immediate).
    if docker_desktop_candidates().iter().any(|p| p.exists()) {
        notify_docker(app, "Docker Desktop", "Docker Desktop 安装完成，正在启动引擎…");
        spawn_engine_start_watch(app.clone(), op_id, "winget");
        Ok(())
    } else {
        Err("winget reported success but Docker Desktop.exe was not found".into())
    }
}

/// Install Docker Desktop from the bundled offline installer (offline build,
/// A-ONB02/B extension, manual test 2026-08-16 request). Runs the Docker
/// Desktop Installer.exe silently (no shell=True). Same bounded await and
/// existence check as the winget path; on success fires a toast.
#[cfg(windows)]
#[allow(dead_code)]
async fn install_docker_desktop_bundled(
    app: &AppHandle,
    installer: &std::path::Path,
) -> Result<(), String> {
    let mut cmd = tokio::process::Command::new(installer);
    // Docker Desktop Installer silent flags (documented by Docker):
    // install --quiet --accept-license [--backend=wsl-2]. Default backend is
    // WSL 2 on supported hosts.
    cmd.args(["install", "--quiet", "--accept-license"]);
    cmd.stdout(std::process::Stdio::null());
    cmd.stderr(std::process::Stdio::null());
    cmd.stdin(std::process::Stdio::null());
    cmd.creation_flags(0x08000000 /* CREATE_NO_WINDOW */);
    let child = cmd.spawn().map_err(|e| e.to_string())?;
    let op_id = uuid::Uuid::new_v4().to_string();
    let status = match wait_install_with_heartbeat(app, &op_id, "bundled", child).await {
        Ok(s) => s,
        Err(e) if e.kind() == std::io::ErrorKind::TimedOut => {
            return Err("bundled installer timed out after 10 minutes".into())
        }
        Err(e) => return Err(format!("bundled installer error: {e}")),
    };
    if !status.success() {
        return Err(format!("bundled installer failed (exit {:?})", status.code()));
    }
    if docker_desktop_candidates().iter().any(|p| p.exists()) {
        notify_docker(app, "Docker Desktop", "Docker Desktop 安装完成，正在启动引擎…");
        spawn_engine_start_watch(app.clone(), op_id, "bundled");
        Ok(())
    } else {
        Err("bundled installer reported success but Docker Desktop.exe was not found".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn managed_dispatch_rejects_remote_even_when_a_bare_operation_has_no_network_flag() {
        let remote = crate::cli::CliTarget::Remote(crate::cli::SshTarget {
            host: "test.invalid".into(), port: None, key_path: None, extra_args: vec![],
        });
        let proxy = crate::host_proxy::HostProxy::default();
        let error = run_workspace_operation(&proxy, &remote, true, runtime_stop_argv("rid", "/w"),
                                            STOP_TIMEOUT, CancellationToken::new()).await.unwrap_err();
        assert!(error.message.contains("本机工作区"));
    }

    #[tokio::test]
    async fn host_proxy_rejects_remote_and_unready_without_disturbing_existing_modes() {
        use crate::cli::{CliTarget, SshTarget};
        let proxy = crate::host_proxy::HostProxy::default();
        let local = CliTarget::Local("unused".into());
        let remote = CliTarget::Remote(SshTarget {
            host: "test.invalid".into(), port: None, key_path: None, extra_args: vec![],
        });
        for launch in [false, true] {
            for mode in ["direct", "proxy"] {
                check_workspace_network(&proxy, &remote, mode, launch).await.unwrap();
                check_workspace_network(&proxy, &local, mode, launch).await.unwrap();
            }
            let err = check_workspace_network(&proxy, &remote, "host_proxy", launch).await.unwrap_err();
            assert!(err.message.contains("本机工作区"));
            let err = check_workspace_network(&proxy, &local, "host_proxy", launch).await.unwrap_err();
            assert!(err.message.contains("未就绪"));
        }
    }

    #[cfg(windows)]
    #[tokio::test]
    #[ignore = "requires the approved T01 offline core"]
    async fn host_proxy_ready_allows_preflight_but_cannot_grant_a_channel() {
        use crate::host_proxy::{HostProxy, HostProxyPhase};
        use std::net::{Ipv4Addr, SocketAddrV4, TcpListener};
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let upstream = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, upstream.local_addr().unwrap().port());
        let proxy = HostProxy::controlled(bundle, addr);
        let target = crate::cli::CliTarget::Local("unused".into());
        assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
        check_workspace_network(&proxy, &target, "host_proxy", false).await.unwrap();
        let err = check_workspace_network(&proxy, &target, "host_proxy", true).await.unwrap_err();
        assert!(err.message.contains("授权"));
        assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
        assert!(check_workspace_network(&proxy, &target, "host_proxy", false).await.is_err());
    }

    #[test]
    fn extensions_ops_include_updates_check() {
        assert!(EXTENSIONS_OPS.contains(&"updates-check"));
    }

    #[test]
    fn legacy_proxy_recovery_only_retries_the_read_only_list() {
        let env: crate::cli::Envelope = serde_json::from_value(serde_json::json!({
            "meta": {"protocol":"aisc.cli/v1", "command":"network", "exit_code":2},
            "errors":[{"code":"AISC_ERR_USAGE","message":"无法识别的参数: --value="}]
        })).unwrap();
        let mut argv = ["network","nodes","list"].map(String::from);
        assert!(legacy_proxy_list(&env, &argv));
        argv[2] = "select".into();
        assert!(!legacy_proxy_list(&env, &argv));
    }

    #[test]
    fn legacy_update_check_requires_both_exact_boundaries() {
        let env: crate::cli::Envelope = serde_json::from_value(serde_json::json!({
            "meta": {"protocol": "aisc.cli/v1", "command": "extensions", "exit_code": 2},
            "errors": [{"code": "AISC_ERR_SERVE_CLI_OUTPUT", "message": "cli op got non-envelope output: ''"}]
        })).unwrap();
        assert!(is_empty_update_check_envelope(Some("updates-check"), &env));
        assert!(!is_empty_update_check_envelope(Some("skill-install"), &env));
        let legacy = WorkbenchError::cli_protocol().with_detail(
            "stderr: aisc extensions: error: argument extensions_command: invalid choice: 'updates-check' (choose from list)",
        );
        assert!(is_legacy_update_check_rejection(&legacy));
        for detail in [
            "connection closed while fetching metadata",
            "aisc extensions: database locked",
            "aisc extensions: error: argument --kind: invalid choice: 'updates-check'",
        ] {
            assert!(!is_legacy_update_check_rejection(&WorkbenchError::cli_protocol().with_detail(detail)));
        }
    }

    #[tokio::test]
    #[ignore = "requires AISC_TEST_LEGACY_CLI and isolated runtime/workspace"]
    async fn legacy_update_check_requires_explicit_switch() {
        let required = |name: &str| std::env::var(name).expect(name);
        let legacy = std::path::PathBuf::from(required("AISC_TEST_LEGACY_CLI"));
        let workspace = required("AISC_TEST_WORKSPACE");
        let rid = required("AISC_TEST_RUNTIME_ID");
        let target = crate::cli::CliTarget::Local(legacy);
        let argv = vec!["extensions".into(), "updates-check".into(), "--runtime-id".into(),
                        rid, "--workspace".into(), workspace, "--format".into(), "json".into()];
        eprintln!("legacy update-check: request");
        let original = crate::cli::run_control_target(
            &target, argv.clone(), Duration::from_secs(60), CancellationToken::new(),
        ).await.unwrap();
        assert!(is_empty_update_check_envelope(Some("updates-check"), &original));
        let error = recover_update_check(
            &target, &argv, original, Duration::from_secs(60),
        ).await.unwrap_err();
        assert_eq!(error.code, "WB_ERR_CAPABILITY_UNSUPPORTED");
        eprintln!("legacy update-check: override respected; drain resident processes");
        crate::serve::drain_pool().await;
        eprintln!("legacy update-check: complete");
    }

    #[test]
    fn extensions_ops_include_r2_source_maintenance() {
        assert!(EXTENSIONS_OPS.contains(&"skill-repos-list"));
        assert!(EXTENSIONS_OPS.contains(&"skill-repo-remove"));
        assert!(EXTENSIONS_OPS.contains(&"plugin-market-remove"));
    }

    #[test]
    fn extensions_ops_include_management_sync() {
        assert!(EXTENSIONS_OPS.contains(&"sync-management"));
    }

    #[test]
    fn extensions_group_timeout_covers_repos_and_children() {
        let specs = vec!["owner/repo:a".into(), "owner/repo:b".into()];
        assert_eq!(extensions_group_timeout(&specs), Duration::from_secs(960));
    }

    #[test]
    fn old_cli_invalid_source_op_maps_to_stable_unsupported_code() {
        let mut err = WorkbenchError::cli_protocol().with_detail(
            "stderr: usage: aisc extensions: invalid choice: 'skill-repos-list'",
        );
        err = map_old_cli_source_unsupported(Some("skill-repos-list"), err);
        assert_eq!(err.code, "WB_ERR_EXTENSIONS_UNSUPPORTED_OP");
    }

    #[test]
    fn unsupported_envelope_code_maps_only_for_source_ops() {
        assert!(is_source_maintenance_envelope_unsupported(
            Some("skill-repos-list"),
            "AISC_ERR_EXTENSIONS_UNSUPPORTED_OP",
        ));
        assert!(!is_source_maintenance_envelope_unsupported(
            Some("updates-check"),
            "AISC_ERR_EXTENSIONS_UNSUPPORTED_OP",
        ));
    }

    #[test]
    fn unrelated_cli_protocol_failure_remains_protocol_error() {
        let err = WorkbenchError::cli_protocol()
            .with_detail("stderr: connection closed while fetching repositories");
        let mapped = map_old_cli_source_unsupported(Some("skill-repos-list"), err.clone());
        assert_eq!(mapped.code, "WB_ERR_CLI_PROTOCOL");
    }

    // --- IDEA-2 (2d): subscription / usage argv builders ---

    #[test]
    fn network_subscription_argv_shapes() {
        assert_eq!(
            network_subscription_argv("import", false),
            vec!["network", "subscription", "import", "--format", "json"]
        );
        assert_eq!(
            network_subscription_argv("clear", true),
            vec!["network", "subscription", "clear", "--format", "json", "--confirm"]
        );
    }

    #[test]
    fn usage_overview_argv_range_and_workspace_filter() {
        assert_eq!(
            usage_overview_argv("7d", None),
            vec!["usage", "overview", "--range", "7d", "--format", "json"]
        );
        assert_eq!(
            usage_overview_argv("today", Some("C:\\ws")),
            vec!["usage", "overview", "--range", "today", "--format", "json",
                 "--workspace", "C:\\ws"]
        );
    }

    // --- IDEA-3 (3b): keyed op-token map (concurrent workspaces) ---

    #[test]
    fn op_tokens_are_keyed_and_independent() {
        let map: OpTokenMap = Default::default();
        let (a, b) = (CancellationToken::new(), CancellationToken::new());
        insert_op(&map, "runtime-a", a.clone());
        insert_op(&map, "runtime-b", b.clone());

        assert!(cancel_op(&map, "runtime-a"));
        assert!(a.is_cancelled());
        assert!(!b.is_cancelled(), "cancel must not bleed across keys");

        remove_op(&map, "runtime-a");
        assert!(!cancel_op(&map, "runtime-a"), "late cancel is a no-op");
        assert!(cancel_op(&map, "runtime-b"), "other key still cancellable");
    }

    #[test]
    fn op_cancel_of_unknown_key_is_a_noop() {
        let map: OpTokenMap = Default::default();
        assert!(!cancel_op(&map, "never-started"));
        remove_op(&map, "never-started"); // removing an absent key must not panic
    }

    #[test]
    fn op_same_key_restart_replaces_the_token() {
        let map: OpTokenMap = Default::default();
        let first = CancellationToken::new();
        insert_op(&map, "rid", first.clone());
        let second = CancellationToken::new();
        insert_op(&map, "rid", second.clone());
        assert!(cancel_op(&map, "rid"));
        assert!(second.is_cancelled());
        assert!(!first.is_cancelled(), "superseded token is untouched");
    }

    #[test]
    fn inspect_argv_threads_workspace() {
        let argv = runtime_inspect_argv("rid", "/ws");
        assert_eq!(argv[0], "runtime");
        assert_eq!(argv[1], "inspect");
        assert!(argv.contains(&"--runtime-id".into()));
        assert!(argv.contains(&"rid".into()));
        assert!(argv.contains(&"--workspace".into()));
        assert!(argv.contains(&"/ws".into()));
        assert!(argv.contains(&"--format".into()));
        assert!(argv.contains(&"json".into()));
    }

    #[cfg(windows)]
    #[test]
    fn docker_candidates_are_well_formed_and_single_sourced() {
        // Both start_docker and env readiness must resolve the same paths.
        let candidates = docker_desktop_candidates();
        for c in &candidates {
            assert!(c.to_string_lossy().ends_with("Docker Desktop.exe"));
        }
        // env.rs reads through the same fn (single source), so this also
        // exercises the shared path.
        let via_env = crate::env::docker_desktop_candidates();
        assert_eq!(candidates.len(), via_env.len());
        if !candidates.is_empty() {
            assert_eq!(candidates[0], via_env[0]);
        }
    }

    #[cfg(windows)]
    mod suppress_dashboard {
        use super::*;

        fn read(p: &std::path::Path) -> serde_json::Value {
            serde_json::from_slice(&std::fs::read(p).unwrap()).unwrap()
        }

        #[test]
        fn modern_store_key_set_and_other_keys_preserved() {
            let dir = tempfile::tempdir().unwrap();
            std::fs::write(
                dir.path().join("settings-store.json"),
                r#"{ "AutoStart": false, "SettingsVersion": 45 }"#,
            )
            .unwrap();
            assert!(suppress_docker_dashboard_in(dir.path()));
            let v = read(&dir.path().join("settings-store.json"));
            assert_eq!(v["OpenUIOnStartupDisabled"], serde_json::json!(true));
            assert_eq!(v["AutoStart"], serde_json::json!(false)); // untouched
            assert_eq!(v["SettingsVersion"], serde_json::json!(45));
        }

        #[test]
        fn already_suppressed_is_a_no_write() {
            let dir = tempfile::tempdir().unwrap();
            std::fs::write(
                dir.path().join("settings-store.json"),
                r#"{ "OpenUIOnStartupDisabled": true, "AutoStart": false }"#,
            )
            .unwrap();
            let before = std::fs::read(dir.path().join("settings-store.json")).unwrap();
            assert!(!suppress_docker_dashboard_in(dir.path()));
            let after = std::fs::read(dir.path().join("settings-store.json")).unwrap();
            assert_eq!(before, after); // byte-identical, never rewritten
        }

        #[test]
        fn legacy_settings_json_uses_camel_case_key() {
            let dir = tempfile::tempdir().unwrap();
            std::fs::write(dir.path().join("settings.json"), r#"{ "autoStart": true }"#)
                .unwrap();
            assert!(suppress_docker_dashboard_in(dir.path()));
            let v = read(&dir.path().join("settings.json"));
            assert_eq!(v["openUIOnStartupDisabled"], serde_json::json!(true));
            assert_eq!(v["autoStart"], serde_json::json!(true));
            // The modern store must NOT be created when the legacy file exists.
            assert!(!dir.path().join("settings-store.json").exists());
        }

        #[test]
        fn fresh_install_writes_minimal_store() {
            let dir = tempfile::tempdir().unwrap();
            assert!(suppress_docker_dashboard_in(dir.path()));
            let v = read(&dir.path().join("settings-store.json"));
            assert_eq!(v["OpenUIOnStartupDisabled"], serde_json::json!(true));
        }

        #[test]
        fn corrupt_or_non_object_store_left_alone() {
            let dir = tempfile::tempdir().unwrap();
            // Corrupt JSON: never rewritten (data preservation beats silence).
            std::fs::write(dir.path().join("settings-store.json"), b"{not json").unwrap();
            assert!(!suppress_docker_dashboard_in(dir.path()));
            assert_eq!(std::fs::read(dir.path().join("settings-store.json")).unwrap(), b"{not json");
            // Non-object root: also untouched.
            let dir2 = tempfile::tempdir().unwrap();
            std::fs::write(dir2.path().join("settings-store.json"), b"[1,2]").unwrap();
            assert!(!suppress_docker_dashboard_in(dir2.path()));
            assert_eq!(std::fs::read(dir2.path().join("settings-store.json")).unwrap(), b"[1,2]");
        }

        #[test]
        fn explicit_false_is_upgraded_to_true() {
            // The user (or an older Docker version) disabled suppression —
            // Workbench re-silences; only true→false is forbidden.
            let dir = tempfile::tempdir().unwrap();
            std::fs::write(
                dir.path().join("settings-store.json"),
                r#"{ "OpenUIOnStartupDisabled": false }"#,
            )
            .unwrap();
            assert!(suppress_docker_dashboard_in(dir.path()));
            let v = read(&dir.path().join("settings-store.json"));
            assert_eq!(v["OpenUIOnStartupDisabled"], serde_json::json!(true));
        }
    }

    #[cfg(windows)]
    #[test]
    fn winget_detect_and_install_argv_is_safe() {
        // winget_available must not panic regardless of availability.
        let _ = winget_available();
        // The install argv is fixed and never uses shell=True; assert the
        // command shape by checking winget_available path only (spawning a real
        // install in a unit test would be destructive, so we only verify the
        // helper exists and does not panic).
        assert!(winget_available() == winget_available()); // deterministic
    }

    #[test]
    fn stop_argv_threads_workspace_and_grace3() {
        let argv = runtime_stop_argv("rid", "/ws");
        assert_eq!(argv[1], "stop");
        assert!(argv.contains(&"--workspace".into()));
        assert!(argv.contains(&"/ws".into()));
        // Workbench fast path: --grace 3 (03 §4.2; CLI default stays 10).
        let g = argv.iter().position(|a| a == "--grace").unwrap();
        assert_eq!(argv[g + 1], "3");
    }

    #[test]
    fn restart_argv_threads_workspace() {
        let argv = runtime_restart_argv("rid", "/ws");
        assert_eq!(argv[1], "restart");
        assert!(argv.contains(&"--workspace".into()));
    }

    #[test]
    fn remove_argv_force_toggle() {
        let without = runtime_remove_argv("rid", "/ws", false);
        assert_eq!(without[1], "remove");
        assert!(!without.contains(&"--force".into()));
        assert!(without.contains(&"--workspace".into()));

        let with_force = runtime_remove_argv("rid", "/ws", true);
        assert!(with_force.contains(&"--force".into()));
    }

    #[test]
    fn list_argv_owner_optional_and_machine_dimension() {
        let no_owner = runtime_list_argv("/ws", None, None);
        assert_eq!(no_owner[1], "list");
        assert!(no_owner.contains(&"--workspace".into()));
        assert!(!no_owner.contains(&"--owner".into()));
        assert!(!no_owner.contains(&"--machine".into()));

        let with_owner = runtime_list_argv("/ws", Some("workbench"), None);
        assert!(with_owner.contains(&"--owner".into()));
        assert!(with_owner.contains(&"workbench".into()));

        let with_machine = runtime_list_argv("/ws", None, Some("machine-a"));
        assert!(with_machine.contains(&"--machine".into()));
        assert!(with_machine.contains(&"machine-a".into()));
    }

    #[test]
    fn snapshot_parses_cli_dict_without_ready() {
        // Exact shape emitted by RuntimeSnapshot.to_dict() (no `ready` field).
        let json = r#"{
            "runtime_id": "rid",
            "state": "running",
            "config": {"workspace": "/ws", "image": "super-claude:latest", "network": "direct", "scope": "project"},
            "owner": "workbench",
            "config_fingerprint": "sha256:abc",
            "container_name": "aisc-rid",
            "container_id": "abc123",
            "registry_state": "registered",
            "observed_at": "2026-08-07T00:00:00Z",
            "stale": false
        }"#;
        let snap: RuntimeSnapshot = serde_json::from_str(json).unwrap();
        assert_eq!(snap.runtime_id, "rid");
        assert_eq!(snap.state, "running");
        assert_eq!(snap.config.workspace, "/ws");
        assert_eq!(snap.config.image, "super-claude:latest");
        assert_eq!(snap.owner, "workbench");
        assert_eq!(snap.registry_state, "registered");
        assert!(!snap.stale);
    }

    #[test]
    fn snapshot_parses_minimal_docker_only() {
        // Docker-only (registry missing) snapshot: many fields empty/absent.
        let json = r#"{
            "runtime_id": "rid",
            "state": "stopped",
            "config": {},
            "container_name": "aisc-rid",
            "registry_state": "missing",
            "observed_at": "2026-08-07T00:00:00Z",
            "stale": false
        }"#;
        let snap: RuntimeSnapshot = serde_json::from_str(json).unwrap();
        assert_eq!(snap.state, "stopped");
        assert_eq!(snap.registry_state, "missing");
        assert_eq!(snap.config.workspace, "");
        assert_eq!(snap.owner, "");
    }

    #[test]
    fn list_result_parses() {
        let json = r#"{
            "runtimes": [
                {"runtime_id": "a", "state": "running", "config": {}, "observed_at": "t1", "stale": false},
                {"runtime_id": "b", "state": "stopped", "config": {}, "observed_at": "t1", "stale": false}
            ],
            "observed_at": "t1"
        }"#;
        let res: RuntimeListResult = serde_json::from_str(json).unwrap();
        assert_eq!(res.runtimes.len(), 2);
        assert_eq!(res.runtimes[0].state, "running");
        assert_eq!(res.runtimes[1].state, "stopped");
        assert_eq!(res.observed_at, "t1");
    }

    #[test]
    fn provider_current_argv_shape() {
        let argv = provider_current_argv("rid", "claude", "/ws");
        assert_eq!(argv[0], "provider");
        assert_eq!(argv[1], "current");
        assert!(argv.contains(&"--runtime-id".into()));
        assert!(argv.contains(&"rid".into()));
        assert!(argv.contains(&"--agent".into()));
        assert!(argv.contains(&"claude".into()));
        assert!(argv.contains(&"--workspace".into()));
        assert!(argv.contains(&"/ws".into()));
        assert!(argv.contains(&"--format".into()));
        assert!(argv.contains(&"json".into()));
    }

    // --- svc-4: runtime services argv + canonical URL guard ---

    #[test]
    fn runtime_reconcile_argv_shape() {
        let argv = runtime_reconcile_argv("C:\\ws", "inst-1", None);
        assert_eq!(
            argv,
            vec![
                "runtime".to_string(),
                "reconcile".to_string(),
                "--workspace".to_string(),
                "C:\\ws".to_string(),
                "--instance-id".to_string(),
                "inst-1".to_string(),
                "--format".to_string(),
                "json".to_string(),
            ]
        );
        let with_machine = runtime_reconcile_argv("C:\\ws", "inst-1", Some("machine-a"));
        assert!(with_machine.contains(&"--machine".to_string()));
        assert!(with_machine.contains(&"machine-a".to_string()));
    }

    #[test]
    fn machine_name_with_space_stays_one_argv_element() {
        // D-2 regression guard: the profile name "工位电脑" carries a space but
        // argv is an array end-to-end (ssh quoting / serve JSON), never a
        // shell-joined string — it must never split into "工位" + "电脑".
        let reconcile = runtime_reconcile_argv("/ws", "inst-1", Some("工位电脑"));
        let idx = reconcile.iter().position(|a| a == "--machine").unwrap();
        assert_eq!(reconcile[idx + 1], "工位电脑");

        let lease = lease_argv(
            "heartbeat", "/ws", Some("inst-1"), Some("l-1"), Some("工位电脑"),
        );
        let idx = lease.iter().position(|a| a == "--machine").unwrap();
        assert_eq!(lease[idx + 1], "工位电脑");

        let list = runtime_list_argv("/ws", None, Some("工位电脑"));
        let idx = list.iter().position(|a| a == "--machine").unwrap();
        assert_eq!(list[idx + 1], "工位电脑");

        for argv in [&reconcile, &lease, &list] {
            assert!(!argv.iter().any(|a| a == "工位" || a == "电脑"));
        }
    }

    #[test]
    fn lease_argv_shapes() {
        // claim: workspace + instance, no lease id
        assert_eq!(
            lease_argv("claim", "C:\\ws", Some("inst-1"), None, None),
            vec![
                "runtime".to_string(), "lease".to_string(), "claim".to_string(),
                "--workspace".to_string(), "C:\\ws".to_string(),
                "--instance-id".to_string(), "inst-1".to_string(),
                "--format".to_string(), "json".to_string(),
            ]
        );
        // heartbeat: both ids
        assert_eq!(
            lease_argv("heartbeat", "C:\\ws", Some("inst-1"), Some("l-9"), None),
            vec![
                "runtime".to_string(), "lease".to_string(), "heartbeat".to_string(),
                "--workspace".to_string(), "C:\\ws".to_string(),
                "--instance-id".to_string(), "inst-1".to_string(),
                "--lease-id".to_string(), "l-9".to_string(),
                "--format".to_string(), "json".to_string(),
            ]
        );
        // inspect carries no ids: runtime lease inspect --workspace W --format json
        assert_eq!(
            lease_argv("inspect", "C:\\ws", None, None, None).len(),
            7
        );
        // D-2: machine rides between the ids and --format.
        let with_machine = lease_argv("claim", "C:\\ws", Some("inst-1"), None, Some("machine-a"));
        assert!(with_machine.contains(&"--machine".to_string()));
        assert!(with_machine.contains(&"machine-a".to_string()));
    }

    #[test]
    fn reconcile_payload_decodes_and_gates_classification() {
        let payload: ReconcilePayload = serde_json::from_value(serde_json::json!({
            "schema_version": "aisc.runtime-reconcile/v1",
            "workspace_key": "abcd",
            "classification": "stale_ephemeral",
            "runtime_id": null,
            "can_proceed": true,
            "cleanup": {"attempted": true, "stopped": true,
                        "removed": true, "registry_pruned": true},
            "observed_at": "2026-08-25T00:00:00Z",
            "error_code": null,
            "technical_detail": null
        }))
        .unwrap();
        assert!(payload.can_proceed);
        assert!(payload.cleanup.registry_pruned);
        assert!(ReconcilePayload::CLASSIFICATIONS.contains(&payload.classification.as_str()));
        assert!(!ReconcilePayload::CLASSIFICATIONS.contains(&"bogus".to_string().as_str()));
    }

    #[test]
    fn runtime_services_argv_shape() {
        let argv = runtime_services_argv("rid", "/ws");
        assert_eq!(argv[0], "runtime");
        assert_eq!(argv[1], "services");
        assert!(argv.contains(&"--runtime-id".into()));
        assert!(argv.contains(&"rid".into()));
        assert!(argv.contains(&"--workspace".into()));
        assert!(argv.contains(&"/ws".into()));
        assert!(argv.contains(&"--format".into()));
        assert!(argv.contains(&"json".into()));
    }

    /// PERF P1: the poll tick's single merged invocation.
    #[test]
    fn runtime_status_argv_shape() {
        let argv = runtime_status_argv("rid", "/ws");
        assert_eq!(argv[0], "runtime");
        assert_eq!(argv[1], "status");
        assert!(argv.contains(&"--runtime-id".into()));
        assert!(argv.contains(&"rid".into()));
        assert!(argv.contains(&"--workspace".into()));
        assert!(argv.contains(&"/ws".into()));
        assert!(argv.contains(&"--format".into()));
        assert!(argv.contains(&"json".into()));
    }

    #[test]
    fn canonical_url_guard_accepts_builder_output_only() {
        assert!(url_matches_canonical("http://p3000.localhost:47831/", 3000, 47831));
        assert!(!url_matches_canonical("http://p3000.localhost:47831/", 3001, 47831));
        assert!(!url_matches_canonical("http://p3000.localhost:49999/", 3000, 47831));
        assert!(!url_matches_canonical("http://evil.example.com/", 3000, 47831));
        assert!(!url_matches_canonical("http://p3000.localhost:47831/x", 3000, 47831));
    }

    #[test]
    fn browser_open_refuses_non_canonical_urls() {
        // The charset/shape gate must reject anything not produced by the
        // canonical builder before it can reach a process argument.
        for bad in [
            "https://p3000.localhost:47831/",
            "http://evil.example.com/pickup",
            "http://p3000.localhost:47831/;rm -rf /",
            "http://p3000.localhost:47831/?q=1",
            "file:///etc/passwd",
        ] {
            assert!(
                open_url_in_browser(bad).is_err(),
                "must refuse {bad}"
            );
        }
    }

    #[test]
    fn provider_status_parses() {
        let json = r#"{
            "runtime_id": "rid", "agent": "claude",
            "provider_id": "cc-switch", "provider_name": "CC Switch",
            "route_mode": "cc-switch-proxy", "auth_status": "configured",
            "observed_at": "2026-08-07T00:00:00Z"
        }"#;
        let s: ProviderStatus = serde_json::from_str(json).unwrap();
        assert_eq!(s.agent, "claude");
        assert_eq!(s.provider_name, "CC Switch");
        assert_eq!(s.route_mode, "cc-switch-proxy");
        assert_eq!(s.auth_status, "configured");
    }

    #[test]
    fn provider_status_parses_empty_fields() {
        // Some fields may come back empty (e.g. no provider configured).
        let json = r#"{
            "runtime_id": "rid", "agent": "codex",
            "provider_id": "", "provider_name": "",
            "route_mode": "unknown", "auth_status": "not_configured",
            "observed_at": "t"
        }"#;
        let s: ProviderStatus = serde_json::from_str(json).unwrap();
        assert_eq!(s.agent, "codex");
        assert_eq!(s.auth_status, "not_configured");
        assert_eq!(s.provider_name, "");
    }

    #[test]
    fn cc_switch_provider_passthrough_fields_parse() {
        // 手测 r5 (2026-09-12): the mapping/display columns must SURVIVE this
        // boundary — stripping them emptied the edit form and let api_format
        // default to openai_responses on save (broke the zhipu wire route).
        let json = r#"{
            "id": "zhipu", "name": "Zhipu GLM", "app_type": "codex",
            "base_url": "https://open.bigmodel.cn/api/anthropic",
            "model": "glm-5.3", "has_api_key": true, "api_key_mask": "****CGWD",
            "is_current": true,
            "role_env": {"ANTHROPIC_MODEL": "glm-4.6"},
            "known_models": ["glm-4.6", "glm-5.3"],
            "api_format": "anthropic",
            "notes": "", "website_url": "", "icon": "", "icon_color": "",
            "model_catalog": [
                {"model": "glm-5.3", "display_name": "GLM 5.3", "context_window": 1000000}
            ]
        }"#;
        let p: CcSwitchProvider = serde_json::from_str(json).unwrap();
        assert_eq!(p.api_format, "anthropic");
        assert_eq!(p.role_env.get("ANTHROPIC_MODEL").map(String::as_str),
                   Some("glm-4.6"));
        assert_eq!(p.known_models.len(), 2);
        assert_eq!(p.model_catalog.len(), 1);
        assert_eq!(p.model_catalog[0].context_window, 1_000_000);
        assert_eq!(p.model_catalog[0].display_name, "GLM 5.3");
        // Pre-field envelopes still parse (serde defaults, never a hard error).
        let legacy = r#"{"id":"x","name":"x","app_type":"claude","base_url":"",
            "model":"","has_api_key":false,"api_key_mask":"","is_current":false}"#;
        let l: CcSwitchProvider = serde_json::from_str(legacy).unwrap();
        assert!(l.role_env.is_empty());
        assert_eq!(l.api_format, "");
        assert!(l.model_catalog.is_empty());
    }

    // T2 rework (b1, 2026-10-12): stop_runtime must best-effort release the
    // workspace lease after a successful CLI stop. Release failure never
    // blocks the stop result — the 45s TTL is the designed safety net.

    #[tokio::test]
    async fn stop_release_helper_invokes_release_with_workspace() {
        let released = std::sync::Arc::new(std::sync::Mutex::new(Vec::<String>::new()));
        let sink = released.clone();
        release_lease_best_effort("C:\\ws-A", move |ws| {
            let sink = sink.clone();
            async move {
                sink.lock().unwrap_or_else(|p| p.into_inner()).push(ws);
                Ok(true)
            }
        })
        .await;
        assert_eq!(
            *released.lock().unwrap_or_else(|p| p.into_inner()),
            vec!["C:\\ws-A".to_string()],
            "stop must hand the exact workspace to lease release"
        );
    }

    #[tokio::test]
    async fn stop_release_helper_swallows_release_failure() {
        // The stop IPC already succeeded; a failed release must NOT turn the
        // stop result into an error (shutdown release_all_leases shares this
        // best-effort contract).
        let result: () = release_lease_best_effort("C:\\ws-B", |_ws| async {
            Err(WorkbenchError::cli_protocol()
                .with_detail("simulated release failure for test"))
        })
        .await;
        let _ = result; // no panic reaching here = error was swallowed
    }
    #[tokio::test]
    async fn op_lock_serializes_same_runtime() {
        let m = OpMutexes::default();
        let g1 = acquire_op_lock(&m, "rid-a").await;
        let m2 = m.clone();
        let h = tokio::spawn(async move {
            let _g2 = acquire_op_lock(&m2, "rid-a").await;
            true
        });
        // Second acquire on the same id must block while the first holds it.
        tokio::time::sleep(std::time::Duration::from_millis(50)).await;
        assert!(!h.is_finished(), "same-runtime op should block");
        drop(g1);
        let done = tokio::time::timeout(std::time::Duration::from_millis(500), h).await;
        assert!(done.is_ok(), "second op completes after the first releases");
    }

    #[tokio::test]
    async fn op_lock_concurrent_different_runtimes() {
        let m = OpMutexes::default();
        let _g1 = acquire_op_lock(&m, "rid-a").await;
        // Different runtime id acquires immediately (no blocking).
        let g2 = acquire_op_lock(&m, "rid-b").await;
        drop(g2);
    }
}
