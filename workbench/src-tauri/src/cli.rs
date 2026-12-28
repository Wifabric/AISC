//! Structured AISC CLI runner: discovery/pinning, argv-only process runner,
//! `aisc.cli/v1` envelope validation, and capability negotiation.
//!
//! Spec refs:
//! - 05-cli-gui-contract.md §四 (capability), §八 (error codes), §九.1 (runner)
//! - 02-startup-flow.md §四.3 (discovery candidate order + selection rules)
//! - 03-lifecycle-contract.md §十 (domain API + Workbench error shape)

use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::{AppHandle, Manager};
use tokio::io::{AsyncBufReadExt, AsyncRead, AsyncReadExt, BufReader};
use tokio::process::Command;
use tokio::sync::mpsc;
use tokio_util::sync::CancellationToken;

use crate::error::{redact, WorkbenchError};
use crate::settings::Settings;

const PROTOCOL: &str = "aisc.cli/v1";
const MAX_STDOUT: usize = 8 * 1024 * 1024; // 8 MB control-plane cap (05 §九.1)
const MAX_STDERR: usize = 64 * 1024; // 64 KB summary for redacted technical_detail
/// `aisc version` probe budget. KI-3 (2026-08-18): a COLD one-file sidecar
/// (first execution after install/dev-root reset) unpacks to %TEMP% and eats
/// a full real-time AV scan of the exe — that can exceed the old 15s budget,
/// marking every candidate invalid ("CLI not found" in the wizard/picker;
/// re-detect passed because the scan verdict was cached). 45s only bites in
/// the pathological cold case (wizard spinner); warm probes stay instant.
const VERSION_TIMEOUT: Duration = Duration::from_secs(45);

const EXPECTED_RUNTIME: &str = "aisc.runtime/v1";
pub(crate) const EXPECTED_SESSION: &str = "aisc.session/v1";
const EXPECTED_PROVIDER: &str = "aisc.provider-status/v1";
const EXPECTED_BUILD: &str = "aisc.build-events/v2";
/// svc-2/4 (web gateway): optional capability — `runtime services`.
const EXPECTED_RUNTIME_SERVICES: &str = "aisc.runtime-services/v1";

// ---------------------------------------------------------------------------
// Envelope (aisc.cli/v1)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Deserialize)]
pub struct Envelope {
    pub meta: EnvelopeMeta,
    #[serde(default)]
    pub data: Option<Value>,
    #[serde(default)]
    pub errors: Vec<CliError>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct EnvelopeMeta {
    pub protocol: String,
    pub command: String,
    pub exit_code: i64,
    #[serde(default)]
    pub timestamp: Option<String>,
    #[serde(default)]
    pub version: Option<String>,
    #[serde(default)]
    pub run_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CliError {
    pub code: String,
    #[serde(default)]
    pub message: String,
    #[serde(default)]
    pub hint: Option<String>,
}

/// Parse stdout bytes into an envelope and validate protocol + exit-code
/// consistency. `expected_exit_code` is the OS process exit code (05 §八:
/// `meta.exit_code` must match the process exit code).
pub fn parse_and_validate(stdout: &[u8], expected_exit_code: Option<i32>) -> Result<Envelope, WorkbenchError> {
    let env: Envelope = serde_json::from_slice(stdout)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("json parse: {e}")))?;
    if env.meta.protocol != PROTOCOL {
        return Err(WorkbenchError::cli_protocol()
            .with_detail(format!("protocol mismatch: {}", env.meta.protocol)));
    }
    if let Some(code) = expected_exit_code {
        if env.meta.exit_code != code as i64 {
            return Err(WorkbenchError::cli_protocol().with_detail(format!(
                "exit_code mismatch: meta={} process={code}",
                env.meta.exit_code
            )));
        }
    }
    Ok(env)
}

// ---------------------------------------------------------------------------
// Build events (aisc.build-events/v2 JSONL, 05 §4.1)
// ---------------------------------------------------------------------------

/// One JSONL line from `aisc build --events`. Forwarded verbatim to the
/// frontend via a Tauri Channel; Workbench only inspects `event_type` and the
/// terminal events' `data.exit_code` / `data.error_code` (05 §4.1.3).
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct BuildEvent {
    #[serde(default)]
    pub protocol: String,
    #[serde(default)]
    pub command: String,
    #[serde(default)]
    pub run_id: String,
    #[serde(default)]
    pub seq: u64,
    #[serde(rename = "type", default)]
    pub event_type: String,
    #[serde(default)]
    pub ts: String,
    #[serde(default)]
    pub data: Value,
}

// ---------------------------------------------------------------------------
// Capabilities
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Deserialize, Default, Serialize)]
pub struct Capabilities {
    #[serde(default)]
    pub runtime: Option<String>,
    #[serde(default)]
    pub session: Option<String>,
    #[serde(rename = "providerStatus", default)]
    pub provider_status: Option<String>,
    #[serde(rename = "buildEvents", default)]
    pub build_events: Option<String>,
    #[serde(rename = "runtimeServices", default)]
    pub runtime_services: Option<String>,
}

