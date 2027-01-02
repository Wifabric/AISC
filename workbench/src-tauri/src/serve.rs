//! 2.1.10 R1/R2 (D-7/D-8): the client half of `aisc serve --stdio`.
//!
//! One long-lived serve connection: spawn (direct or wrapped in `ssh`), read
//! the ready banner (protocol handshake), then a **resident reader task**
//! fans every incoming frame out — result frames to the pending request's
//! oneshot, `pty.*` stream frames to the per-sid route — while writes
//! (requests AND stream control) share one stdin lock. R1's strictly-serial
//! client is gone; requests and PTY streams now multiplex a single session.
//!
//! Version pairing note: unlike VS Code's commit-equality match (its server
//! and client share one build tree), AISC's compatibility surface is the
//! envelope protocol + capabilities — the banner's `cli_version` is recorded
//! for display/diagnosis, `serve_protocol` is the hard gate.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tokio::io::{AsyncBufReadExt, AsyncRead, AsyncWrite, AsyncWriteExt, BufReader};
use tokio::process::{Child, ChildStdin, Command};
use tokio::sync::{mpsc, oneshot};
use tokio_util::sync::CancellationToken;

use crate::cli::{CliTarget, Envelope, SshTarget};
use crate::error::WorkbenchError;

/// Serve wire protocol this client speaks (must equal the Python side's
/// `SERVE_PROTOCOL`). v1.4 (PTY stream timeout/EINTR fix + session fork semantics); the bump
/// 3→4 is a hard pairing — a mismatch is an "upgrade the remote aisc" error,
/// never a silent per-op-ssh fallback (user ruling 2026-09-09).
pub const SERVE_PROTOCOL: u64 = 4;

/// The `ready` banner — the session's handshake.
#[derive(Debug, Clone, PartialEq, serde::Deserialize)]
pub struct ReadyBanner {
    #[serde(default)]
    pub serve_protocol: u64,
    #[serde(default)]
    pub cli_version: String,
    /// v1.3: the remote home directory — anchors the remote browser (F2-B).
    #[serde(default)]
    pub home: Option<String>,
    #[serde(default)]
    pub capabilities: serde_json::Value,
}

impl Default for ReadyBanner {
    fn default() -> Self {
        ReadyBanner { serve_protocol: 0, cli_version: String::new(), home: None, capabilities: serde_json::Value::Null }
    }
}

// Existing protocol-4 operations only. Unknown keys are additive. An absent
// or unrecognised value never authorises a protected operation.
const SWITCH: (&str, &str) = ("providerSwitch", "aisc.provider-switch/v1");
const ISOLATION: (&str, &str) = ("providerIsolation", "aisc.provider-isolation/v1");
const PROVIDER: (&str, &str) = ("providerConfig", "aisc.provider-config/v1");
const HOST_PROXY: (&str, &str) = ("hostProxyForwarding", "aisc.host-proxy-forwarding/v1");
const NETWORK: (&str, &str) = ("networkConfig", "aisc.network-config/v1");
const SESSION: (&str, &str) = ("session", crate::cli::EXPECTED_SESSION);
const RESUME: (&str, &str) = ("sessionResume", "aisc.session-resume/v1");
const MACHINE: (&str, &str) = ("workspaceMachine", "aisc.workspace-machine/v1");

impl ReadyBanner {
    pub fn restricted(&self) -> Vec<&'static str> {
        [PROVIDER, ISOLATION, SWITCH, NETWORK, RESUME, MACHINE, SESSION].into_iter()
            .filter_map(|(key, value)| (self.capabilities[key] != value).then_some(key))
            .collect()
    }

    /// Bare lifecycle operations carry no network flag. The snapshot must
    /// come from the very connection that will receive the operation.
    pub(crate) fn check_runtime_target(
        &self, action: &str, local: bool, runtime: &str, workspace: &str,
        snapshot: &serde_json::Value,
    ) -> Result<(), WorkbenchError> {
        use crate::target::workspace_target_key;
        let invalid = || WorkbenchError::map_aisc("AISC_ERR_NETWORK_INVALID");
        if snapshot["runtime_id"] != runtime || snapshot["stale"] == true {
            return Err(invalid());
        }
        // A missing Docker container may still have a registered host grant.
        // Only an absent runtime on both sides is an idempotent no-op.
        if snapshot["state"] == "not_found" && snapshot["registry_state"] == "not_found"
            && snapshot["config"]["network"] != "host_proxy" && matches!(action, "remove" | "stop")
        {
            return Ok(());
        }
        let config = &snapshot["config"];
        let observed = config["workspace"].as_str().ok_or_else(invalid)?;
        if observed.is_empty() || workspace_target_key(observed) != workspace_target_key(workspace) {
            return Err(invalid());
        }
        match config["network"].as_str() {
            Some("proxy") if action == "nodes" && snapshot["state"] == "running" => Ok(()),
            _ if action == "nodes" => Err(invalid()),
            Some("direct" | "proxy") => Ok(()),
            Some("host_proxy") if local => {
                if self.capabilities[HOST_PROXY.0] != HOST_PROXY.1 {
                    let mut err = WorkbenchError::capability_unsupported();
                    err.message = "当前 CLI 连接缺少 hostProxyForwarding。".into();
                    return Err(err);
                }
                Ok(())
            }
            _ => Err(invalid()),
        }
    }

    /// Check the actual peer for every request, including dedicated PTY
    /// sessions. Never infer support from the local pin or version number.
    pub fn check_operation(&self, op: &str, args: &serde_json::Value) -> Result<(), WorkbenchError> {
        let mut missing = Vec::new();
        let mut require = |(name, expected)| {
            if self.capabilities.get(name).and_then(|v| v.as_str()) != Some(expected) {
                missing.push(name);
            }
        };
        if op == "session.open" {
            require(SESSION);
            if args["agent"] != "bash" {
                require(PROVIDER);
                require(ISOLATION);
            }
            if !args["resume_conversation_id"].is_null() || args["fork_session"] == true {
                require(RESUME);
                require(SWITCH);
            }
        } else if op == "cli" {
            let argv = args["argv"].as_array().map(Vec::as_slice).unwrap_or_default();
            let word = |i: usize| argv.get(i).and_then(|v| v.as_str()).unwrap_or("");
            let flag = |key: &str| argv.iter().filter_map(|v| v.as_str())
                .any(|v| v.split('=').next() == Some(key));
            if matches!((word(0), word(1)), ("runtime", "preflight" | "start" | "restart"))
                && argv.iter().enumerate().any(|(i, _)| word(i) == "--network=host_proxy"
                    || (word(i) == "--network" && word(i + 1) == "host_proxy"))
            {
                require(HOST_PROXY);
            }
            if flag("--machine") {
                require(MACHINE);
            }
            match (word(0), word(1), word(2)) {
                ("cc-switch", "list" | "templates", _) if !flag("--reveal-id") => {}
                ("session", "open", _) => {
                    require(SESSION);
                    if flag("--resume-id") || flag("--fork-session") {
                        require(RESUME);
                        require(SWITCH);
                    }
                    if !argv.iter().enumerate().any(|(i, _)| word(i) == "--agent=bash"
                        || (word(i) == "--agent" && word(i + 1) == "bash")) {
                        require(PROVIDER);
                        require(ISOLATION);
                    }
                }
                ("session", _, _) => require(SESSION),
                ("cc-switch", "switch" | "routing" | "new-thread", _) => {
                    require(PROVIDER);
                    require(ISOLATION);
                    let request = args["stdin"].as_str()
                        .and_then(|s| serde_json::from_str::<serde_json::Value>(s).ok());
                    if word(1) != "routing" || !request.as_ref().is_some_and(|body| body["action"] == "get") {
                        require(SWITCH);
                    }
                    if word(1) == "routing" && request.is_some_and(|body| body["action"] == "switch-check") {
                        require(SESSION);
                        require(RESUME);
                    }
                }
                ("work-record", "delete", _) | ("conversation", "import" | "delete" | "rename" | "read", _)
                    if word(1) != "read" || flag("--markdown-cursor") || flag("--markdown") => {
                    require(("conversationInput", "aisc.conversation-input/v1"));
                    require(("conversationPaging", "aisc.conversation-paging/v1"));
                }
                ("provider", "current", _) => {}
                ("provider" | "cc-switch", _, _) => {
                    require(PROVIDER);
                    require(ISOLATION);
                }
                ("network", "nodes", "list") | ("network", "subscription", "show") => {}
                ("network", _, _) => require(NETWORK),
                // Startup restores selected routes before the first tab opens.
                ("runtime", "start" | "restart", _) => {
                    require(NETWORK);
                    require(ISOLATION);
                }
                _ => {}
            }
        }
        if missing.is_empty() {
            return Ok(());
        }
        let mut err = WorkbenchError::capability_unsupported();
        err.message = format!("目标 CLI 缺少 {}，请升级目标 CLI 或切换兼容版本", missing.join("、"));
        Err(err)
    }
}