#[derive(Debug, Clone, Deserialize, Default, Serialize)]
pub struct VersionInfo {
    #[serde(default)]
    pub cli_version: Option<String>,
    #[serde(default)]
    pub bundle_version: Option<String>,
    #[serde(default)]
    pub contract_version: Option<String>,
    #[serde(default)]
    pub image_version: Option<String>,
    #[serde(default)]
    pub claude_version: Option<String>,
    #[serde(default)]
    pub python_version: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CapabilityReport {
    #[serde(skip)]
    cli_error: Option<String>,
    pub path: String,
    pub source: Option<CandidateSource>,
    pub serve_protocol: Option<u64>,
    pub resources: &'static str,
    pub capabilities: Value,
    pub required_ok: bool,
    pub runtime: bool,
    pub session: bool,
    pub provider_status: bool,
    pub build_events: bool,
    pub runtime_services: bool,
    pub missing_required: Vec<String>,
    pub missing_optional: Vec<String>,
    pub restricted: Vec<&'static str>,
    pub version_info: Option<VersionInfo>,
    pub error: Option<WorkbenchError>,
}

/// Classify capabilities into (required_ok, missing_required, missing_optional).
/// Pure unit-testable.
pub fn classify(caps: &Capabilities) -> (bool, Vec<String>, Vec<String>) {
    let runtime_ok = caps.runtime.as_deref() == Some(EXPECTED_RUNTIME);
    let session_ok = caps.session.as_deref() == Some(EXPECTED_SESSION);
    let provider_ok = caps.provider_status.as_deref() == Some(EXPECTED_PROVIDER);
    let build_ok = caps.build_events.as_deref() == Some(EXPECTED_BUILD);
    let runtime_services_ok = caps.runtime_services.as_deref() == Some(EXPECTED_RUNTIME_SERVICES);

    let mut missing_required = Vec::new();
    if !runtime_ok {
        missing_required.push("runtime".into());
    }
    let mut missing_optional = Vec::new();
    if !session_ok {
        missing_optional.push("session".into());
    }
    if !provider_ok {
        missing_optional.push("providerStatus".into());
    }
    if !build_ok {
        missing_optional.push("buildEvents".into());
    }
    if !runtime_services_ok {
        missing_optional.push("runtimeServices".into());
    }
    (missing_required.is_empty(), missing_required, missing_optional)
}

fn report_from_envelope(env: Envelope) -> CapabilityReport {
    if let Some(err) = env.errors.first() {
        let e = WorkbenchError::map_aisc(&err.code).with_detail(err.message.clone());
        let mut report = failed_report(Some(e));
        report.cli_error = Some(err.code.clone());
        return report;
    }
    let data = env.data.unwrap_or(Value::Null);
    let caps: Capabilities = serde_json::from_value(data.get("capabilities").cloned().unwrap_or(Value::Null))
        .unwrap_or_default();
    let capabilities = data["capabilities"].clone();
    let vi: VersionInfo = serde_json::from_value(data).unwrap_or_default();
    let (required_ok, missing_required, missing_optional) = classify(&caps);
    let error = if !required_ok {
        Some(WorkbenchError::capability_unsupported().with_detail(format!("missing: {missing_required:?}")))
    } else {
        None
    };
    CapabilityReport {
        cli_error: None,
        path: String::new(),
        source: None,
        serve_protocol: None,
        resources: "unchecked",
        capabilities,
        required_ok,
        runtime: caps.runtime.as_deref() == Some(EXPECTED_RUNTIME),
        session: caps.session.as_deref() == Some(EXPECTED_SESSION),
        provider_status: caps.provider_status.as_deref() == Some(EXPECTED_PROVIDER),
        build_events: caps.build_events.as_deref() == Some(EXPECTED_BUILD),
        runtime_services: caps.runtime_services.as_deref() == Some(EXPECTED_RUNTIME_SERVICES),
        missing_required,
        missing_optional,
        restricted: vec![],
        version_info: Some(vi),
        error,
    }
}

fn failed_report(error: Option<WorkbenchError>) -> CapabilityReport {
    CapabilityReport {
        cli_error: None,
        path: String::new(),
        source: None,
        serve_protocol: None,
        resources: "unchecked",
        capabilities: Value::Null,
        required_ok: false,
        runtime: false,
        session: false,
        provider_status: false,
        build_events: false,
        runtime_services: false,
        missing_required: vec!["runtime".into()],
        missing_optional: vec!["session".into(), "providerStatus".into(), "buildEvents".into(), "runtimeServices".into()],
        restricted: vec![],
        version_info: None,
        error,
    }
}

/// Run `aisc version --format json` and classify capabilities. Any transport
/// or protocol failure is returned as a structured `CapabilityReport` (never
/// panics) so the UI can render a blocking page instead of crashing.
pub async fn negotiate(executable: &Path, cancel: CancellationToken) -> CapabilityReport {
    let argv = ["version", "--format", "json"];
    let session = match crate::serve::pooled_local_session(crate::serve::global_pool(), executable).await {
        Ok(session) => session,
        Err(e) => return failed_report(Some(e)),
    };
    if let Some(report) = session.cli_report.get() { return report.clone(); }
    match session.request("cli", &serde_json::json!({"argv": argv, "run_id": uuid::Uuid::new_v4().to_string()}), VERSION_TIMEOUT, &cancel).await {
        Ok(env) => {
            let mut report = report_from_envelope(env);
            report.restricted = session.banner().restricted();
            if !report.session && !report.restricted.contains(&"session") {
                report.restricted.push("session");
            }
            report.serve_protocol = Some(session.banner().serve_protocol);
            if report.required_ok && report.version_info.as_ref().and_then(|v| v.cli_version.as_deref())
                != Some(session.banner().cli_version.as_str()) {
                report.required_ok = false;
                report.error = Some(WorkbenchError::cli_protocol().with_detail("serve ready / version mismatch"));
            }
            if report.required_ok {
                let _ = session.cli_report.set(report.clone());
            }
            report
        },
        Err(e) => failed_report(Some(e)),
    }
}

// ---------------------------------------------------------------------------
// Discovery / pinning
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum CandidateSource {
    Explicit,
    Saved,
    /// Bundled CLI shipped with the Workbench (S4.1.a).
    Sidecar,
}

#[derive(Debug, Clone, Serialize)]
pub struct Candidate {
    pub path: String,
    pub source: CandidateSource,
    pub valid: bool,
    pub version_info: Option<VersionInfo>,
    pub capabilities: Value,
    pub serve_protocol: Option<u64>,
    pub resources: &'static str,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct DiscoveryReport {
    pub candidates: Vec<Candidate>,
    pub selected: Option<String>,
    pub needs_confirm: bool,
    pub error: Option<WorkbenchError>,
}

/// Only a deliberate override may select an external program. Old releases
/// persisted their own sidecar as a pin, so recognize it by file identity.
#[derive(Debug)]
pub struct CliSelection {
    pub path: PathBuf,
    pub source: CandidateSource,
    bundled: bool,
}

impl CliSelection {
    pub fn select(explicit: Option<PathBuf>, saved: Option<PathBuf>, sidecar: PathBuf) -> Self {
        let (raw, mut source) = if let Some(path) = explicit {
            (path, CandidateSource::Explicit)
        } else if let Some(path) = saved {
            (path, CandidateSource::Saved)
        } else {
            (sidecar.clone(), CandidateSource::Sidecar)
        };
        let bundled = same_path(&raw.to_string_lossy(), &sidecar);
        if bundled && source == CandidateSource::Saved {
            source = CandidateSource::Sidecar;
        }
        // Never pass a bare executable name to Command (implicit PATH search).
        let path = std::fs::canonicalize(&raw).unwrap_or(raw);
        Self { path, source, bundled }
    }
}

fn sidecar_candidate_in(dir: &Path) -> Option<PathBuf> {
    let base = dir.join(if cfg!(windows) { "aisc.exe" } else { "aisc" });
    if base.is_file() { return Some(base); }
    // Development staging keeps the target suffix. An installed candidate
    // must never fall through to an unsealed sibling when aisc.exe is lost.
    if dir.join("wg-transcode.ps1").exists() {
        return None;
    }
    let staged = dir.join(format!("aisc-{}{}", env!("AISC_TARGET_TRIPLE"), std::env::consts::EXE_SUFFIX));
    staged.is_file().then_some(staged)
}

fn bundled_path() -> Result<PathBuf, WorkbenchError> {
    let exe = std::env::current_exe().map_err(|_| WorkbenchError::cli_not_found())?;
    let dir = exe.parent().ok_or_else(WorkbenchError::cli_not_found)?;
    let installed = dir.join(if cfg!(windows) { "aisc.exe" } else { "aisc" });
    if !include_str!(concat!(env!("OUT_DIR"), "/cli-resources.json")).is_empty() {
        return Ok(installed);
    }
    Ok(sidecar_candidate_in(dir).unwrap_or(installed))
}

pub(crate) fn selected_cli(app: &AppHandle, path: Option<String>) -> Result<CliSelection, WorkbenchError> {
    selection_from_config(&config_dir(app)?, explicit_cli_path(app, path), bundled_path()?)
}

fn selection_from_config(dir: &Path, explicit: Option<PathBuf>, bundled: PathBuf) -> Result<CliSelection, WorkbenchError> {
    let saved = if explicit.is_none() {
        Settings::load(dir)
            .map_err(|e| WorkbenchError::settings_error().with_detail(e.to_string()))?
            .aisc_cli_path().map(PathBuf::from)
    } else { None };
    Ok(CliSelection::select(explicit, saved, bundled))
}

#[derive(Deserialize)]
struct BundleManifest {
    schema_version: u64,
    compatible_cli_versions: Vec<String>,
}

// Check every sealed resource once before the first bundled spawn. Do not cache
// failures: retry after repair must work within the same Workbench process.
fn verify_inventory(dir: &Path, inventory: &str) -> Result<(), String> {
    use sha2::{Digest, Sha256};
    let record: Value = serde_json::from_str(inventory).map_err(|e| e.to_string())?;
    let files = record["resources"].as_object().ok_or("missing resources")?;
    for (name, expected) in files {
        let mut file = std::fs::File::open(dir.join(name)).map_err(|e| format!("{name}: {e}"))?;
        let mut hash = Sha256::new();
        std::io::copy(&mut file, &mut hash).map_err(|e| format!("{name}: {e}"))?;
        if expected != &format!("{:x}", hash.finalize()) {
            return Err(format!("{name}: SHA256 mismatch"));
        }
    }
    Ok(())
}

impl CliSelection {
    fn check_bundle(&self) -> Result<Option<(String, BundleManifest)>, String> {
        let dir = self.path.parent().ok_or("invalid CLI path")?;
        let root = dir.join("aisc-bundle");
        if self.bundled {
            if let Some(override_root) = std::env::var_os("AISC_ROOT").filter(|s| !s.is_empty()) {
                if !same_path(&override_root.to_string_lossy(), &root) {
                    return Err("AISC_ROOT overrides the installed bundle. Clear AISC_ROOT and restart.".into());
                }
            }
        }
        if !self.bundled && !root.exists() {
            return Ok(None);
        }
        let manifest = std::fs::read(root.join("manifest.json"))
            .map_err(|e| format!("manifest.json: {e}"))?;
        let manifest: BundleManifest = serde_json::from_slice(&manifest)
            .map_err(|e| format!("manifest.json: {e}"))?;
        let version = std::fs::read_to_string(root.join("VERSION"))
            .map_err(|e| format!("VERSION: {e}"))?.trim().to_owned();
        if manifest.schema_version != 1 || version.is_empty()
            || !manifest.compatible_cli_versions.contains(&version) {
            return Err("manifest.json / VERSION mismatch".into());
        }
        for marker in ["config/versions.env", "container/Dockerfile"] {
            if !root.join(marker).is_file() { return Err(format!("missing {marker}")); }
        }
        if self.bundled {
            const INVENTORY: &str = include_str!(concat!(env!("OUT_DIR"), "/cli-resources.json"));
            static VERIFIED: std::sync::OnceLock<()> = std::sync::OnceLock::new();
            if !INVENTORY.is_empty() && VERIFIED.get().is_none() {
                verify_inventory(dir, INVENTORY)?;
                let _ = VERIFIED.set(());
            }
        }
        Ok(Some((version, manifest)))
    }

    pub(crate) fn installed_executable() -> Option<PathBuf> {
        let selected = Self::select(None, None, bundled_path().ok()?);
        selected.check_bundle().ok()??;
        Some(selected.path)
    }

    pub async fn probe(&self) -> CapabilityReport {
        let mut report = self.check().await;
        report.path = self.path.to_string_lossy().into_owned();
        report.source = Some(self.source);
        if let Some(error) = report.error.as_mut() {
            let detail = error.technical_detail.as_deref().unwrap_or("");
            error.technical_detail = Some(format!("{} [{}] {detail}", report.path, source_label(self.source)));
            error.message.push_str(if self.bundled {
                "。请用 Workbench 安装器修复随包 CLI 与资源，或选择外部 CLI。"
            } else if self.source == CandidateSource::Explicit {
                "。请修复 --aisc-cli 路径，或移除该参数并重新启动。"
            } else {
                "。请修复外部 CLI 或切换至随包 CLI。"
            });
        }
        report
    }

    async fn check(&self) -> CapabilityReport {
        if !self.path.is_absolute() || !is_executable(&self.path) {
            return failed_report(Some(WorkbenchError::cli_not_found()));
        }
        let bundle = match self.check_bundle() {
            Ok(value) => value,
            Err(reason) => {
                let mut report = failed_report(Some(WorkbenchError::cli_not_found().with_detail(reason)));
                report.resources = "mismatch";
                return report;
            }
        };
        let mut report = negotiate(&self.path, CancellationToken::new()).await;
        if report.error.as_ref().is_some_and(|e| e.code == "WB_ERR_CLI_TIMEOUT") {
            report = negotiate(&self.path, CancellationToken::new()).await;
        }
        let Some(info) = &report.version_info else { return report };
        let cli = info.cli_version.as_deref().unwrap_or("");
        let actual = info.bundle_version.as_deref().unwrap_or("");
        let compatible = !cli.is_empty() && match bundle {
            Some((version, manifest)) => actual == version
                && manifest.compatible_cli_versions.iter().any(|v| v == cli)
                && (!self.bundled || cli == include_str!("../../../src/aisc/VERSION").trim()),
            None => actual == cli,
        };
        report.resources = if compatible { "matched" } else { "mismatch" };
        if !compatible {
            report.required_ok = false;
            report.error = Some(WorkbenchError::cli_not_found()
                .with_detail(format!("CLI {cli} / bundle {actual}: missing or incompatible resources")));
        }
        report
    }
}

pub fn is_executable(path: &Path) -> bool {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        match std::fs::metadata(path) {
            Ok(m) => m.is_file() && (m.permissions().mode() & 0o111) != 0,
            Err(_) => false,
        }
    }
    #[cfg(windows)]
    {
        match std::fs::metadata(path) {
            Ok(m) => m.is_file(),
            Err(_) => false,
        }
    }
}

pub(crate) fn same_path(a: &str, b: &Path) -> bool {
    let pa = Path::new(a);
    let ca = std::fs::canonicalize(pa).ok();
    let cb = std::fs::canonicalize(b).ok();
    match (ca, cb) {
        (Some(x), Some(y)) => x == y,
        _ => pa == b,
    }
}

// ---------------------------------------------------------------------------
// Runner (argv-only, timeout, cancellation, stdout cap)
// ---------------------------------------------------------------------------

/// Run an AISC control command and return its validated envelope.
///
/// - argv-only (no shell) per 05 §九.1.
/// - timeout + cancellation both kill + reap the child (05 §九.1).
/// - stdout capped at `MAX_STDOUT`; overflow -> protocol error.
/// - `meta.exit_code` must equal the process exit code (05 §八).
/// Timed entry point for every CLI operation: records duration + outcome in
/// the bounded op-trace ring (REL-01) then returns the envelope.
// -- 2.1.10 R1: where the CLI runs ----------------------------------------------
//
// Every existing call site passes a local executable `&Path`; the enum keeps
// that shape (Local) while adding the remote story (Remote = `ssh` wraps the
// same argv, `aisc` resolved from the target machine's PATH). Behavior for
// all Local paths is bit-for-bit the existing spawn.

/// One remote machine reached over SSH (D-7: key auth only — the same v1
/// ruling the stripped F1 profiles used; `BatchMode=yes` refuses interactive
/// prompts instead of hanging the GUI forever).
#[derive(Debug, Clone, PartialEq)]
pub struct SshTarget {
    /// ssh alias or `user@host` — passed through so ~/.ssh/config entries
    /// (ProxyJump, ControlMaster, port overrides) apply verbatim.
    pub host: String,
    pub port: Option<u16>,
    pub key_path: Option<String>,
    /// Extra `ssh` options, appended verbatim (each `-o value` pair pre-split
    /// by the caller); wins over the built-in defaults.
    pub extra_args: Vec<String>,
}

impl SshTarget {
    /// ssh client argv before the host token: `-p`, `-i`, non-interactive
    /// guards, then caller extras (last-wins by ssh's own option order).
    pub fn client_args(&self) -> Vec<String> {
        let mut out = Vec::new();
        if let Some(p) = self.port {
            out.push("-p".into());
            out.push(p.to_string());
        }
        if let Some(k) = &self.key_path {
            out.push("-i".into());
            out.push(k.clone());
        }
        out.push("-o".into());
        out.push("BatchMode=yes".into());
        out.push("-o".into());
        out.push("ConnectTimeout=15".into());
        out.extend(self.extra_args.iter().cloned());
        out
    }

    /// Full remote argv prefix: `ssh ...opts... <host>` — the CLI argv rides
    /// after it (`aisc` comes from the target's PATH; R4's machine profiles
    /// will allow an explicit remote path). Caller-supplied tokens are
    /// shell-quoted: ssh joins everything after the host into one command
    /// string the target's login shell re-parses (R4 hand-test #7 — `?` in
    /// the F2 host-mcp URL made zsh die with "no matches found").
    pub fn spawn_argv(&self, cli_args: &[String]) -> Vec<String> {
        self.spawn_argv_with_optional_run_id(cli_args, None)
    }

    /// R1 remote direct transport: prefix the command with a shell-safe
    /// environment assignment. OpenSSH does not reliably forward arbitrary
    /// local environment variables, while the pooled serve protocol carries
    /// `run_id` explicitly. This preserves cross-process correlation.
    pub fn spawn_argv_with_run_id(&self, cli_args: &[String], run_id: &str) -> Vec<String> {
        self.spawn_argv_with_optional_run_id(cli_args, Some(run_id))
    }

    fn spawn_argv_with_optional_run_id(
        &self,
        cli_args: &[String],
        run_id: Option<&str>,
    ) -> Vec<String> {
        let mut out = vec!["ssh".to_string()];
        out.extend(self.client_args());
        out.push(self.host.clone());
        if let Some(id) = run_id {
            out.push(format!("AISC_RUN_ID={}", shell_quote(id)));
        }
        out.push("aisc".into());
        out.extend(cli_args.iter().map(|a| shell_quote(a)));
        out
    }
}

/// Quote one argv token for the remote login shell (POSIX sh family).
///
/// Tokens made only of shell-inert characters pass through raw so existing
/// argv shapes (and their pinned tests) stay byte-stable; anything else —
/// `?`, `*`, spaces, quotes, `~`, … — rides single-quoted, with embedded
/// quotes closed-reopened (`'\''`). zsh hard-fails unmatched patterns where
/// bash would glob or split; quoting covers both. (fish is out of scope —
/// non-interactive ssh commands assume the POSIX family.)
pub(crate) fn shell_quote(arg: &str) -> String {
    const INERT: &str = "-_.:/@=+,%";
    if !arg.is_empty()
        && arg
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || INERT.as_bytes().contains(&b))
    {
        return arg.to_string();
    }
    let mut out = String::with_capacity(arg.len() + 2);
    out.push('\'');
    for c in arg.chars() {
        if c == '\'' {
            out.push_str("'\\''");
        } else {
            out.push(c);
        }
    }
    out.push('\'');
    out
}

/// Where an op executes: a pinned local sidecar or a remote machine.
#[derive(Debug, Clone, PartialEq)]
pub enum CliTarget {
    Local(PathBuf),
    Remote(SshTarget),
}

impl CliTarget {
    /// The (program, args) pair to spawn — everything downstream (env
    /// injection, pipes, timeouts) is transport-agnostic.
    pub(crate) fn spawn_pieces(&self, cli_args: &[String]) -> (std::ffi::OsString, Vec<String>) {
        self.spawn_pieces_with_run_id(cli_args, None)
    }

    pub(crate) fn spawn_pieces_with_run_id(
        &self,
        cli_args: &[String],
        run_id: Option<&str>,
    ) -> (std::ffi::OsString, Vec<String>) {
        match self {
            CliTarget::Local(exe) => (exe.clone().into(), cli_args.to_vec()),
            CliTarget::Remote(t) => {
                // Windows: resolve ssh DETERMINISTICALLY — the GUI process
                // PATH (npm/cargo chains) may front Git's msys ssh, which has
                // known pipe quirks. The system OpenSSH is the contract.
                #[cfg(windows)]
                let program: std::ffi::OsString = {
                    const SYS_SSH: &str = r"C:\Windows\System32\OpenSSH\ssh.exe";
                    if std::path::Path::new(SYS_SSH).is_file() {
                        SYS_SSH.into()
                    } else {
                        "ssh".into()
                    }
                };
                #[cfg(not(windows))]
                let program: std::ffi::OsString = "ssh".into();
                // Single construction site: spawn_argv owns the remote
                // command shape (incl. shell quoting); drop its leading
                // "ssh" — `program` above is the executable we spawn.
                let mut args = match run_id {
                    Some(id) => t.spawn_argv_with_run_id(cli_args, id),
                    None => t.spawn_argv(cli_args),
                };
                args.remove(0);
                (program, args)
            }
        }
    }
}

pub async fn run_control(
    executable: &Path,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    run_control_target(&CliTarget::Local(executable.to_path_buf()), argv, timeout, cancel).await
}