/// One frame from the serve process (`type`-tagged). `pty.*` frames are the
/// R2 stream plane; the generic `event` frame stays reserved for R3+.
#[derive(Debug, Clone, serde::Deserialize)]
#[serde(tag = "type")]
pub enum ServeFrame {
    #[serde(rename = "ready")]
    Ready {
        #[serde(default)]
        serve_protocol: u64,
        #[serde(default)]
        cli_version: String,
        #[serde(default)]
        home: Option<String>,
        #[serde(default)]
        capabilities: serde_json::Value,
    },
    #[serde(rename = "result")]
    Result {
        id: Option<String>,
        ok: bool,
        #[serde(default)]
        envelope: Option<Envelope>,
        #[serde(default)]
        error: Option<String>,
    },
    #[serde(rename = "log")]
    Log {
        #[serde(default)]
        level: String,
        #[serde(default)]
        line: String,
    },
    #[serde(rename = "event")]
    Event {
        #[serde(default)]
        event: String,
        #[serde(default)]
        data: serde_json::Value,
    },
    #[serde(rename = "pty.output")]
    PtyOutput {
        sid: String,
        data: String,
    },
    #[serde(rename = "pty.exit")]
    PtyExit {
        sid: String,
        #[serde(default)]
        exit_code: Option<i64>,
        #[serde(default)]
        error: Option<String>,
    },
}

/// A decoded stream frame routed to a subscribed PTY (base64 already undone).
#[derive(Debug, Clone)]
pub enum PtyStreamFrame {
    Output { sid: String, data: Vec<u8> },
    Exit { sid: String, exit_code: Option<i32>, error: Option<String> },
}

/// What a pending request resolves to.
#[derive(Debug)]
enum ServeOutcome {
    Ok(Envelope),
    Failed(String),
}

/// Client → serve frames.
#[derive(serde::Serialize)]
#[serde(tag = "type")]
enum ClientFrame<'a> {
    #[serde(rename = "request")]
    Request { id: &'a str, op: &'a str, args: &'a serde_json::Value },
    #[serde(rename = "pty.input")]
    PtyInput { sid: &'a str, data: &'a str },
    #[serde(rename = "pty.resize")]
    PtyResize { sid: &'a str, cols: u16, rows: u16 },
    #[serde(rename = "pty.kill")]
    PtyKill { sid: &'a str },
}

// ---------------------------------------------------------------------------
// Wire-level helpers (stream-generic: the protocol is testable against
// tokio::io::duplex without spawning anything).

/// Read one JSON frame line. `None` = clean EOF (the session went away).
/// Blank lines are skipped (keepalive/noise) via the loop — no recursion.
async fn read_frame<R: AsyncRead + Unpin>(
    reader: &mut BufReader<R>,
) -> Result<Option<ServeFrame>, WorkbenchError> {
    loop {
        let mut line = String::new();
        let n = reader
            .read_line(&mut line)
            .await
            .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("serve read: {e}")))?;
        if n == 0 {
            return Ok(None);
        }
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        return serde_json::from_str(trimmed)
            .map(Some)
            .map_err(|e| {
                WorkbenchError::cli_protocol().with_detail(format!("serve frame decode: {e}"))
            });
    }
}

/// Write one client frame and flush.
async fn write_frame<W: AsyncWrite + Unpin>(
    writer: &mut W,
    frame: &ClientFrame<'_>,
) -> Result<(), WorkbenchError> {
    let line = serde_json::to_string(frame)
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("serve encode: {e}")))?;
    let io = async {
        writer.write_all(line.as_bytes()).await?;
        writer.write_all(b"\n").await?;
        writer.flush().await
    };
    io.await
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("serve write: {e}")))
}

// ---------------------------------------------------------------------------
// The session.

pub struct ServeSession {
    pub(crate) cli_report: std::sync::OnceLock<crate::cli::CapabilityReport>,
    child: Arc<tokio::sync::Mutex<Child>>,
    stdin: Arc<tokio::sync::Mutex<ChildStdin>>,
    banner: ReadyBanner,
    pending: Arc<Mutex<HashMap<String, oneshot::Sender<ServeOutcome>>>>,
    pty_routes: Arc<Mutex<HashMap<String, mpsc::UnboundedSender<PtyStreamFrame>>>>,
    event_routes: Arc<Mutex<HashMap<String, Vec<mpsc::UnboundedSender<serde_json::Value>>>>>,
    seq: AtomicU64,
    _reader: tokio::task::JoinHandle<()>,
}