/// R1 (2026-10-29): long extension group ops must bypass the pooled serve.
///
/// The Python serve loop is intentionally serial, while a 13-skill group can
/// run for minutes. Keeping such an op on the sole resident session blocks
/// short UI control-plane calls (notably `runtime services`) until their
/// 30s timeout. Direct per-op transport trades one process/SSH startup for
/// isolation; every ordinary op keeps the resident pooled path.
fn is_long_extension_group_op(argv: &[String]) -> bool {
    argv.first().map(String::as_str) == Some("extensions")
        && matches!(
            argv.get(1).map(String::as_str),
            Some("skill-install") | Some("skill-update") | Some("skill-install-group") | Some("skill-update-group") | Some("module-step")
                | Some("plugin-install") | Some("plugin-update") | Some("plugin-market-add")
                | Some("skill-describe") | Some("module-plan")
        )
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ControlTransport {
    Pooled,
    Direct,
}

fn control_transport_for(target: &CliTarget, argv: &[String]) -> ControlTransport {
    if is_long_extension_group_op(argv) {
        ControlTransport::Direct
    } else if matches!(target, CliTarget::Local(_))
        && matches!(argv.first().map(String::as_str), Some("build" | "version"))
        && argv.iter().any(|a| a == "--events")
    {
        // Preserve the pre-R1 exception: Local streaming argv bypassed the
        // serve gate, while Remote control calls remained pooled.
        ControlTransport::Direct
    } else {
        ControlTransport::Pooled
    }
}

/// Dispatch the original arguments without downgrading workspace identity.
async fn dispatch_control(
    target: &CliTarget,
    argv: Vec<String>,
    input: Option<String>,
    timeout: Duration,
    cancel: CancellationToken,
    run_id: &str,
) -> Result<Envelope, WorkbenchError> {
    match control_transport_for(target, &argv) {
        ControlTransport::Direct => {
            run_control_inner(target, argv, input, timeout, cancel, run_id).await
        }
        ControlTransport::Pooled => {
            crate::serve::cli_op_target(target, &argv, input, timeout, &cancel, run_id).await
        }
    }
}

/// `run_control_target`: the transport-aware form (2.1.10 R1). Ordinary Local
/// and Remote calls ride the pooled serve connection via the generic `cli`
/// op; direct exceptions are classified once below. Shared
/// phase/run_id/trace/log plumbing applies to both transports.
pub async fn run_control_target(
    target: &CliTarget,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    let phase = argv.first().map(|s| s.as_str()).unwrap_or("cli").to_owned();
    // lifecycle-logging P1: one run_id per call — injected into a Local child
    // environment or a Remote command prefix, reused by the envelope and the
    // CLI's cli_exit log line, and carried by this app-side op line.
    let run_id = uuid::Uuid::new_v4().to_string();
    let started_op = std::time::Instant::now();
    let result = crate::trace::timed("cli", &phase, async {
        dispatch_control(target, argv, None, timeout, cancel, &run_id).await
    })
    .await;
    log_cli_op(&phase, &run_id, started_op, &result);
    result
}

/// `run_control` with a stdin payload (Stage 8e): the cc-switch provider data
/// plane carries its request document (including any API key) through the
/// child's STDIN — argv, disk and logs never see a secret.
pub async fn run_control_input(
    executable: &Path,
    argv: Vec<String>,
    input: String,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    run_control_input_target(&CliTarget::Local(executable.to_path_buf()), argv, input, timeout, cancel)
        .await
}

/// Transport-aware form of `run_control_input`. Ordinary operations on both
/// sides ride the pooled serve connection — the stdin payload travels as the
/// `cli` op's `stdin` field (argv, disk and logs never see a secret, including
/// on the local pipe). Direct exceptions mirror `run_control_target`.
pub async fn run_control_input_target(
    target: &CliTarget,
    argv: Vec<String>,
    input: String,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    let phase = argv.first().map(|s| s.as_str()).unwrap_or("cli").to_owned();
    let run_id = uuid::Uuid::new_v4().to_string();
    let started_op = std::time::Instant::now();
    let result = crate::trace::timed("cli", &phase, async {
        dispatch_control(target, argv, Some(input), timeout, cancel, &run_id).await
    })
    .await;
    log_cli_op(&phase, &run_id, started_op, &result);
    result
}

/// 2.1.11 r6→step2: the step-1 special-case provider entry (`run_serve_op_target`)
/// was FOLDED AWAY — ordinary calls now get the resident serve with zero
/// call-site changes. R1 adds a narrow direct path for streaming and long
/// extension group operations so neither can monopolize serial serve dispatch.

/// lifecycle-logging P1: the app-side line for one CLI call — best-effort,
/// allowlisted fields only (phase/duration/outcome/error_code; never argv
/// or stdin content).
fn log_cli_op(
    phase: &str,
    run_id: &str,
    started: std::time::Instant,
    result: &Result<Envelope, WorkbenchError>,
) {
    let (level, outcome, error_code) = match result {
        Ok(_) => ("info", "ok", None),
        Err(e) => ("error", "error", Some(e.code.clone())),
    };
    let mut extra = serde_json::json!({
        "phase": phase,
        "outcome": outcome,
        "duration_ms": started.elapsed().as_millis() as u64,
    });
    if let Some(code) = error_code {
        extra["error_code"] = serde_json::json!(code);
    }
    crate::logging::append_event(level, "app", "op", Some(run_id), extra);
}

/// Direct per-op spawn, no serve pool: the raw runner-IO path. Kept public
/// (test surface) for `tests/cli_runner.rs`, which drives a plain
/// `python3 -c` process — it is not an `aisc serve`, so the pooled
/// transport's ready-banner handshake can never complete against it.
/// (2.1.11 step2 routed `run_control` through the pool; these tests broke
/// on CI and the red stayed hidden behind the workbench-ci paths filter
/// until 2026-09-16 — dev pushes were docs-only for four commits.)
#[doc(hidden)]
pub async fn run_control_direct_for_tests(
    executable: &Path,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    run_control_direct_target(
        &CliTarget::Local(executable.to_path_buf()), argv, timeout, cancel,
    ).await
}

/// Read-only diagnostics can recover argparse stderr that an old serve
/// version reduces to an empty envelope.
pub(crate) async fn run_control_direct_target(
    target: &CliTarget,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    let run_id = uuid::Uuid::new_v4().to_string();
    run_control_inner(target, argv, None, timeout, cancel, &run_id).await
}

async fn run_control_inner(
    target: &CliTarget,
    argv: Vec<String>,
    input: Option<String>,
    timeout: Duration,
    cancel: CancellationToken,
    run_id: &str,
) -> Result<Envelope, WorkbenchError> {
    let (program, spawn_args) = target.spawn_pieces_with_run_id(&argv, Some(run_id));
    let mut cmd = Command::new(&program);
    cmd.args(&spawn_args);
    cmd.env("AISC_RUN_ID", run_id);
    // KI-6: the GUI process may carry a launch-time PATH snapshot without
    // Docker's bin (per-user installs register it in the USER PATH only
    // after install). Prepend the resolved docker bin dir so every docker
    // subprocess the aisc CLI spawns keeps resolving. (Remote targets spawn
    // ssh locally; their docker resolution is the remote machine's PATH.)
    #[cfg(windows)]
    if matches!(target, CliTarget::Local(_)) {
        if let Some(dir) = crate::env::docker_bin_dir() {
            let path = std::env::var("PATH").unwrap_or_default();
            cmd.env("PATH", format!("{};{}", dir.display(), path));
        }
    }
    if input.is_some() {
        cmd.stdin(Stdio::piped());
    } else {
        cmd.stdin(Stdio::null());
    }
    cmd.stdout(Stdio::piped());
    cmd.stderr(Stdio::piped());
    #[cfg(windows)]
    cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW: no console flash for piped children
    let mut child = match cmd.spawn()
    {
        Ok(c) => c,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            let what = match target {
                CliTarget::Local(p) => p.display().to_string(),
                CliTarget::Remote(_) => program.to_string_lossy().to_string(),
            };
            return Err(WorkbenchError::cli_not_found().with_detail(what));
        }
        Err(e) => {
            return Err(WorkbenchError::cli_protocol().with_detail(format!("spawn failed: {e}")));
        }
    };

    // Write the stdin payload (if any) concurrently with waiting — a blocking
    // write before the wait would deadlock on pipe-buffer limits. Dropping the
    // handle after the write closes the pipe (EOF) for the child.
    let stdin_handle = input.map(|text| {
        let mut stdin = child.stdin.take().expect("piped stdin");
        tokio::spawn(async move {
            use tokio::io::AsyncWriteExt;
            let _ = stdin.write_all(text.as_bytes()).await;
            let _ = stdin.shutdown().await;
        })
    });

    let stdout_handle = tokio::spawn(read_capped(child.stdout.take().expect("piped stdout"), MAX_STDOUT));
    let stderr_handle = tokio::spawn(read_capped(child.stderr.take().expect("piped stderr"), MAX_STDERR));

    let exit = tokio::select! {
        r = child.wait() => r,
        _ = tokio::time::sleep(timeout) => {
            let _ = child.kill().await;
            let _ = child.wait().await;
            return Err(WorkbenchError::cli_timeout());
        }
        _ = cancel.cancelled() => {
            let _ = child.kill().await;
            let _ = child.wait().await;
            return Err(WorkbenchError::cli_cancelled());
        }
    };

    let (stdout_bytes, stdout_truncated) = stdout_handle.await.unwrap_or((Vec::new(), false));
    let (stderr_bytes, _) = stderr_handle.await.unwrap_or((Vec::new(), false));
    if let Some(handle) = stdin_handle {
        let _ = handle.await;
    }

    let exit = exit.map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("wait failed: {e}")))?;
    let exit_code = exit.code();

    if stdout_truncated {
        return Err(WorkbenchError::cli_protocol().with_detail(format!(
            "stdout exceeded {} bytes",
            MAX_STDOUT
        )));
    }

    let stderr_summary = redact(&String::from_utf8_lossy(&stderr_bytes));
    parse_and_validate(&stdout_bytes, exit_code).map_err(|mut e| {
        let detail = if e.technical_detail.is_some() {
            format!("{} | stderr: {}", e.technical_detail.as_ref().unwrap(), stderr_summary)
        } else {
            format!("stderr: {stderr_summary}")
        };
        e.technical_detail = Some(detail);
        e
    })
}

/// Read up to `cap` bytes; if exceeded, keep draining to EOF (so the child can
/// exit) and return `(capped_buf, true)`.
async fn read_capped<R: AsyncRead + Unpin>(mut r: R, cap: usize) -> (Vec<u8>, bool) {
    let mut buf = Vec::new();
    let mut tmp = [0u8; 8192];
    let mut truncated = false;
    loop {
        match r.read(&mut tmp).await {
            Ok(0) => break,
            Ok(n) => {
                if !truncated {
                    if buf.len() + n <= cap {
                        buf.extend_from_slice(&tmp[..n]);
                    } else {
                        let room = cap - buf.len();
                        buf.extend_from_slice(&tmp[..room]);
                        truncated = true;
                    }
                }
            }
            Err(_) => break,
        }
    }
    (buf, truncated)
}

/// Signal a child to cancel. On Unix send SIGINT so the CLI can emit
/// `build.cancelled` and clean its Docker child group (S0.5 start_new_session +
/// killpg). On Windows there is no SIGINT equivalent for a detached process, so
/// SIGKILL via `start_kill` (no cancelled event -> transport failure, §4.1.4).
pub(crate) fn sigint_or_kill(child: &mut tokio::process::Child) {
    #[cfg(unix)]
    {
        if let Some(pid) = child.id() {
            unsafe {
                libc::kill(pid as i32, libc::SIGINT);
            }
        }
    }
    #[cfg(not(unix))]
    {
        // 2026-08-27 manual test (cancel no-op): start_kill terminates ONLY
        // the CLI — the docker.exe grandchild survives and the build runs to
        // natural completion ("cancel had no effect"). Kill the whole tree;
        // fall back to start_kill if taskkill is unavailable.
        let killed_tree = child.id().map(|pid| {
            let mut cmd = std::process::Command::new("taskkill");
            cmd.args(["/PID", &pid.to_string(), "/T", "/F"]);
            cmd.stdout(std::process::Stdio::null());
            cmd.stderr(std::process::Stdio::null());
            cmd.stdin(std::process::Stdio::null());
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                cmd.creation_flags(0x08000000 /* CREATE_NO_WINDOW */);
            }
            cmd.status().map(|s| s.success()).unwrap_or(false)
        });
        if !killed_tree.unwrap_or(false) {
            let _ = child.start_kill();
        }
    }
}

/// Run `aisc build --events` (or any JSONL-streaming command): read stdout line
/// by line, parse each as a `BuildEvent`, and forward via `event_tx`. On cancel
/// or timeout, SIGINT the child so it emits `build.cancelled` and reaps its
/// Docker child group, then drain remaining events. Returns Ok on
/// `build.complete`, Err on failed/cancelled/transport (05 §4.1).
pub async fn run_build_stream(
    executable: &Path,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
    event_tx: mpsc::Sender<BuildEvent>,
) -> Result<(), WorkbenchError> {
    run_build_stream_target(&CliTarget::Local(executable.to_path_buf()), argv, timeout, cancel, event_tx).await
}