fn spawn(target: &CliTarget, cli_args: &[String]) -> Command {
    // Reuse CliTarget::spawn_pieces so ssh options/stdin conventions stay in
    // exactly one place (R1b).
    let (program, args) = target.spawn_pieces(cli_args);
    let mut cmd = Command::new(&program);
    cmd.args(&args)
        .stdin(std::process::Stdio::piped())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::piped());
    // 2.1.11 step2: secondary UTF-8 hardening for the serve child (the
    // PRIMARY fix is server-side — serve.py `_frame` ASCII-escapes every
    // frame and reconfigures its stdio to UTF-8, making the wire
    // locale-immune). Belt for any non-protocol text the child prints.
    // The app-level `ensure_sidecar_utf8()` (#61) only covers production by
    // inheritance — the cargo test binary proved that gap.
    cmd.env("PYTHONUTF8", "1");
    // KI-6 (same fix as run_control_inner): a local serve process docker-execs
    // into runtime containers for provider ops — without Docker's bin dir
    // prepended, those children fail to resolve `docker` when the GUI
    // process's PATH snapshot lacks it (per-user installs).
    #[cfg(windows)]
    if matches!(target, CliTarget::Local(_)) {
        if let Some(dir) = crate::env::docker_bin_dir() {
            let path = std::env::var("PATH").unwrap_or_default();
            cmd.env("PATH", format!("{};{}", dir.display(), path));
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

impl ServeSession {
    /// Direct local spawn (PoC/testing: the serve process on THIS machine).
    pub async fn spawn_local(aisc: &Path) -> Result<Self, WorkbenchError> {
        Self::start(CliTarget::Local(aisc.to_path_buf())).await
    }

    /// Remote spawn: `ssh <target…> aisc serve --stdio` — the transport the
    /// Workbench uses for real machines.
    pub async fn spawn_ssh(t: &SshTarget) -> Result<Self, WorkbenchError> {
        Self::start(CliTarget::Remote(t.clone())).await
    }

    async fn start(target: CliTarget) -> Result<Self, WorkbenchError> {
        Self::start_for(&target).await
    }

    /// Shared spawn path (also used by pty.rs's `spawn_serve_pty_session`).
    pub(crate) async fn start_for(target: &CliTarget) -> Result<Self, WorkbenchError> {
        let mut child = spawn(target, &["serve".into(), "--stdio".into()])
            .kill_on_drop(true)
            .spawn()
            .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("serve spawn: {e}")))?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| WorkbenchError::cli_protocol().with_detail("serve stdin"))?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| WorkbenchError::cli_protocol().with_detail("serve stdout"))?;

        let pending: Arc<Mutex<HashMap<String, oneshot::Sender<ServeOutcome>>>> =
            Arc::new(Mutex::new(HashMap::new()));
        let pty_routes: Arc<Mutex<HashMap<String, mpsc::UnboundedSender<PtyStreamFrame>>>> =
            Arc::new(Mutex::new(HashMap::new()));
        let event_routes: Arc<
            Mutex<HashMap<String, Vec<mpsc::UnboundedSender<serde_json::Value>>>>,
        > = Arc::new(Mutex::new(HashMap::new()));

        // Handshake BEFORE the resident reader owns the stream.
        let mut reader = BufReader::new(stdout);
        let banner = tokio::time::timeout(Duration::from_secs(30), Self::handshake(&mut reader))
            .await.map_err(|_| WorkbenchError::cli_timeout())??;

        // Resident reader: fan every frame out until EOF.
        let reader_pending = Arc::clone(&pending);
        let reader_routes = Arc::clone(&pty_routes);
        let reader_events = Arc::clone(&event_routes);
        let reader_task = tokio::spawn(async move {
            loop {
                let frame = match read_frame(&mut reader).await {
                    Ok(Some(f)) => f,
                    Ok(None) | Err(_) => break,
                };
                match frame {
                    ServeFrame::Result { id, ok, envelope, error } => {
                        if let Some(id) = id {
                            let tx = reader_pending.lock().ok().and_then(|mut m| m.remove(&id));
                            if let Some(tx) = tx {
                                let outcome = match (ok, envelope) {
                                    (true, Some(env)) => ServeOutcome::Ok(env),
                                    (true, None) => {
                                        ServeOutcome::Failed("result missing envelope".into())
                                    }
                                    (false, _) => {
                                        ServeOutcome::Failed(error.unwrap_or_else(|| "serve op failed".into()))
                                    }
                                };
                                let _ = tx.send(outcome);
                            }
                        }
                    }
                    ServeFrame::PtyOutput { sid, data } => {
                        let route = reader_routes.lock().ok().and_then(|m| m.get(&sid).cloned());
                        if let Some(tx) = route {
                            match base64_decode(&data) {
                                Ok(bytes) => {
                                    let _ = tx.send(PtyStreamFrame::Output { sid, data: bytes });
                                }
                                Err(e) => {
                                    let _ = tx.send(PtyStreamFrame::Exit {
                                        sid,
                                        exit_code: None,
                                        error: Some(format!("bad pty.output base64: {e}")),
                                    });
                                }
                            }
                        }
                    }
                    ServeFrame::PtyExit { sid, exit_code, error } => {
                        let route = reader_routes.lock().ok().and_then(|mut m| m.remove(&sid));
                        if let Some(tx) = route {
                            let _ = tx.send(PtyStreamFrame::Exit {
                                sid,
                                exit_code: exit_code.map(|c| c as i32),
                                error,
                            });
                        }
                    }
                    ServeFrame::Event { event, data } => {
                        // R3 (D-9): fs.change and friends fan out to every
                        // subscriber of that event name.
                        if let Ok(map) = reader_events.lock() {
                            if let Some(subs) = map.get(&event) {
                                for tx in subs {
                                    let _ = tx.send(data.clone());
                                }
                            }
                        }
                    }
                    ServeFrame::Log { .. } => {}
                    // A CLI upgraded in place can exec a different peer. Its
                    // next request must use a new, independently checked banner.
                    ServeFrame::Ready { .. } => break,
                }
            }
            // Session gone: fail every pending request and close every route.
            if let Ok(mut m) = reader_pending.lock() {
                for (_, tx) in m.drain() {
                    let _ = tx.send(ServeOutcome::Failed("serve session closed".into()));
                }
            }
            if let Ok(mut m) = reader_routes.lock() {
                m.clear(); // dropping the senders closes the receivers
            }
        });

        Ok(ServeSession {
            cli_report: Default::default(),
            child: Arc::new(tokio::sync::Mutex::new(child)),
            stdin: Arc::new(tokio::sync::Mutex::new(stdin)),
            banner,
            pending,
            pty_routes,
            event_routes,
            seq: AtomicU64::new(0),
            _reader: reader_task,
        })
    }

    /// Read the ready banner and gate on `serve_protocol`.
    async fn handshake<R: AsyncRead + Unpin>(reader: &mut BufReader<R>) -> Result<ReadyBanner, WorkbenchError> {
        let frame = read_frame(reader)
            .await?
            .ok_or_else(|| WorkbenchError::cli_protocol().with_detail("serve closed before ready"))?;
        match frame {
            ServeFrame::Ready { serve_protocol, cli_version, home, capabilities } => {
                if serve_protocol != SERVE_PROTOCOL {
                    return Err(WorkbenchError::cli_protocol().with_detail(format!(
                        "serve protocol mismatch: client {SERVE_PROTOCOL}, remote \
                         {serve_protocol} — upgrade the aisc CLI on the target machine"
                    )));
                }
                Ok(ReadyBanner { serve_protocol, cli_version, home, capabilities })
            }
            _ => Err(WorkbenchError::cli_protocol().with_detail(
                "serve first frame was not ready",
            )),
        }
    }

    pub fn banner(&self) -> &ReadyBanner {
        &self.banner
    }

    fn next_id(&self) -> String {
        format!("wb{}", self.seq.fetch_add(1, Ordering::Relaxed) + 1)
    }

    pub(crate) fn check_operation(&self, op: &str, args: &serde_json::Value) -> Result<(), WorkbenchError> {
        self.banner.check_operation(op, args)?;
        // Never let a ready banner override an incompatible version response.
        if (op == "session.open" || (op == "cli" && args["argv"][0] == "session"))
            && self.cli_report.get().is_some_and(|report| !report.session)
        {
            let mut err = WorkbenchError::capability_unsupported();
            err.message = "目标 CLI 缺少 session，请升级目标 CLI 或切换兼容版本".into();
            return Err(err);
        }
        Ok(())
    }

    /// Round-trip one op. Concurrent with PTY streams — the resident reader
    /// routes frames, so a long-lived stream never starves a request.
    pub async fn request(
        &self,
        op: &str,
        args: &serde_json::Value,
        timeout: Duration,
        cancel: &CancellationToken,
    ) -> Result<Envelope, WorkbenchError> {
        if self._reader.is_finished() {
            return Err(WorkbenchError::cli_protocol().with_detail("serve session closed"));
        }
        self.check_operation(op, args)?;
        let id = self.next_id();
        let (tx, rx) = oneshot::channel();
        if let Ok(mut m) = self.pending.lock() {
            m.insert(id.clone(), tx);
        }
        {
            let mut stdin = self.stdin.lock().await;
            let wire = crate::conversation::conversation_request(&self.banner, op, args);
            if let Err(e) = write_frame(&mut *stdin, &ClientFrame::Request { id: &id, op, args: &wire }).await {
                if let Ok(mut m) = self.pending.lock() {
                    m.remove(&id);
                }
                return Err(e);
            }
        }
        let outcome = tokio::select! {
            r = rx => r.map_err(|_| {
                WorkbenchError::cli_protocol().with_detail("serve reader dropped the request")
            })?,
            _ = tokio::time::sleep(timeout) => {
                if let Ok(mut m) = self.pending.lock() {
                    m.remove(&id);
                }
                return Err(WorkbenchError::cli_timeout());
            }
            _ = cancel.cancelled() => {
                if let Ok(mut m) = self.pending.lock() {
                    m.remove(&id);
                }
                return Err(WorkbenchError::cli_cancelled());
            }
        };
        match outcome {
            ServeOutcome::Ok(mut env) => {
                if let Some(data) = env.data.as_mut() {
                    crate::conversation::adapt_conversation_result(&self.banner, op, args, data);
                }
                Ok(env)
            }
            ServeOutcome::Failed(msg) => {
                Err(WorkbenchError::cli_protocol().with_detail(msg))
            }
        }
    }

    /// Subscribe to one PTY's stream frames (the sid the client will open).
    /// The receiver closes when the session exits or the PTY exits.
    pub fn subscribe_pty(&self, sid: &str) -> mpsc::UnboundedReceiver<PtyStreamFrame> {
        let (tx, rx) = mpsc::unbounded_channel();
        if let Ok(mut m) = self.pty_routes.lock() {
            m.insert(sid.to_string(), tx);
        }
        rx
    }

    pub async fn pty_input(&self, sid: &str, bytes: &[u8]) -> Result<(), WorkbenchError> {
        let data = base64_encode(bytes);
        let mut stdin = self.stdin.lock().await;
        write_frame(&mut *stdin, &ClientFrame::PtyInput { sid, data: &data }).await
    }

    pub async fn pty_resize(&self, sid: &str, cols: u16, rows: u16) -> Result<(), WorkbenchError> {
        let mut stdin = self.stdin.lock().await;
        write_frame(&mut *stdin, &ClientFrame::PtyResize { sid, cols, rows }).await
    }

    pub async fn pty_kill(&self, sid: &str) -> Result<(), WorkbenchError> {
        let mut stdin = self.stdin.lock().await;
        write_frame(&mut *stdin, &ClientFrame::PtyKill { sid }).await
    }

    /// Subscribe to one serve event name (e.g. "fs.change"); the receiver
    /// yields the frame's `data` object. Dropping the receiver removes it on
    /// the next delivery attempt (send failure prunes).
    pub fn subscribe_event(&self, name: &str) -> mpsc::UnboundedReceiver<serde_json::Value> {
        let (tx, rx) = mpsc::unbounded_channel();
        if let Ok(mut map) = self.event_routes.lock() {
            map.entry(name.to_string()).or_default().push(tx);
        }
        rx
    }

    /// Graceful stop: stdin EOF tells serve to exit; bounded wait, then kill.
    /// `&self` (not `self`): the session is shared by the PTY planes, so
    /// shutdown runs whenever the last owner decides the session is over.
    pub async fn shutdown(&self) {
        use tokio::io::AsyncWriteExt;
        {
            let mut stdin = self.stdin.lock().await;
            let _ = stdin.shutdown().await;
        }
        let grace = Duration::from_secs(3);
        let mut child = self.child.lock().await;
        if tokio::time::timeout(grace, child.wait()).await.is_err() {
            let _ = child.kill().await;
            let _ = child.wait().await;
        }
    }
}

impl Drop for ServeSession {
    fn drop(&mut self) {
        // Last owner gone (pool eviction, teardown): NEVER leak the ssh /
        // serve child — the tokio orphan reaper would otherwise hold the
        // runtime open at process end (field evidence 2026-09-09: a test
        // binary whose pooled session outlived it never exited) and every
        // evict-and-respawn would strand a zombie ssh. Graceful EOF-exit
        // stays `shutdown()`'s job for callers that care; this is the
        // best-effort backstop (sync, no await, skip if locked).
        if let Ok(mut child) = self.child.try_lock() {
            let _ = child.start_kill();
        }
    }
}

// -- 2.1.10 R3: the pooled serve connection for a remote target ----------------
//
// fs.* ops are high-frequency; per-op connections would re-handshake the ssh
// session constantly. One ServeSession per SshTarget, shared by every fs call
// (PTY sessions keep their own connections — they have their own lifetime).

pub struct ServePool(pub tokio::sync::Mutex<HashMap<String, PooledSession>>);

/// One pooled entry (2.1.11 step2): the session plus, for LOCAL entries, the
/// CLI exe's mtime at spawn time — the version-pair guard. A resident serve
/// pins the code it was spawned from until evicted; without this check a
//  rebuilt sidecar (dev rebuild or `build-cli.ps1`) would keep serving the
/// OLD code (r8 field incident: new routing, stale serve gate). Remote
/// entries carry None (their CLI updates via its own channel).
pub struct PooledSession {
    pub session: Arc<ServeSession>,
    pub spawned_exe_mtime: Option<std::time::SystemTime>,
}

impl ServePool {
    pub fn new() -> Self {
        ServePool(tokio::sync::Mutex::new(HashMap::new()))
    }
}

impl Default for ServePool {
    fn default() -> Self {
        Self::new()
    }
}

/// The process-global pool (D-10): control-plane routing in `cli.rs` has no
/// AppHandle in scope, so the pool lives as a static — same idiom as the
/// trace ring. The tauri-managed instance was removed; all callers reach the
/// one pool through this accessor.
static GLOBAL_POOL: std::sync::OnceLock<ServePool> = std::sync::OnceLock::new();

pub fn global_pool() -> &'static ServePool {
    GLOBAL_POOL.get_or_init(ServePool::new)
}

fn target_key(t: &SshTarget) -> String {
    format!("ssh:{:?}", (&t.host, t.port, &t.key_path, &t.extra_args))
}

/// Fetch (or establish) the pooled serve session for one ssh target. A broken
/// cached session (ssh died) is replaced transparently on the next call: the
/// request that hits the dead connection errors, the entry is evicted.
pub async fn pooled_session(
    pool: &ServePool,
    t: &SshTarget,
) -> Result<Arc<ServeSession>, WorkbenchError> {
    let key = target_key(t);
    {
        let guard = pool.0.lock().await;
        if let Some(entry) = guard.get(&key) {
            if !entry.session._reader.is_finished() {
                return Ok(Arc::clone(&entry.session));
            }
        }
    }
    let session = Arc::new(ServeSession::spawn_ssh(t).await?);
    pool.0.lock().await.insert(
        key,
        PooledSession { session: Arc::clone(&session), spawned_exe_mtime: None },
    );
    Ok(session)
}

/// Drop one target's cached session (dead ssh) so the next use re-spawns.
pub async fn evict_session(pool: &ServePool, t: &SshTarget) {
    pool.0.lock().await.remove(&target_key(t));
}

/// Gracefully shut down EVERY pooled session and drain the map (2.1.11 r6).
/// Statics never Drop, so without an explicit drain at app exit the resident
/// serve children (local `aisc serve` especially — no ssh parent to die with
/// the transport) outlive the process as orphans. Field-proven by the test
/// binary: pooled sessions left two `aisc.exe` processes behind at exit.
pub async fn drain_pool() {
    let pool = global_pool();
    let sessions: Vec<Arc<ServeSession>> = {
        let mut guard = pool.0.lock().await;
        guard.drain().map(|(_, e)| e.session).collect()
    };
    for s in sessions {
        s.shutdown().await;
    }
}

fn local_target_key(aisc: &Path) -> String {
    format!("local:{}", aisc.display())
}

/// Drop the pooled LOCAL serve session (dead/hung) so the next use re-spawns
/// from the freshly resolved pin.
async fn evict_local(pool: &ServePool, aisc: &Path) {
    pool.0.lock().await.remove(&local_target_key(aisc));
}

/// Fetch (or establish) the pooled LOCAL serve session (2.1.11 r6: mirror of
/// `pooled_session` for this machine — one resident `aisc serve --stdio`
/// instead of a per-op spawn, which pays PyInstaller extraction + interpreter
/// boot + Defender scan on EVERY provider op). Keyed by the resolved CLI
/// path, so a pin change naturally establishes a fresh session on the next
/// call; the stale entry ages out of the map (Drop kills the child).
/// step2 version-pair guard: the cached session is reused only while the
/// exe's mtime is unchanged — a rebuilt sidecar (dev rebuild or
/// `build-cli.ps1`) evicts + respawns from the fresh binary automatically.
pub(crate) async fn pooled_local_session(
    pool: &ServePool,
    aisc: &Path,
) -> Result<Arc<ServeSession>, WorkbenchError> {
    let key = local_target_key(aisc);
    let now_mtime = std::fs::metadata(aisc).and_then(|m| m.modified()).ok();
    {
        let mut guard = pool.0.lock().await;
        if let Some(entry) = guard.get(&key) {
            if !entry.session._reader.is_finished() && entry.spawned_exe_mtime == now_mtime
            {
                return Ok(Arc::clone(&entry.session));
            }
            // Exe changed under us — drop the stale resident (Drop kills the
            // child) and respawn from the fresh binary below.
            guard.remove(&key);
        }
    }
    let session = Arc::new(ServeSession::spawn_local(aisc).await?);
    pool.0.lock().await.insert(
        key,
        PooledSession {
            session: Arc::clone(&session),
            spawned_exe_mtime: now_mtime,
        },
    );
    Ok(session)
}

/// A provider transcript can contain a single very large JSON line. Lease
/// an idle reader exclusively so cancellation can terminate that serve
/// process without losing any other request, mutation or PTY.
async fn history_read(
    pool: &ServePool,
    target: &CliTarget,
    args: &serde_json::Value,
    timeout: Duration,
    cancel: &CancellationToken,
) -> Result<Envelope, WorkbenchError> {
    let (key, mtime) = match target {
        CliTarget::Local(path) => (
            local_target_key(path), std::fs::metadata(path).and_then(|m| m.modified()).ok(),
        ),
        CliTarget::Remote(ssh) => (target_key(ssh), None),
    };
    let key = format!("history:{key}");
    let mut idle = pool.0.lock().await.remove(&key).filter(|entry| {
        entry.spawned_exe_mtime == mtime && !entry.session._reader.is_finished()
    });
    for attempt in 0..2 {
        let session = match idle.take() {
            Some(entry) => entry.session,
            None => tokio::select! {
                _ = cancel.cancelled() => return Err(WorkbenchError::cli_cancelled()),
                reader = ServeSession::start_for(target) => Arc::new(reader?),
            },
        };
        let result = session.request("cli", args, timeout, cancel).await;
        match &result {
            Err(err) if matches!(err.code.as_str(), "WB_ERR_CLI_CANCELLED" | "WB_ERR_CLI_TIMEOUT") => {
                let child = Arc::clone(&session.child);
                // A Windows launcher may own the actual Python worker.
                let _ = tokio::task::spawn_blocking(move || {
                    crate::cli::sigint_or_kill(&mut child.blocking_lock());
                }).await;
                let _ = session.child.lock().await.kill().await;
            }
            Err(err) if attempt == 0 && err.code != "WB_ERR_CAPABILITY_UNSUPPORTED" => continue,
            _ => {
                pool.0.lock().await.entry(key).or_insert(PooledSession {
                    session, spawned_exe_mtime: mtime,
                });
            }
        }
        return result;
    }
    unreachable!()
}

/// Replaying a lost reply is safe only for known local reads. Two status
/// requests carry their selectors over stdin. Never retry a managed transfer
/// or an unrecognized payload even when the verb looks like a read.
fn retry_extension_read(argv: &[String], input: Option<&str>) -> bool {
    let [_, op, ..] = argv else { return false };
    if argv.iter().any(|a| a.split('=').next() == Some("--managed-download")) {
        return false;
    }
    match (op.as_str(), input) {
        ("list" | "module-status" | "skill-repos-list" | "plugin-market-list" | "github-auth-status", None) => true,
        ("github-auth-status", Some(body)) => body.trim() == "{}",
        ("module-status", Some(body)) => serde_json::from_str::<serde_json::Value>(body).is_ok_and(|request| {
            request.as_object().is_some_and(|object| object.len() == 1 && request["module_id"].is_string())
        }),
        _ => false,
    }
}