/// Transport-aware form (2.1.10 R2c): Local = the legacy spawn bit-for-bit;
/// Remote wraps the same argv in ssh.
pub async fn run_build_stream_target(
    target: &CliTarget,
    argv: Vec<String>,
    timeout: Duration,
    cancel: CancellationToken,
    event_tx: mpsc::Sender<BuildEvent>,
) -> Result<(), WorkbenchError> {
    let (program, spawn_args) = target.spawn_pieces(&argv);
    let what = match target {
        CliTarget::Local(p) => p.display().to_string(),
        CliTarget::Remote(_) => program.to_string_lossy().to_string(),
    };
    let mut cmd = Command::new(&program);
    cmd.args(&spawn_args);
    cmd.stdin(Stdio::null());
    cmd.stdout(Stdio::piped());
    cmd.stderr(Stdio::piped());
    #[cfg(windows)]
    cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW: no console flash for piped children
    let mut child = match cmd.spawn()
    {
        Ok(c) => c,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            return Err(WorkbenchError::cli_not_found().with_detail(what));
        }
        Err(e) => {
            return Err(WorkbenchError::cli_protocol().with_detail(format!("spawn failed: {e}")));
        }
    };

    let stdout = child.stdout.take().expect("piped stdout");
    let stderr_handle = tokio::spawn(read_capped(child.stderr.take().expect("piped stderr"), MAX_STDERR));

    // Reader: parse JSONL lines, forward events, capture the terminal event.
    let tx = event_tx.clone();
    let reader_handle = tokio::spawn(async move {
        let mut reader = BufReader::new(stdout);
        let mut line = String::new();
        let mut terminal: Option<(String, Option<i32>, Option<String>, Option<String>)> = None;
        loop {
            line.clear();
            match reader.read_line(&mut line).await {
                Ok(0) => break,
                Ok(_) => {
                    let trimmed = line.trim_end();
                    if trimmed.is_empty() {
                        continue;
                    }
                    let ev = match serde_json::from_str::<BuildEvent>(trimmed) {
                        Ok(ev) => ev,
                        Err(_) => continue, // skip non-JSON line (stdout must be pure JSONL, §4.1.1)
                    };
                    let is_terminal = matches!(
                        ev.event_type.as_str(),
                        "build.complete" | "build.failed" | "build.cancelled"
                    );
                    // 2026-08-28 field report: a CLI that dies BEFORE event
                    // mode (cc-switch resolve, root location) prints a bare
                    // error ENVELOPE on stdout — parses as an event with an
                    // empty `type`. Treat it as a terminal build.failed with
                    // the envelope's real code/message instead of falling
                    // through to a generic protocol error.
                    let is_envelope = ev.event_type.is_empty() && !ev.protocol.is_empty();
                    if is_terminal || is_envelope {
                        let exit_code = ev.data.get("exit_code").and_then(|v| v.as_i64()).map(|c| c as i32);
                        let error_code = ev.data.get("error_code").and_then(|v| v.as_str()).map(str::to_string);
                        let ev_type = if is_envelope {
                            "build.failed".to_string()
                        } else {
                            ev.event_type.clone()
                        };
                        let msg = ev
                            .data
                            .get("message")
                            .and_then(|v| v.as_str())
                            .map(str::to_string);
                        terminal = Some((ev_type, exit_code, error_code, msg));
                    }
                    if tx.send(ev).await.is_err() {
                        break; // consumer gone
                    }
                }
                Err(_) => break,
            }
        }
        terminal
    });

    let exit = tokio::select! {
        r = child.wait() => r,
        _ = tokio::time::sleep(timeout) => {
            sigint_or_kill(&mut child);
            child.wait().await
        }
        _ = cancel.cancelled() => {
            sigint_or_kill(&mut child);
            child.wait().await
        }
    };

    let terminal = reader_handle.await.unwrap_or(None);
    let (stderr_bytes, _) = stderr_handle.await.unwrap_or((Vec::new(), false));
    let stderr_summary = redact(&String::from_utf8_lossy(&stderr_bytes));

    let _exit = exit.map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("wait failed: {e}")))?;

    match terminal {
        Some((t, _code, err_code, msg)) => match t.as_str() {
            "build.complete" => Ok(()),
            "build.cancelled" => Err(WorkbenchError::cli_cancelled().with_detail(stderr_summary)),
            "build.failed" => {
                let mut e = match err_code.as_deref() {
                    Some(c) => WorkbenchError::map_aisc(c),
                    None => WorkbenchError::cli_protocol(),
                };
                // The envelope/event's own message is the real diagnosis
                // (e.g. "cc-switch release resolution failed: ...").
                if let Some(m) = msg {
                    e = e.with_detail(m);
                }
                if !stderr_summary.is_empty() {
                    e = e.with_detail(stderr_summary);
                }
                Err(e)
            }
            _ => Err(WorkbenchError::cli_protocol().with_detail(format!("unknown terminal: {t}"))),
        },
        None => {
            // 2026-08-27 manual test: on Windows the tree-kill leaves no
            // terminal event (§4.1.4 — no SIGINT equivalent). A kill WE
            // initiated because the user cancelled is a CANCEL, not a
            // protocol violation; only an unexpected missing terminal is.
            if cancel.is_cancelled() {
                Err(WorkbenchError::cli_cancelled().with_detail(stderr_summary))
            } else {
                Err(WorkbenchError::cli_protocol()
                    .with_detail(format!("no terminal build event | stderr: {stderr_summary}")))
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Tauri commands
// ---------------------------------------------------------------------------

fn config_dir(app: &AppHandle) -> Result<PathBuf, WorkbenchError> {
    // Stage 7 (DATA-04): <data-root>/config (legacy app_config_dir is the
    // adoption source / fallback). See session::config_dir.
    let legacy = app.path().app_config_dir().ok();
    Ok(crate::data_root::app_state_dir(legacy.as_deref()))
}

/// Process-arg `--aisc-cli` value (S4.1.a). Managed as Tauri state so
/// negotiate/discover can outrank the saved pin without re-parsing argv.
#[derive(Default, Clone)]
pub struct CliArg(pub std::sync::Arc<std::sync::Mutex<Option<String>>>);

/// Resolve the explicit CLI path: `--aisc-cli` process arg first, else the
/// per-invocation `explicit_path` command argument.
pub fn explicit_cli_path(app: &AppHandle, explicit_path: Option<String>) -> Option<PathBuf> {
    let from_arg = app
        .try_state::<CliArg>()
        .and_then(|s| s.0.lock().ok().and_then(|g| g.clone()))
        .map(PathBuf::from);
    from_arg.or_else(|| explicit_path.map(PathBuf::from))
}

#[tauri::command]
pub async fn cli_discover(
    app: AppHandle,
    explicit_path: Option<String>,
) -> Result<DiscoveryReport, WorkbenchError> {
    let choice = selected_cli(&app, explicit_path)?;
    let report = choice.probe().await;
    Ok(DiscoveryReport::from_probe(choice.source, report))
}

impl DiscoveryReport {
    fn from_probe(source: CandidateSource, report: CapabilityReport) -> Self {
        Self {
            selected: report.required_ok.then(|| report.path.clone()),
            candidates: vec![Candidate {
                path: report.path,
                source,
                valid: report.required_ok,
                version_info: report.version_info,
                capabilities: report.capabilities,
                serve_protocol: report.serve_protocol,
                resources: report.resources,
                error: report.cli_error.or_else(|| report.error.as_ref().map(|e| e.code.clone())),
            }],
            needs_confirm: false,
            error: report.error,
        }
    }
}

#[tauri::command]
pub async fn cli_pin(app: AppHandle, path: String) -> Result<CapabilityReport, WorkbenchError> {
    let choice = CliSelection::select(explicit_cli_path(&app, None), Some(path.into()), bundled_path()?);
    choice.probe_and_pin(&config_dir(&app)?).await
}

impl CliSelection {
    async fn probe_and_pin(&self, dir: &Path) -> Result<CapabilityReport, WorkbenchError> {
        let report = self.probe().await;
        if report.required_ok && self.source != CandidateSource::Explicit {
            save_pin(dir, (!self.bundled).then_some(report.path.as_str()))?;
        }
        Ok(report)
    }
}

#[tauri::command]
pub async fn cli_clear_pin(app: AppHandle) -> Result<(), WorkbenchError> {
    save_pin(&config_dir(&app)?, None)
}

fn save_pin(dir: &Path, path: Option<&str>) -> Result<(), WorkbenchError> {
    let mut settings = Settings::load(dir).map_err(|e| WorkbenchError::settings_error().with_detail(e.to_string()))?;
    settings.set_aisc_cli_path(path);
    settings.save(dir).map_err(|e| WorkbenchError::settings_error().with_detail(e.to_string()))
}

#[tauri::command]
pub async fn negotiate_capabilities(app: AppHandle) -> Result<CapabilityReport, WorkbenchError> {
    Ok(selected_cli(&app, None)?.probe().await)
}

/// Short human label for a candidate source (diagnostic detail only). */
fn source_label(source: CandidateSource) -> &'static str {
    match source {
        CandidateSource::Explicit => "explicit",
        CandidateSource::Saved => "saved",
        CandidateSource::Sidecar => "sidecar",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    // -- 2.1.10 R1: CliTarget / SshTarget argv shapes ------------------------

    #[test]
    fn ssh_target_spawn_argv_shape() {
        let t = SshTarget {
            host: "nas-alias".into(),
            port: Some(2202),
            key_path: Some("/home/dev/.ssh/id_ed25519".into()),
            extra_args: vec!["-o".into(), "ServerAliveInterval=30".into()],
        };
        let argv = t.spawn_argv(&["ps".into(), "--format".into(), "json".into()]);
        assert_eq!(
            argv,
            vec![
                "ssh",
                "-p", "2202",
                "-i", "/home/dev/.ssh/id_ed25519",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=15",
                "-o", "ServerAliveInterval=30",
                "nas-alias",
                "aisc",
                "ps", "--format", "json",
            ]
        );
    }

    #[test]
    fn long_extension_group_ops_bypass_the_pooled_serve() {
        // R1: Python serve dispatch is intentionally serial. A multi-minute
        // group operation must not occupy the only resident control-plane
        // session until the UI's short services/list request times out.
        let local = CliTarget::Local(PathBuf::from("aisc.exe"));
        for command in ["skill-install", "skill-update", "skill-install-group", "skill-update-group", "module-step", "plugin-install", "plugin-update", "plugin-market-add", "skill-describe"] {
            assert_eq!(
                control_transport_for(
                    &local,
                    &[
                        "extensions".into(),
                        command.into(),
                        "--specs".into(),
                        "[\"a:b\"]".into(),
                    ]
                ),
                ControlTransport::Direct
            );
        }

        // Ordinary short control-plane ops keep the resident serve path.
        for argv in [
            vec!["version".into(), "--format".into(), "json".into()],
            vec!["ps".into(), "--format".into(), "json".into()],
            vec![
                "runtime".into(),
                "services".into(),
                "--format".into(),
                "json".into(),
            ],
            vec![
                "extensions".into(),
                "list".into(),
                "--kind".into(),
                "skills".into(),
            ],
        ] {
            assert_eq!(
                control_transport_for(&local, &argv),
                ControlTransport::Pooled
            );
        }
    }

    #[test]
    fn module_preflight_does_not_block_short_control_plane_calls() {
        // Ownership snapshots can read large bind-mounted skill trees. The
        // real Windows Preview took 47s and starved 30s worklog refreshes.
        // Keep its existing 120s budget, but isolate it from serial serve.
        let targets = [
            CliTarget::Local(PathBuf::from("aisc.exe")),
            CliTarget::Remote(SshTarget {
                host: "qa-host".into(), port: None, key_path: None, extra_args: vec![],
            }),
        ];
        for target in targets {
            let plan = vec!["extensions".into(), "module-plan".into(),
                "--runtime-id".into(), "qa-runtime".into(), "--format".into(), "json".into()];
            assert_eq!(control_transport_for(&target, &plan), ControlTransport::Direct);
            // Status only reads the durable journal; it does not fingerprint
            // installed assets and need not create an extra CLI process.
            for op in ["module-status", "list"] {
                assert_eq!(control_transport_for(&target, &["extensions".into(), op.into()]),
                    ControlTransport::Pooled);
            }
        }
    }

    #[test]
    fn control_transport_is_target_aware_and_remote_direct_ops_carry_run_id() {
        let remote = CliTarget::Remote(SshTarget {
            host: "nas-alias".into(),
            port: None,
            key_path: None,
            extra_args: vec![],
        });
        let local = CliTarget::Local(PathBuf::from("aisc.exe"));

        // Long group operations bypass serial serve on both targets.
        let install = vec![
            "extensions".into(),
            "skill-install-group".into(),
            "--specs".into(),
            "[\"a:b\"]".into(),
        ];
        assert_eq!(
            control_transport_for(&local, &install),
            ControlTransport::Direct
        );
        assert_eq!(
            control_transport_for(&remote, &install),
            ControlTransport::Direct
        );

        // Preserve the pre-R1 behavior: --events was direct only for Local.
        let events = vec!["build".into(), "--events".into()];
        assert_eq!(
            control_transport_for(&local, &events),
            ControlTransport::Direct
        );
        assert_eq!(
            control_transport_for(&remote, &events),
            ControlTransport::Pooled
        );

        assert_eq!(
            control_transport_for(&local, &["version".into(), "--events".into()]),
            ControlTransport::Direct
        );
        // A value that happens to look like a flag cannot bypass capability checks.
        assert_eq!(
            control_transport_for(&local, &["cc-switch".into(), "switch".into(), "--events".into()]),
            ControlTransport::Pooled
        );

        // Ordinary short control-plane calls remain pooled on both targets.
        let services = vec![
            "runtime".into(),
            "services".into(),
            "--format".into(),
            "json".into(),
        ];
        assert_eq!(
            control_transport_for(&local, &services),
            ControlTransport::Pooled
        );
        assert_eq!(
            control_transport_for(&remote, &services),
            ControlTransport::Pooled
        );

        let target = SshTarget {
            host: "nas-alias".into(),
            port: None,
            key_path: None,
            extra_args: vec![],
        };
        let argv = target.spawn_argv_with_run_id(
            &["ps".into(), "--format".into(), "json".into()],
            "01234567-89ab-cdef-0123-456789abcdef",
        );
        assert_eq!(argv[6], "AISC_RUN_ID=01234567-89ab-cdef-0123-456789abcdef");
        assert_eq!(argv[7], "aisc");
    }

    #[test]
    fn ssh_target_minimal_is_guarded_but_plain() {
        let t = SshTarget { host: "user@host".into(), port: None, key_path: None, extra_args: vec![] };
        assert_eq!(
            t.client_args(),
            vec!["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
        );
        // BatchMode=yes first-class: interactive password prompts must fail
        // fast, never hang the GUI (D-7 key-auth-only ruling).
        assert!(t.client_args().windows(2).any(|w| w == ["-o", "BatchMode=yes"]));
    }

    #[test]
    fn ssh_target_metachar_args_are_shell_quoted() {
        // R4 hand-test #7: ssh re-parses the post-host tokens through the
        // target's login shell — `?token=…` died as a zsh glob ("no matches
        // found"), and a spaced path would split. Inert tokens stay raw so
        // the pinned shapes above are byte-stable.
        let t = SshTarget { host: "nas".into(), port: None, key_path: None, extra_args: vec![] };
        let argv = t.spawn_argv(&[
            "run".into(),
            "--host-mcp-url".into(),
            "http://host.docker.internal:12773/mcp?token=abc".into(),
            "--workspace".into(),
            "/home/tv/my project".into(),
            String::new(),
        ]);
        assert_eq!(
            argv,
            vec![
                "ssh",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=15",
                "nas",
                "aisc",
                "run",
                "--host-mcp-url",
                "'http://host.docker.internal:12773/mcp?token=abc'",
                "--workspace",
                "'/home/tv/my project'",
                "''",
            ]
        );
    }

    #[test]
    fn shell_quote_unit_matrix() {
        assert_eq!(shell_quote("ps"), "ps");
        assert_eq!(shell_quote("/home/tv/x:1,2-3@4=5+6%7"), "/home/tv/x:1,2-3@4=5+6%7");
        assert_eq!(shell_quote(""), "''");
        assert_eq!(shell_quote("a b"), "'a b'");
        assert_eq!(shell_quote("~x"), "'~x'");
        assert_eq!(shell_quote("it's"), "'it'\\''s'");
        assert_eq!(shell_quote("*"), "'*'");
    }

    #[test]
    fn spaced_machine_name_survives_remote_spawn_as_one_argv_element() {
        let t = SshTarget {
            host: "box".into(),
            port: None,
            key_path: None,
            extra_args: vec![],
        };
        let argv = t.spawn_argv(&[
            "runtime".into(),
            "list".into(),
            "--machine".into(),
            "工位电脑".into(),
            "--format".into(),
            "json".into(),
        ]);
        // ssh joins the post-host tokens into one command string; the remote
        // login shell re-splits it. Quoting keeps the spaced machine one word.
        assert!(!argv.iter().any(|a| a == "工位" || a == "电脑"));
        let idx = argv.iter().position(|a| a == "--machine").unwrap();
        assert_eq!(argv[idx + 1], "'工位电脑'");
        assert_eq!(shell_quote("工位电脑"), "'工位电脑'");
    }

    #[test]
    fn cli_target_local_spawn_pieces_unchanged() {
        let exe = PathBuf::from("/pin/aisc");
        let (program, args) = CliTarget::Local(exe.clone()).spawn_pieces(&["version".into(), "--format".into(), "json".into()]);
        assert_eq!(program, std::ffi::OsString::from("/pin/aisc"));
        assert_eq!(args, vec!["version", "--format", "json"]);
    }

    #[test]
    fn cli_target_remote_spawn_pieces_lead_with_ssh() {
        let (program, args) = CliTarget::Remote(SshTarget {
            host: "box".into(), port: None, key_path: None, extra_args: vec![],
        })
        .spawn_pieces(&["doctor".into()]);
        // Mirror the production resolution: Windows pins the system OpenSSH
        // when present (the GUI PATH may front Git's msys ssh), everything
        // else spawns plain `ssh`. Was a pre-existing Windows-only red after
        // the pin landed (Linux gates stayed green) — same-batch fix.
        #[cfg(windows)]
        let program_ok = {
            const SYS_SSH: &str = r"C:\Windows\System32\OpenSSH\ssh.exe";
            std::path::Path::new(SYS_SSH).is_file() && program == std::ffi::OsString::from(SYS_SSH)
                || !std::path::Path::new(SYS_SSH).is_file() && program == std::ffi::OsString::from("ssh")
        };
        #[cfg(not(windows))]
        let program_ok = program == std::ffi::OsString::from("ssh");
        assert!(program_ok, "unexpected ssh program: {program:?}");
        assert_eq!(args.last().unwrap(), "doctor");
        // host + aisc both present, host before aisc
        let h = args.iter().position(|a| a == "box").unwrap();
        let a = args.iter().position(|a| a == "aisc").unwrap();
        assert!(h < a, "host must precede the remote aisc token");
    }

    fn caps(runtime: Option<&str>, session: Option<&str>, provider: Option<&str>, build: Option<&str>, services: Option<&str>) -> Capabilities {
        Capabilities {
            runtime: runtime.map(str::to_string),
            session: session.map(str::to_string),
            provider_status: provider.map(str::to_string),
            build_events: build.map(str::to_string),
            runtime_services: services.map(str::to_string),
        }
    }

    #[test]
    fn classify_all_present() {
        let (ok, mr, mo) = classify(&caps(
            Some(EXPECTED_RUNTIME),
            Some(EXPECTED_SESSION),
            Some(EXPECTED_PROVIDER),
            Some(EXPECTED_BUILD),
            Some(EXPECTED_RUNTIME_SERVICES),
        ));
        assert!(ok);
        assert!(mr.is_empty());
        assert!(mo.is_empty());
    }

    #[test]
    fn classify_missing_required_blocks() {
        let (ok, mr, mo) = classify(&caps(None, Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES)));
        assert!(!ok);
        assert_eq!(mr, vec!["runtime"]);
        assert!(mo.is_empty());
    }

    #[test]
    fn classify_missing_optional_does_not_block() {
        let (ok, mr, mo) = classify(&caps(Some(EXPECTED_RUNTIME), Some(EXPECTED_SESSION), None, None, Some(EXPECTED_RUNTIME_SERVICES)));
        assert!(ok);
        assert!(mr.is_empty());
        assert_eq!(mo, vec!["providerStatus", "buildEvents"]);
    }

    #[test]
    fn classify_wrong_version_is_missing() {
        let (ok, _, _) = classify(&caps(Some("aisc.runtime/v2"), Some(EXPECTED_SESSION), None, None, None));
        assert!(!ok);
    }

    // --- Stage 2 (S2.3, CLI-A03): systematic capability matrix ---

    /// (runtime, session, provider, build, services, required_ok, missing_required, missing_optional)
    const CAP_MATRIX: [(&str, Option<&str>, Option<&str>, Option<&str>, Option<&str>, Option<&str>, bool, &[&str], &[&str]); 10] = [
        // all present at v1
        ("all-v1", Some(EXPECTED_RUNTIME), Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES), true, &[], &[]),
        // runtime is required to connect, session only for session operations
        ("no-runtime", None, Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES), false, &["runtime"], &[]),
        ("no-session", Some(EXPECTED_RUNTIME), None, Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES), true, &[], &["session"]),
        // old version counts as missing (fail closed, no guessing)
        ("old-runtime", Some("aisc.runtime/v2"), Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES), false, &["runtime"], &[]),
        ("old-session", Some(EXPECTED_RUNTIME), Some("aisc.session/v2"), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES), true, &[], &["session"]),
        // optional missing does not block
        ("no-provider", Some(EXPECTED_RUNTIME), Some(EXPECTED_SESSION), None, Some(EXPECTED_BUILD), Some(EXPECTED_RUNTIME_SERVICES), true, &[], &["providerStatus"]),
        ("no-build", Some(EXPECTED_RUNTIME), Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), None, Some(EXPECTED_RUNTIME_SERVICES), true, &[], &["buildEvents"]),
        // svc-4: runtimeServices is optional; absent or wrong version degrades the UI
        ("no-services", Some(EXPECTED_RUNTIME), Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), None, true, &[], &["runtimeServices"]),
        ("old-services", Some(EXPECTED_RUNTIME), Some(EXPECTED_SESSION), Some(EXPECTED_PROVIDER), Some(EXPECTED_BUILD), Some("aisc.runtime-services/v2"), true, &[], &["runtimeServices"]),
        // everything absent
        ("all-absent", None, None, None, None, None, false, &["runtime"], &["session", "providerStatus", "buildEvents", "runtimeServices"]),
    ];

    #[test]
    fn capability_matrix_is_systematic() {
        for (name, runtime, session, provider, build, services, ok, mr, mo) in CAP_MATRIX {
            let caps = caps(runtime, session, provider, build, services);
            let (got_ok, got_mr, got_mo) = classify(&caps);
            assert_eq!(got_ok, ok, "[{name}] required_ok");
            assert_eq!(got_mr, mr, "[{name}] missing_required");
            assert_eq!(got_mo, mo, "[{name}] missing_optional");
        }
    }

    #[test]
    fn missing_required_capability_yields_stable_error_and_action() {
        // CLI-A03: a missing required capability must surface the stable
        // unsupported code + upgrade action so callers never proceed into a
        // command the CLI cannot serve (fail closed, no silent downgrade).
        use crate::error::Action;
        let body = json!({
            "meta": {"protocol": "aisc.cli/v1", "command": "version", "exit_code": 0},
            "data": {"capabilities": {"session": EXPECTED_SESSION}},
            "errors": []
        });
        let env: Envelope = serde_json::from_value(body).unwrap();
        let report = report_from_envelope(env);
        assert!(!report.required_ok, "missing runtime must not be required_ok");
        let e = report.error.expect("missing required must carry an error");
        assert_eq!(e.code, "WB_ERR_CAPABILITY_UNSUPPORTED");
        assert!(matches!(e.action, Action::UpgradeCli), "action must be UpgradeCli");
        assert!(!e.retryable);
    }

    #[test]
    fn runtime_only_cli_allows_compatible_operations() {
        let env = serde_json::from_value(serde_json::json!({
            "meta":{"protocol":"aisc.cli/v1", "command":"version", "exit_code":0},
            "errors":[], "data":{"capabilities":{"runtime":"aisc.runtime/v1"}}
        })).unwrap();
        let report = report_from_envelope(env);
        assert!(report.required_ok && report.error.is_none());
        assert!(!report.session);
    }

    #[test]
    fn full_capability_report_has_no_error() {
        let body = json!({
            "meta": {"protocol": "aisc.cli/v1", "command": "version", "exit_code": 0},
            "data": {"capabilities": {
                "runtime": EXPECTED_RUNTIME,
                "session": EXPECTED_SESSION,
                "providerStatus": EXPECTED_PROVIDER,
                "buildEvents": EXPECTED_BUILD,
            }},
            "errors": []
        });
        let env: Envelope = serde_json::from_value(body).unwrap();
        let report = report_from_envelope(env);
        assert!(report.required_ok);
        assert!(report.error.is_none());
        assert!(report.missing_required.is_empty());
    }

    #[test]
    fn parse_valid_envelope() {
        let body = json!({
            "meta": {"protocol": "aisc.cli/v1", "command": "version", "exit_code": 0,
                     "timestamp": "t", "version": "1.0", "run_id": "r"},
            "data": {"cli_version": "1.0", "capabilities": {
                "runtime": "aisc.runtime/v1", "session": "aisc.session/v1",
                "providerStatus": "aisc.provider-status/v1", "buildEvents": "aisc.build-events/v2"}},
            "errors": []
        });
        let bytes = serde_json::to_vec(&body).unwrap();
        let env = parse_and_validate(&bytes, Some(0)).expect("valid");
        assert_eq!(env.meta.command, "version");
    }

    #[test]
    fn parse_bad_json_is_protocol_error() {
        let err = parse_and_validate(b"not json", Some(0)).unwrap_err();
        assert_eq!(err.code, "WB_ERR_CLI_PROTOCOL");
    }

    #[test]
    fn parse_wrong_protocol_is_protocol_error() {
        let body = json!({"meta": {"protocol": "other", "command": "x", "exit_code": 0}, "data": null, "errors": []});
        let err = parse_and_validate(&serde_json::to_vec(&body).unwrap(), Some(0)).unwrap_err();
        assert_eq!(err.code, "WB_ERR_CLI_PROTOCOL");
    }

    #[test]
    fn parse_exit_code_mismatch_is_protocol_error() {
        let body = json!({"meta": {"protocol": "aisc.cli/v1", "command": "x", "exit_code": 0}, "data": null, "errors": []});
        let err = parse_and_validate(&serde_json::to_vec(&body).unwrap(), Some(2)).unwrap_err();
        assert_eq!(err.code, "WB_ERR_CLI_PROTOCOL");
    }

    #[test]
    fn discovery_report_carries_source_path_version_caps() {
        // CLI-A04: the discovery result exposes absolute path, source, version
        // and capabilities so the UI can render where the CLI came from.
        let body = json!({
            "meta": {"protocol": "aisc.cli/v1", "command": "version", "exit_code": 0},
            "data": {"cli_version": "2.1.5.dev0", "capabilities": {
                "runtime": EXPECTED_RUNTIME,
                "session": EXPECTED_SESSION,
                "providerStatus": EXPECTED_PROVIDER,
                "buildEvents": EXPECTED_BUILD,
            }},
            "errors": []
        });
        let env: Envelope = serde_json::from_value(body).unwrap();
        let mut probe = report_from_envelope(env);
        probe.path = "/abs/aisc".into();
        let report = DiscoveryReport::from_probe(CandidateSource::Explicit, probe);
        assert_eq!(report.selected.as_deref(), Some("/abs/aisc"));
        let c = report.candidates.into_iter().next().unwrap();
        assert!(c.valid);
        assert_eq!(c.path, "/abs/aisc");
        assert_eq!(c.source, CandidateSource::Explicit);
        assert_eq!(c.version_info.unwrap().cli_version.as_deref(), Some("2.1.5.dev0"));
        assert_eq!(c.capabilities["runtime"], EXPECTED_RUNTIME);
        assert_eq!(c.error, None);
    }

    #[test]
    fn discovery_report_surfaces_error_code() {
        // A CLI that answers with a stable error code is invalid + surfaced,
        // never silently treated as OK (fail closed).
        let body = json!({
            "meta": {"protocol": "aisc.cli/v1", "command": "version", "exit_code": 1},
            "data": null,
            "errors": [{"code": "AISC_ERR_CAPABILITY_UNSUPPORTED", "message": "x"}]
        });
        let env: Envelope = serde_json::from_value(body).unwrap();
        let report = DiscoveryReport::from_probe(CandidateSource::Saved, report_from_envelope(env));
        assert!(report.selected.is_none());
        assert!(report.error.is_some());
        let c = report.candidates.into_iter().next().unwrap();
        assert!(!c.valid);
        assert_eq!(c.error.as_deref(), Some("AISC_ERR_CAPABILITY_UNSUPPORTED"));
        assert!(c.version_info.is_none());
        assert!(c.capabilities.is_null());
    }

    #[test]
    fn sidecar_lookup_finds_file_named_with_triple() {
        let dir = tempfile::tempdir().unwrap();
        let triple = env!("AISC_TARGET_TRIPLE");
        let name = format!("aisc-{triple}");
        let file = dir.path().join(if cfg!(windows) { format!("{name}.exe") } else { name.clone() });
        std::fs::write(&file, b"x").unwrap();
        let found = sidecar_candidate_in(dir.path());
        assert_eq!(found.as_deref(), Some(file.as_path()));
        std::fs::write(dir.path().join("wg-transcode.ps1"), b"").unwrap();
        assert!(sidecar_candidate_in(dir.path()).is_none());
    }

    #[test]
    fn sidecar_lookup_finds_base_name() {
        // tauri-bundler 2.9.x installs the externalBin sidecar under its base
        // name (triple stripped): `aisc` / `aisc.exe` next to the main binary.
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join(if cfg!(windows) { "aisc.exe" } else { "aisc" });
        std::fs::write(&file, b"x").unwrap();
        let found = sidecar_candidate_in(dir.path());
        assert_eq!(found.as_deref(), Some(file.as_path()));
    }

    #[test]
    fn sidecar_lookup_none_when_absent() {
        let dir = tempfile::tempdir().unwrap();
        assert!(sidecar_candidate_in(dir.path()).is_none());
    }

    #[test]
    fn selection_keeps_missing_override_and_never_scans_path() {
        let dir = tempfile::tempdir().unwrap();
        let explicit = dir.path().join("missing.exe");
        let saved = dir.path().join("external.exe");
        let bundled = dir.path().join("aisc.exe");
        let choice = CliSelection::select(Some(explicit.clone()), Some(saved.clone()), bundled.clone());
        assert_eq!(choice.path, explicit);
        assert_eq!(choice.source, CandidateSource::Explicit);
        let choice = CliSelection::select(None, Some(saved.clone()), bundled.clone());
        assert_eq!(choice.path, saved);
        assert_eq!(choice.source, CandidateSource::Saved);
        for pin in [None, Some(bundled.clone())] {
            let choice = CliSelection::select(None, pin, bundled.clone());
            assert_eq!(choice.path, bundled);
            assert_eq!(choice.source, CandidateSource::Sidecar);
        }
    }

    #[tokio::test]
    async fn selected_cli_reports_broken_resources_before_spawn() {
        let dir = tempfile::tempdir().unwrap();
        let exe = dir.path().join("aisc.exe");
        let choice = CliSelection::select(None, None, exe.clone());
        let report = choice.probe().await;
        assert!(!report.required_ok);
        assert!(report.error.unwrap().message.contains("修复"));
        let choice = CliSelection::select(None, Some(exe.clone()), dir.path().join("other.exe"));
        std::fs::write(&exe, b"not a CLI").unwrap();
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&exe, std::fs::Permissions::from_mode(0o700)).unwrap();
        }
        let root = dir.path().join("aisc-bundle");
        std::fs::create_dir(&root).unwrap();
        std::fs::write(root.join("manifest.json"), b"{}").unwrap();
        let report = choice.probe().await;
        assert_eq!(report.resources, "mismatch");
        assert!(report.error.unwrap().technical_detail.unwrap().contains("manifest.json"));
    }

    #[test]
    fn candidate_inventory_detects_corruption_with_unchanged_version() {
        let dir = tempfile::tempdir().unwrap();
        let inventory = r#"{"resources":{"aisc.exe":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}}"#;
        let file = dir.path().join("aisc.exe");
        std::fs::write(&file, b"abc").unwrap();
        verify_inventory(dir.path(), inventory).unwrap();
        std::fs::write(&file, b"abd").unwrap();
        assert!(verify_inventory(dir.path(), inventory).unwrap_err().contains("aisc.exe"));
    }

    #[tokio::test]
    #[ignore = "requires isolated AISC_TEST_CLI from this checkout"]
    async fn selected_cli_uses_real_serve_and_reports_matching_resources() {
        let dir = tempfile::tempdir().unwrap();
        let exe = PathBuf::from(std::env::var_os("AISC_TEST_CLI").unwrap());
        let choice = CliSelection::select(Some(exe.clone()), Some(dir.path().join("absent.exe")), dir.path().join("aisc.exe"));
        let report = choice.probe().await;
        assert!(report.required_ok, "{:?}", report.error);
        assert_eq!(report.source, Some(CandidateSource::Explicit));
        assert_eq!(Path::new(&report.path), exe.canonicalize().unwrap());
        assert_eq!(report.resources, "matched");
        assert_eq!(report.serve_protocol, Some(4));
        assert_eq!(report.capabilities["runtime"], "aisc.runtime/v1");
        assert_eq!(report.version_info.unwrap().cli_version.unwrap(), include_str!("../../../src/aisc/VERSION").trim());
        crate::serve::drain_pool().await;
    }

    #[tokio::test]
    #[ignore = "requires isolated AISC_TEST_CLI from this checkout"]
    async fn saved_cli_survives_restart_until_cleared() {
        let dir = tempfile::tempdir().unwrap();
        let exe = PathBuf::from(std::env::var_os("AISC_TEST_CLI").unwrap());
        let missing = dir.path().join("missing.exe");
        let pin = CliSelection::select(None, Some(exe.clone()), missing.clone());
        let report = pin.probe_and_pin(dir.path()).await.unwrap();
        assert!(report.required_ok, "{:?}", report.error);
        crate::serve::drain_pool().await;
        let explicit = selection_from_config(dir.path(), Some(missing.clone()), missing.clone()).unwrap();
        assert!(!explicit.probe().await.required_ok);
        let saved = selection_from_config(dir.path(), None, missing.clone()).unwrap();
        let report = saved.probe().await;
        assert!(report.required_ok, "{:?}", report.error);
        assert_eq!(report.source, Some(CandidateSource::Saved));
        assert_eq!(Path::new(&report.path), exe.canonicalize().unwrap());
        save_pin(dir.path(), None).unwrap();
        crate::serve::drain_pool().await;
        let sidecar = selection_from_config(dir.path(), None, missing).unwrap();
        assert_eq!(sidecar.source, CandidateSource::Sidecar);
        assert!(!sidecar.probe().await.required_ok);
    }

    // --- Stage 0 (S0.4, B-R04): resource budgets and truncation semantics ---

    #[tokio::test]
    async fn read_capped_truncates_at_cap_and_drains() {
        let data: Vec<u8> = (0u8..=255).collect();
        let mut reader = &data[..];
        let (buf, truncated) = read_capped(&mut reader, 8).await;
        assert_eq!(buf.len(), 8);
        assert!(truncated, "overflow must be observable");
    }

    #[tokio::test]
    async fn read_capped_passes_through_under_cap() {
        let mut reader = &b"hello"[..];
        let (buf, truncated) = read_capped(&mut reader, 64).await;
        assert_eq!(buf, b"hello");
        assert!(!truncated);
    }

    #[tokio::test]
    async fn read_capped_empty_input() {
        let mut reader = &b""[..];
        let (buf, truncated) = read_capped(&mut reader, 8).await;
        assert!(buf.is_empty());
        assert!(!truncated);
    }

    #[test]
    fn control_plane_budget_is_stable() {
        // S0.4 (B-R04): freeze control-plane caps so a future change is a
        // deliberate, reviewed adjustment rather than a silent growth.
        assert_eq!(MAX_STDOUT, 8 * 1024 * 1024);
        assert_eq!(MAX_STDERR, 64 * 1024);
    }
}