/// Unified `cli` op dispatch over the pooled serve transport (2.1.11 r6):
/// Remote rides ssh exactly as before; LOCAL now rides a pooled resident
/// `serve --stdio` instead of a per-op process spawn. Same request shape,
/// same deny gate, same evict-and-retry-once semantics on both sides.
pub async fn cli_op_target(
    target: &CliTarget,
    argv: &[String],
    input: Option<String>,
    timeout: std::time::Duration,
    cancel: &tokio_util::sync::CancellationToken,
    run_id: &str,
) -> Result<Envelope, WorkbenchError> {
    let pool = global_pool();
    let mut args = serde_json::json!({ "argv": argv, "run_id": run_id });
    if let Some(s) = input {
        args["stdin"] = serde_json::json!(s);
    }
    if matches!(argv, [cmd, op, ..] if cmd == "conversation" && op == "read") {
        return history_read(pool, target, &args, timeout, cancel).await;
    }
    let (key, first) = match target {
        CliTarget::Remote(t) => {
            let s = pooled_session(pool, t).await;
            (target_key(t), s)
        }
        CliTarget::Local(p) => {
            let s = pooled_local_session(pool, p).await;
            (local_target_key(p), s)
        }
    };
    let first = first?;
    if matches!(argv, [cmd, op, ..] if (cmd == "runtime" && matches!(op.as_str(), "restart" | "stop" | "remove"))
            || (cmd == "network" && op == "nodes")) {
        let value = |key: &str| argv.windows(2).find(|pair| pair[0] == key)
            .map(|pair| pair[1].as_str()).ok_or_else(WorkbenchError::cli_protocol);
        let (rid, ws) = (value("--runtime-id")?, value("--workspace")?);
        let query = serde_json::json!({
            "argv": crate::runtime::runtime_inspect_argv(rid, ws), "run_id": run_id,
        });
        let observed = first.request("cli", &query, timeout, cancel).await?;
        if let Some(error) = crate::runtime::envelope_error(&observed) { return Err(error); }
        let snapshot = observed.data.as_ref().ok_or_else(WorkbenchError::cli_protocol)?;
        first.banner().check_runtime_target(&argv[1], matches!(target, CliTarget::Local(_)), rid, ws, snapshot)?;
    }
    let first = first.request("cli", &args, timeout, cancel).await;
    match first {
        Ok(env) => Ok(env),
        Err(e) if !matches!(e.code.as_str(), "WB_ERR_CLI_TIMEOUT" | "WB_ERR_CLI_CANCELLED" | "WB_ERR_CAPABILITY_UNSUPPORTED") => {
            // Transport-grade failure: the cached session is suspect —
            // evict, re-spawn, retry once.
            pool.0.lock().await.remove(&key);
            // A lost reply can follow a completed mutation. Never replay protected actions.
            if matches!(argv, [cmd, ..] if matches!(cmd.as_str(), "cc-switch" | "network" | "provider")
                    || (cmd == "extensions" && !retry_extension_read(argv, args["stdin"].as_str())))
                || matches!(argv, [cmd, op, ..] if cmd == "runtime" && matches!(op.as_str(), "start" | "restart" | "stop" | "remove" | "reconcile"))
            {
                return Err(e);
            }
            let session = match target {
                CliTarget::Remote(t) => pooled_session(pool, t).await?,
                CliTarget::Local(p) => pooled_local_session(pool, p).await?,
            };
            session.request("cli", &args, timeout, cancel).await
        }
        Err(e) => Err(e),
    }
}

/// D-10 (F2-A): run one control-plane CLI argv over the pooled serve
/// connection via the generic `cli` op — the ONLY remote transport for
/// envelope commands (per-op ssh survives solely for serve bootstrap and the
/// build event stream). A transport-grade failure evicts the dead session
/// and retries once on a fresh connection; timeouts/cancellations never
/// evict (the op may simply be slow while the session lives).
pub async fn cli_op(
    t: &SshTarget,
    argv: &[String],
    input: Option<String>,
    timeout: std::time::Duration,
    cancel: &tokio_util::sync::CancellationToken,
    run_id: &str,
) -> Result<Envelope, WorkbenchError> {
    cli_op_target(
        &CliTarget::Remote(t.clone()), argv, input, timeout, cancel, run_id,
    )
    .await
}

/// fs.* request helper for the pooled connection: returns the envelope's
/// `data` object (the op payload) on success.
pub async fn fs_op(
    pool: &ServePool,
    t: &SshTarget,
    op: &str,
    args: &serde_json::Value,
) -> Result<serde_json::Value, WorkbenchError> {
    let session = pooled_session(pool, t).await?;
    let cancel = CancellationToken::new();
    let env = session
        .request(op, args, Duration::from_secs(30), &cancel)
        .await?;
    if env.meta.exit_code != 0 {
        if env.errors.first().is_some_and(|e| e.code == "AISC_ERR_FS_CONFLICT") {
            return Err(WorkbenchError::workspace_conflict());
        }
        let detail = env
            .errors
            .first()
            .map(|e| format!("{} ({})", e.message, e.code))
            .unwrap_or_else(|| format!("{op} failed"));
        return Err(WorkbenchError::cli_protocol().with_detail(detail));
    }
    Ok(env.data.unwrap_or(serde_json::Value::Null))
}

// -- tiny base64 (URL-safe-free, standard alphabet) ---------------------------

fn base64_encode(data: &[u8]) -> String {
    use base64::Engine;
    base64::engine::general_purpose::STANDARD.encode(data)
}

fn base64_decode(data: &str) -> Result<Vec<u8>, String> {
    use base64::Engine;
    base64::engine::general_purpose::STANDARD
        .decode(data)
        .map_err(|e| e.to_string())
}

// -- v2.1.13 remote CLI pairing: soft version hint -------------------------
//
// The serve_protocol hard gate (handshake) is untouched; this layer only
// reports whether the remote CLI looks older than the local one so the UI
// can hint at `pip install -U aisc-cli`. cli_version rides the ready banner
// (recorded since 2.1.10, never consumed until now).

/// CLI-track comparison: strip a trailing `.devN` build suffix, then compare
/// the first three numeric segments (mirrors
/// `src/aisc/application/update.py::_version_key`). The Workbench track
/// (2.1.x) must never enter this comparison. Returns None when either side
/// is unparseable (empty banner, garbage) - the UI stays silent, no guess.
pub fn compare_cli_versions(remote: &str, local: &str) -> Option<std::cmp::Ordering> {
    fn key(v: &str) -> Option<[u64; 3]> {
        let base = v.split(".dev").next().unwrap_or(v);
        let mut out = [0u64; 3];
        for (i, seg) in base.split('.').take(3).enumerate() {
            out[i] = seg.parse::<u64>().ok()?;
        }
        Some(out)
    }
    Some(key(remote)?.cmp(&key(local)?))
}

#[derive(Debug, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RemoteCliInfo {
    pub machine: String,
    pub remote_version: String,
    pub local_version: String,
    /// "behind" | "equal" | "ahead" | "unknown"
    pub verdict: String,
    pub restricted: Vec<&'static str>,
    pub serve_protocol: u64,
}

/// Version probe for one remote machine: pooled serve banner (remote side)
/// vs a fresh `aisc version` on the pinned local CLI. Establishing the pool
/// is intentional - the same resident session the fs ops use is what gets
/// probed, so the verdict matches what actually serves.
#[tauri::command]
pub async fn remote_cli_info(
    app: tauri::AppHandle,
    machine: String,
) -> Result<RemoteCliInfo, WorkbenchError> {
    let rm = crate::target::machine_by_name(&app, &machine)?;
    let exe = crate::session::resolve_cli(&app).await?;
    probe_remote(machine, &rm.to_ssh_target(), &exe).await
}

async fn probe_remote(machine: String, target: &SshTarget, exe: &Path) -> Result<RemoteCliInfo, WorkbenchError> {
    let session = pooled_session(global_pool(), target).await?;
    let banner = session.banner();
    let remote_version = banner.cli_version.clone();
    let serve_protocol = banner.serve_protocol;
    let cancel = CancellationToken::new();
    let report = crate::cli::negotiate(exe, cancel).await;
    let local_version = report
        .version_info
        .and_then(|v| v.cli_version)
        .unwrap_or_default();
    let verdict = match compare_cli_versions(&remote_version, &local_version) {
        Some(std::cmp::Ordering::Less) => "behind",
        Some(std::cmp::Ordering::Equal) => "equal",
        Some(std::cmp::Ordering::Greater) => "ahead",
        None => "unknown",
    };
    Ok(RemoteCliInfo {
        machine,
        remote_version,
        local_version,
        verdict: verdict.to_string(),
        restricted: banner.restricted(),
        serve_protocol,
    })
}

#[cfg(test)]
mod tests {

    #[test]
    fn serve_protocol_is_four_after_fork_and_pty_stream_fixes() {
        assert_eq!(SERVE_PROTOCOL, 4);
    }

    #[test]
    fn protocol_four_checks_the_actual_peer_before_dispatch() {
        let local: ReadyBanner = serde_json::from_value(serde_json::json!({
            "serve_protocol":4, "cli_version":"0.3.2",
            "capabilities":{"networkConfig":"aisc.network-config/v1", "future":true}
        })).unwrap();
        let remote: ReadyBanner = serde_json::from_value(serde_json::json!({
            "serve_protocol":4, "cli_version":"99.0"
        })).unwrap();
        let change = serde_json::json!({"argv":["network","nodes","select"]});
        local.check_operation("cli", &change).unwrap();
        remote.check_operation("cli", &serde_json::json!({"argv":["version"]})).unwrap();
        remote.check_operation("cli", &serde_json::json!({"argv":["network","nodes","list"]})).unwrap();
        for (args, missing) in [
            (change, "networkConfig"),
            (serde_json::json!({"argv":["cc-switch","switch"]}), "providerConfig"),
            (serde_json::json!({"argv":["runtime","start","--network","proxy"]}), "networkConfig"),
            (serde_json::json!({"argv":["workspace","resolve","--machine","nas"]}), "workspaceMachine"),
        ] {
            let e = remote.check_operation("cli", &args).unwrap_err();
            assert_eq!(e.code, "WB_ERR_CAPABILITY_UNSUPPORTED");
            assert_eq!(e.action, crate::error::Action::UpgradeCli);
            assert!(e.message.contains(missing));
        }
        let blocked = remote.check_operation("session.open", &serde_json::json!({"agent":"bash"})).unwrap_err();
        assert!(blocked.message.contains("session"));
        assert!(remote.check_operation("cli", &serde_json::json!({"argv":["session","terminate"]})).is_err());
        let resume = serde_json::json!({"agent":"claude","resume_conversation_id":"id"});
        let e = remote.check_operation("session.open", &resume).unwrap_err();
        assert!(e.message.contains("sessionResume") && e.message.contains("providerConfig"));
    }

    #[test]
    fn host_proxy_lifecycle_checks_the_inspected_target_on_this_connection() {
        let legacy: ReadyBanner = serde_json::from_value(json!({
            "serve_protocol":4, "capabilities":{"networkConfig":NETWORK.1, "providerIsolation":ISOLATION.1}
        })).unwrap();
        let mut capable = legacy.clone();
        capable.capabilities["hostProxyForwarding"] = json!(HOST_PROXY.1);
        let mut current = json!({
            "runtime_id":"rid", "state":"running", "stale":false,
            "config":{"workspace":"C:/WS","network":"host_proxy"}
        });
        for action in ["stop", "remove", "restart"] {
            let check = |banner: &ReadyBanner, local, snapshot: &serde_json::Value| {
                banner.check_runtime_target(action, local, "rid", "C:/WS", snapshot)
            };
            assert!(check(&legacy, true, &current).unwrap_err().message.contains("hostProxyForwarding"));
            assert!(check(&capable, false, &current).is_err());
            check(&capable, true, &current).unwrap();
            for field in ["runtime_id", "workspace", "stale"] {
                let mut other = current.clone();
                match field {
                    "runtime_id" => other[field] = json!("different"),
                    "workspace" => other["config"][field] = json!("C:/other"),
                    _ => other[field] = json!(true),
                }
                assert!(check(&capable, true, &other).is_err());
            }
        }
        for action in ["stop", "remove"] {
            let mut gone = current.clone();
            gone["state"] = json!("not_found");
            gone["registry_state"] = json!("registered");
            assert!(legacy.check_runtime_target(action, true, "rid", "C:/WS", &gone).is_err());
            let removed = json!({"runtime_id":"rid", "state":"not_found", "registry_state":"not_found"});
            legacy.check_runtime_target(action, true, "rid", "C:/WS", &removed).unwrap();
        }
        for mode in ["direct", "proxy"] {
            current["config"]["network"] = json!(mode);
            legacy.check_runtime_target("stop", true, "rid", "C:/WS", &current).unwrap();
            assert_eq!(legacy.check_runtime_target("nodes", true, "rid", "C:/WS", &current).is_ok(), mode == "proxy");
        }
    }

    #[test]
    fn host_proxy_requires_exact_capability_for_each_operation_and_peer() {
        let mut peer: ReadyBanner = serde_json::from_value(json!({
            "serve_protocol":4, "cli_version":"99",
            "capabilities":{"networkConfig":NETWORK.1, "providerIsolation":ISOLATION.1}
        })).unwrap();
        for action in ["preflight", "start"] {
            for request in [
                json!({"argv":["runtime",action,"--network=host_proxy"]}),
                json!({"argv":["runtime",action,"--network","host_proxy"]}),
            ] {
                peer.capabilities["hostProxyForwarding"] = json!("aisc.host-proxy-forwarding/v1");
                peer.check_operation("cli", &request).unwrap();
                for unsupported in [json!(null), json!(true), json!("aisc.host-proxy-forwarding/v2")] {
                    peer.capabilities["hostProxyForwarding"] = unsupported;
                    let err = peer.check_operation("cli", &request).unwrap_err();
                    assert!(err.message.contains("hostProxyForwarding"));
                }
            }
            for network in ["direct", "proxy"] {
                peer.check_operation("cli", &json!({"argv":["runtime",action,"--network",network]})).unwrap();
            }
        }
    }

    #[test]
    fn protocol_four_checks_provider_isolation_on_launch_and_mutation() {
        let mut peer: ReadyBanner = serde_json::from_value(json!({
            "serve_protocol":4, "cli_version":"99",
            "capabilities":{"providerConfig": PROVIDER.1, "session": SESSION.1,
                            "networkConfig": NETWORK.1, "providerSwitch": SWITCH.1}
        })).unwrap();
        peer.check_operation("cli", &json!({"argv":["cc-switch","list"]})).unwrap();
        peer.check_operation("session.open", &json!({"agent":"bash"})).unwrap();
        for (op, args) in [
            ("cli", json!({"argv":["cc-switch","switch"]})),
            ("cli", json!({"argv":["cc-switch","routing"]})),
            ("cli", json!({"argv":["runtime","start"]})),
            ("cli", json!({"argv":["session","open","--agent=codex"]})),
            ("session.open", json!({"agent":"codex"})),
            ("session.open", json!({"agent":"claude"})),
        ] {
            for missing in [json!(null), json!("aisc.provider-isolation/v2")] {
                peer.capabilities["providerIsolation"] = missing;
                let err = peer.check_operation(op, &args).unwrap_err();
                assert!(err.message.contains("providerIsolation"));
            }
            peer.capabilities["providerIsolation"] = json!("aisc.provider-isolation/v1");
            peer.check_operation(op, &args).unwrap();
        }
    }

    #[test]
    fn protocol_four_checks_safe_switch_before_mutating_or_resuming() {
        let mut peer: ReadyBanner = serde_json::from_value(json!({
            "serve_protocol":4, "cli_version":"99",
            "capabilities":{"providerConfig": PROVIDER.1, "session": SESSION.1,
                            "providerIsolation": ISOLATION.1, "sessionResume": RESUME.1}
        })).unwrap();
        for missing in [json!(null), json!("aisc.provider-switch/v2")] {
            peer.capabilities["providerSwitch"] = missing;
            peer.check_operation("cli", &json!({"argv":["cc-switch","routing"], "stdin":r#"{"action":"get"}"#})).unwrap();
            peer.check_operation("cli", &json!({"argv":["cc-switch","list"]})).unwrap();
            peer.check_operation("session.open", &json!({"agent":"bash"})).unwrap();
            for (op, args) in [
                ("cli", json!({"argv":["cc-switch","switch"]})),
                ("cli", json!({"argv":["cc-switch","routing"], "stdin":r#"{"action":"switch-check"}"#})),
                ("cli", json!({"argv":["cc-switch","new-thread"]})),
                ("cli", json!({"argv":["session","open","--agent=claude","--resume-id=abc"]})),
                ("session.open", json!({"agent":"codex","resume_conversation_id":"id"})),
            ] {
                let err = peer.check_operation(op, &args).unwrap_err();
                assert!(err.message.contains("providerSwitch"));
            }
        }
    }

    #[tokio::test]
    async fn protocol_four_rejects_wrong_protocol_and_unknown_capability_revisions() {
        let mut old = BufReader::new(&br#"{"type":"ready","serve_protocol":3,"cli_version":"99"}
"#[..]);
        assert_eq!(ServeSession::handshake(&mut old).await.unwrap_err().code, "WB_ERR_CLI_PROTOCOL");
        let mut next = BufReader::new(&br#"{"type":"ready","serve_protocol":4,"cli_version":"99","capabilities":{"providerConfig":"aisc.provider-config/v2","sessionResume":"aisc.session-resume/v1","new":true}}
"#[..]);
        let peer = ServeSession::handshake(&mut next).await.unwrap();
        assert_eq!(peer.restricted(), ["providerConfig", "providerIsolation", "providerSwitch", "networkConfig", "workspaceMachine", "session"]);
        peer.check_operation("cli", &json!({"argv":["cc-switch","list"]})).unwrap();
        assert!(peer.check_operation("cli", &json!({"argv":["cc-switch","list","--reveal-id=x"]})).is_err());
        let e = peer.check_operation("session.open", &json!({"agent":"codex","resume_conversation_id":"id"})).unwrap_err();
        assert!(e.message.contains("providerConfig") && !e.message.contains("sessionResume"));
    }

    #[test]
    fn cli_version_compare_normalizes_dev_and_rejects_garbage() {
        use super::compare_cli_versions;
        use std::cmp::Ordering::*;
        assert_eq!(compare_cli_versions("0.1.1", "0.1.2.dev0"), Some(Less));
        assert_eq!(compare_cli_versions("0.1.2.dev0", "0.1.2"), Some(Equal));
        assert_eq!(compare_cli_versions("0.1.2.dev3", "0.1.2.dev0"), Some(Equal));
        assert_eq!(compare_cli_versions("0.1.3", "0.1.2"), Some(Greater));
        assert_eq!(compare_cli_versions("0.2.0", "0.1.9"), Some(Greater));
        assert_eq!(compare_cli_versions("", "0.1.2"), None);
        assert_eq!(compare_cli_versions("dev", "0.1.2"), None);
        assert_eq!(compare_cli_versions("0.1", "0.1.0"), Some(Equal));
    }
    use super::*;
    use serde_json::json;
    use tokio::io::duplex;

    #[tokio::test]
    #[ignore = "run with scripts/acceptance/peer_probe.py"]
    async fn ssh_peer_uses_remote_capabilities_at_equal_versions() {
        let dir = PathBuf::from(std::env::var_os("AISC_TEST_SSH").unwrap());
        let target = SshTarget {
            host: "aisc-test@127.0.0.1".into(),
            port: Some(std::env::var("AISC_TEST_PORT").unwrap().parse().unwrap()),
            key_path: None,
            extra_args: vec![
                "-F".into(), dir.join("config").display().to_string(),
                "-o".into(), "IdentityAgent=none".into(),
                "-o".into(), "PreferredAuthentications=none".into(),
                "-o".into(), "StrictHostKeyChecking=yes".into(),
                "-o".into(), format!("UserKnownHostsFile=\"{}\"", dir.join("known_hosts").display()),
            ],
        };
        let exe = PathBuf::from(std::env::var_os("AISC_TEST_CLI").unwrap());
        let info = probe_remote("loopback".into(), &target, &exe).await.unwrap();
        assert_eq!(info.verdict, "equal");
        assert_eq!(info.serve_protocol, 4);
        assert_eq!(info.restricted, ["session"]);
        let token = CancellationToken::new();
        let timeout = Duration::from_secs(15);
        let version = cli_op(&target, &["version".into(), "--format".into(), "json".into()],
                             None, timeout, &token, "read").await.unwrap();
        assert_eq!(version.meta.exit_code, 0);
        let err = cli_op(&target, &["session".into(), "list".into()],
                         None, timeout, &token, "blocked").await.unwrap_err();
        assert_eq!(err.code, "WB_ERR_CAPABILITY_UNSUPPORTED");
        assert!(err.message.contains("session"));
        drain_pool().await;
    }

    fn mock_serve() -> (tokio::io::DuplexStream, tokio::io::DuplexStream) {
        duplex(64 * 1024)
    }

    #[tokio::test]
    async fn frame_decode_pty_variants() {
        let out: ServeFrame = serde_json::from_str(
            r#"{"type":"pty.output","sid":"s1","data":"aGk="}"#,
        )
        .unwrap();
        match out {
            ServeFrame::PtyOutput { sid, data } => {
                assert_eq!(sid, "s1");
                assert_eq!(data, "aGk=");
            }
            other => panic!("{other:?}"),
        }
        let ex: ServeFrame =
            serde_json::from_str(r#"{"type":"pty.exit","sid":"s1","exit_code":3}"#).unwrap();
        match ex {
            ServeFrame::PtyExit { sid, exit_code, error } => {
                assert_eq!(sid, "s1");
                assert_eq!(exit_code, Some(3));
                assert!(error.is_none());
            }
            other => panic!("{other:?}"),
        }
    }

    #[tokio::test]
    async fn client_frame_shapes() {
        let f = ClientFrame::Request { id: "u9", op: "doctor", args: &json!({}) };
        assert_eq!(
            serde_json::to_string(&f).unwrap(),
            r#"{"type":"request","id":"u9","op":"doctor","args":{}}"#
        );
        let f = ClientFrame::PtyInput { sid: "s", data: "aGk=" };
        assert_eq!(
            serde_json::to_string(&f).unwrap(),
            r#"{"type":"pty.input","sid":"s","data":"aGk="}"#
        );
        let f = ClientFrame::PtyResize { sid: "s", cols: 100, rows: 30 };
        assert_eq!(
            serde_json::to_string(&f).unwrap(),
            r#"{"type":"pty.resize","sid":"s","cols":100,"rows":30}"#
        );
    }

    /// A4-style bridge test WITHOUT spawning: duplex peers where one side is
    /// a scripted serve — requests and pty frames multiplex one stream.
    #[tokio::test]
    async fn result_and_pty_frames_multiplex_one_reader() {
        let (client_side, mut serve_side) = mock_serve();
        let mut reader = BufReader::new(client_side);

        // script: banner, then (interleaved) a pty.output for another sid,
        // then our result.
        tokio::spawn(async move {
            use tokio::io::AsyncWriteExt;
            serve_side
                .write_all(
                    br#"{"type":"ready","serve_protocol":1,"cli_version":"2.1.9.dev0"}
{"type":"pty.output","sid":"other","data":"eA=="}
{"type":"pty.output","sid":"mine","data":"aGk="}
{"id":"wb1","type":"result","ok":true,"envelope":{"meta":{"protocol":"aisc.cli/v1","command":"version","exit_code":0},"data":{},"errors":[]}}
"#,
                )
                .await
                .unwrap();
        });

        let banner = read_frame(&mut reader).await.unwrap().unwrap();
        assert!(matches!(banner, ServeFrame::Ready { .. }));

        let cancel = CancellationToken::new();
        let pending: Arc<Mutex<HashMap<String, oneshot::Sender<ServeOutcome>>>> =
            Arc::new(Mutex::new(HashMap::new()));
        let routes: Arc<Mutex<HashMap<String, mpsc::UnboundedSender<PtyStreamFrame>>>> =
            Arc::new(Mutex::new(HashMap::new()));

        // subscribe "mine" before the reader starts
        let (tx, mut rx) = mpsc::unbounded_channel();
        routes.lock().unwrap().insert("mine".into(), tx);

        let (tx1, rx1) = oneshot::channel();
        pending.lock().unwrap().insert("wb1".into(), tx1);

        // inline mini-reader (same logic as the resident task)
        let reader_routes = Arc::clone(&routes);
        let reader_pending = Arc::clone(&pending);
        let read_task = tokio::spawn(async move {
            for _ in 0..3 {
                let frame = read_frame(&mut reader).await.unwrap().unwrap();
                match frame {
                    ServeFrame::Result { id, ok, envelope, error } => {
                        let tx = reader_pending.lock().unwrap().remove(&id.unwrap()).unwrap();
                        tx.send(match (ok, envelope) {
                            (true, Some(e)) => ServeOutcome::Ok(e),
                            _ => ServeOutcome::Failed(error.unwrap_or_default()),
                        })
                        .unwrap();
                    }
                    ServeFrame::PtyOutput { sid, data } => {
                        let route = reader_routes.lock().unwrap().get(&sid).cloned();
                        if let Some(t) = route {
                            t.send(PtyStreamFrame::Output {
                                sid,
                                data: base64_decode(&data).unwrap(),
                            })
                            .unwrap();
                        }
                    }
                    _ => {}
                }
            }
        });
        read_task.await.unwrap();

        let outcome = rx1.await.unwrap();
        assert!(matches!(outcome, ServeOutcome::Ok(_)));
        let frame = rx.recv().await.unwrap();
        match frame {
            PtyStreamFrame::Output { sid, data } => {
                assert_eq!(sid, "mine");
                assert_eq!(data, b"hi");
            }
            other => panic!("{other:?}"),
        }
        let _ = cancel;
    }

    #[cfg(windows)]
    #[tokio::test]
    async fn extension_transport_retries_reads_only() {
        let dir = tempfile::tempdir().unwrap();
        let exe = dir.path().join("peer.cmd");
        let counter = dir.path().join("attempts");
        std::fs::write(&exe, r#"@python -I -B "%~dp0peer.py""#).unwrap();
        std::fs::write(dir.path().join("peer.py"), r#"import pathlib, json, sys
print(json.dumps(dict(type="ready", serve_protocol=4, cli_version="test")), flush=True)
request = json.loads(sys.stdin.readline())
with pathlib.Path(__file__).with_name("attempts").open("a") as f:
    f.write(request["args"]["argv"][1]+"\n")
"#).unwrap();
        let target = CliTarget::Local(exe);
        let status = Some(r#"{"module_id":"example"}"#);
        for (op, managed, input, attempts) in [
            ("list", false, None, 2), ("module-status", false, status, 2),
            ("skill-repos-list", false, None, 2), ("plugin-market-list", false, None, 2),
            ("github-auth-status", false, Some("{}"), 2),
            ("github-auth-save", false, Some("{}"), 1),
            ("github-auth-status", false, Some(r#"{"unknown":"value"}"#), 1),
            ("skill-search", false, None, 1), ("toggle", false, None, 1),
            ("module-plan", false, status, 1), ("module-step", false, status, 1),
            ("module-status", true, status, 1), ("list", true, None, 1),
            ("mcp-search", true, None, 1), ("future", false, None, 1),
        ] {
            std::fs::write(&counter, "").unwrap();
            let mut argv = vec!["extensions".into(), op.into()];
            if managed { argv.push("--managed-download".into()); }
            let err = cli_op_target(&target, &argv, input.map(str::to_string), Duration::from_secs(5),
                                    &CancellationToken::new(), "trial").await;
            assert!(err.is_err());
            assert_eq!(std::fs::read_to_string(&counter).unwrap().lines().count(), attempts, "{op}");
        }
    }

    #[tokio::test]
    async fn base64_roundtrip_helpers() {
        let bytes = b"\x1b[2Jraw \xe4\xb8\xad";
        assert_eq!(base64_decode(&base64_encode(bytes)).unwrap(), bytes);
    }

    #[tokio::test]
    #[ignore = "requires AISC_TEST_CLI and an empty isolated AISC_DATA_ROOT"]
    async fn real_cancel_history() {
        let target = CliTarget::Local(PathBuf::from(std::env::var_os("AISC_TEST_CLI").unwrap()));
        let root = PathBuf::from(std::env::var_os("AISC_DATA_ROOT").unwrap());
        assert!(root.read_dir().unwrap().next().is_none());
        let ws = tempfile::tempdir().unwrap();
        let dir = crate::data_root::resolve_data_root(ws.path()).unwrap().workspace_dir()
            .join("claude").join("projects");
        std::fs::create_dir_all(&dir).unwrap();
        let small = "c8931e67-2321-492d-8557-4158e3ef2ee7";
        let large = "c8931e67-2321-492d-8557-4158e3ef2ee8";
        for (id, count) in [(small, 3), (large, 64 * 1024 * 1024)] {
            let row = format!(r#"{{"type":"user","message":{{"content":"{}"}}}}"#, "x".repeat(count));
            std::fs::write(dir.join(format!("{id}.jsonl")), row).unwrap();
        }
        let argv = |id: &str| [
            "conversation", "read", "--workspace", ws.path().to_str().unwrap(),
            "--conversation-id", id, "--agent", "claude", "--tail", "1",
            "--format", "json", "--cursor", "latest",
        ].map(String::from);
        let timeout = Duration::from_secs(15);
        let steady = CancellationToken::new();
        let fast = argv(small);
        let slow = argv(large);
        let mut times = Vec::new();
        for _ in 0..20 {
            let ready = cli_op_target(&target, &fast, None, timeout, &steady, "warm").await.unwrap();
            assert_eq!(ready.data.unwrap()["messages"][0]["text"], "xxx");
            let cancel = CancellationToken::new();
            let pending = cli_op_target(&target, &slow, None, timeout, &cancel, "old");
            tokio::pin!(pending);
            tokio::select! {
                _ = &mut pending => panic!("long read not in flight"),
                _ = tokio::time::sleep(Duration::from_millis(50)) => {}
            }
            let start = std::time::Instant::now();
            cancel.cancel();
            // The reader starts B immediately after signalling cancellation.
            // Time A through actual process termination and B through its reply.
            let (stopped, (next, elapsed)) = tokio::join!(async {
                assert_eq!(pending.await.unwrap_err().code, "WB_ERR_CLI_CANCELLED");
                start.elapsed()
            }, async {
                let next = cli_op_target(&target, &fast, None, timeout, &steady, "new").await.unwrap();
                (next, start.elapsed())
            });
            assert_eq!(next.data.unwrap()["messages"][0]["text"], "xxx");
            eprintln!("cancel={stopped:?} next={elapsed:?}");
            assert!(elapsed < Duration::from_secs(1));
            times.push((stopped, elapsed));
        }
        drain_pool().await;
        times.sort();
        let cancel = times[18].0;
        times.sort_by_key(|v| v.1);
        eprintln!("P95 cancelled={cancel:?} next response={:?}", times[18].1);
        assert!(cancel <= Duration::from_millis(300));
        assert!(times[18].1 <= Duration::from_millis(500));
    }

    /// A4's real-process leg: runs ONLY when AISC_TEST_CLI points at a real
    /// aisc executable (same convention as the Python integration tests).
    #[tokio::test]
    async fn real_serve_round_trip_version_doctor_ps() {
        let Ok(exe) = std::env::var("AISC_TEST_CLI") else {
            return; // skip: no real CLI pinned (CI tauri jobs have placeholders)
        };
        let exe = PathBuf::from(exe);
        if !exe.is_file() {
            return;
        }
        let session = ServeSession::spawn_local(&exe).await.unwrap();
        assert_eq!(session.banner().serve_protocol, SERVE_PROTOCOL);
        assert!(!session.banner().cli_version.is_empty());

        let cancel = CancellationToken::new();
        for op in ["version", "doctor", "ps"] {
            let env = session
                .request(op, &json!({}), Duration::from_secs(60), &cancel)
                .await
                .unwrap_or_else(|e| panic!("{op}: {e:?}"));
            assert_eq!(env.meta.command, op, "{op}");
        }
        session.shutdown().await;
    }

    /// 2.1.11 r6: the POOLED local cli op (the provider tab's new transport).
    /// Two sequential ops must share ONE resident serve process (the second
    /// call hits the pool, not a fresh spawn) and both return envelopes.
    #[tokio::test]
    async fn local_pooled_cli_op_roundtrip() {
        let Ok(exe) = std::env::var("AISC_TEST_CLI") else {
            return; // skip: no real CLI pinned (CI tauri jobs have placeholders)
        };
        let exe = PathBuf::from(exe);
        if !exe.is_file() {
            return;
        }
        // Panic-safe: drain ALWAYS runs (see control_plane test's note).
        let body = tokio::spawn(async move {
            let target = CliTarget::Local(exe);
            let cancel = CancellationToken::new();
            for i in 0..2 {
                let t0 = std::time::Instant::now();
                let env = cli_op_target(
                    &target,
                    &["version".to_string()],
                    None,
                    Duration::from_secs(120),
                    &cancel,
                    &format!("pool-test-{i}"),
                )
                .await
                .unwrap_or_else(|e| panic!("op {i}: {e:?}"));
                eprintln!("op {i} took {:?}", t0.elapsed());
                // step2 passthrough contract: the cli op's envelope carries
                // the INNER command's identity (field fix for the doctor
                // dialog's "unexpected command: cli"), payload in `data`.
                assert_eq!(env.meta.command, "version");
                assert!(env.errors.is_empty(), "op {i}: {:?}", env.errors);
                assert!(
                    env.data.as_ref().is_some_and(|d| d.get("cli_version").is_some()),
                    "op {i}: version payload missing in data: {:?}",
                    env.data
                );
            }
            // The pool holds exactly one local session after both ops.
            let pool = global_pool();
            let keys = pool.0.lock().await.keys().cloned().collect::<Vec<_>>();
            assert_eq!(keys.iter().filter(|k| k.starts_with("local:")).count(), 1);
        });
        let outcome = body.await;
        // Drain: the test process would otherwise orphan the resident child
        // (statics never Drop; proven by the first run of this very test).
        drain_pool().await;
        if let Err(e) = outcome {
            std::panic::resume_unwind(e.into_panic());
        }
    }

    /// 2.1.11 step2: the GENERIC control-plane path (run_control_target)
    /// must ride the pooled serve for Local targets too — several distinct
    /// commands, ONE resident session. Plus the --events fallback: those
    /// argv must reach the per-op spawn (argparse's own error), NOT the
    /// serve gate's "--events" rejection.
    ///
    /// The body runs inside `tokio::spawn` and drain_pool ALWAYS runs after
    /// — a panicking assertion used to skip the drain, and the test harness
    /// then hung on the undrained serve's pipes (r7 orphan lesson, panic
    /// path edition: 678s "hang" that was really a 2s panic + a leaked
    /// resident blocking process exit).
    #[tokio::test]
    async fn local_control_plane_rides_pool_with_events_fallback() {
        let Ok(exe) = std::env::var("AISC_TEST_CLI") else {
            return;
        };
        let exe = PathBuf::from(exe);
        if !exe.is_file() {
            return;
        }
        let cancel = CancellationToken::new();
        let body = tokio::spawn(async move {
            let target = CliTarget::Local(exe);
            for op in (["version", "doctor", "ps"]).map(|c| vec![c.to_string()]) {
                let env = crate::cli::run_control_target(
                    &target, op.clone(), Duration::from_secs(120), cancel.clone(),
                )
                .await
                .unwrap_or_else(|e| panic!("{}: {e:?}", op[0]));
                assert!(env.errors.is_empty(), "{}: {:?}", op[0], env.errors);
            }
            {
                let pool = global_pool();
                let keys = pool.0.lock().await.keys().cloned().collect::<Vec<_>>();
                assert_eq!(
                    keys.iter().filter(|k| k.starts_with("local:")).count(),
                    1,
                    "three commands must share one resident session: {keys:?}"
                );
            }
            // --events argv keeps the per-op spawn path. Routing check ONLY:
            // `version --events` legitimately fails at the CLI's own layer
            // (argparse rejects, error on stderr, envelope never printed),
            // so the spawn path returns a protocol Err — what matters is
            // that the failure came from the SPAWN (stderr in the detail),
            // never from the serve gate's rejection.
            let res = crate::cli::run_control_target(
                &target,
                vec!["version".to_string(), "--events".to_string()],
                Duration::from_secs(120),
                cancel,
            )
            .await;
            let msgs = match &res {
                Ok(env) => env
                    .errors
                    .iter()
                    .map(|e| e.message.as_str())
                    .collect::<String>(),
                Err(e) => format!(
                    "{} {}",
                    e.message,
                    e.technical_detail.as_deref().unwrap_or("")
                ),
            };
            assert!(
                !msgs.contains("rejects --events") && !msgs.contains("cannot run over serve"),
                "argv fell through to the serve gate: {msgs}"
            );
            // Positive signature: `version --events` ALWAYS argparse-fails
            // with the error on stderr — the spawn path surfaces that.
            assert!(
                matches!(&res, Err(e) if e.technical_detail.as_deref().unwrap_or("").contains("stderr:")),
                "expected the spawn path's stderr-bearing protocol error, got: {msgs}"
            );
        });
        let outcome = body.await;
        drain_pool().await;
        if let Err(e) = outcome {
            std::panic::resume_unwind(e.into_panic());
        }
    }
}
