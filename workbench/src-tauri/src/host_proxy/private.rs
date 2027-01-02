//! D-223. One private, local child per operation. No shared PTY or Serve reader.
use super::{recovery::RuntimeOwner, workspace::{WorkspaceChannel, WorkspaceIdentity}, HostOutlet, HostProxy};
use crate::{cli::Envelope, error::WorkbenchError, serve::{ReadyBanner, SERVE_PROTOCOL}};
use serde_json::{json, Value};
use std::{
    io::{BufRead, BufReader, Read, Write},
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::{Child, ChildStdin, Command, Stdio},
    sync::{mpsc, Arc},
    time::{Duration, Instant},
};
use tokio_util::sync::CancellationToken;
use crate::host_mcp::ManagedControl;

type Result<T> = std::result::Result<T, WorkbenchError>;

fn refused() -> WorkbenchError {
    let mut error = WorkbenchError::map_aisc("AISC_ERR_NETWORK_INVALID");
    error.message = "无法核实本机工作区通道授权，已阻止操作。".into();
    error
}

fn incompatible() -> WorkbenchError {
    let mut error = refused();
    error.message = super::workspace::LOOPBACK_INCOMPATIBLE.into();
    error
}

#[derive(Clone)]
pub(crate) struct ManagedCli {
    exe: PathBuf,
    #[cfg(test)]
    fixture: Option<(PathBuf, PathBuf)>,
}

impl ManagedCli {
    pub(crate) fn new(exe: PathBuf) -> Self {
        Self { exe, #[cfg(test)] fixture: None }
    }

    #[cfg(test)]
    fn test_peer(root: &Path, script: PathBuf) -> Self {
        Self { exe: "python".into(), fixture: Some((root.into(), script)) }
    }

    #[cfg(test)]
    pub(crate) fn guest(root: &Path) -> Self {
        assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
        let script = PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap())
            .join("tests/integration/docker/host_private.py");
        Self { exe: std::env::var_os("AISC_TEST_PYTHON").unwrap().into(),
               fixture: Some((root.into(), script)) }
    }

    fn observer(&self) -> Command {
        let mut cmd = Command::new(&self.exe);
        #[cfg(test)]
        if let Some((root, script)) = &self.fixture {
            cmd.current_dir(root).args(["-I", "-B"]).arg(script)
                .env("AISC_DATA_ROOT", root.join("data"))
                .env("XDG_CONFIG_HOME", root.join("cfg"))
                .env("APPDATA", root.join("cfg"));
        }
        if let Some(dir) = crate::env::docker_bin_dir() {
            let path = std::env::var("PATH").unwrap_or_default();
            cmd.env("PATH", format!("{};{}", dir.display(), path));
        }
        cmd.creation_flags(0x0800_0000).env("PYTHONUTF8", "1");
        cmd
    }

    fn spawn(&self) -> Result<Child> {
        self.observer().args(["serve", "--stdio", "--workspace-owner"])
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().map_err(|_| WorkbenchError::cli_not_found())
    }

    pub(crate) fn discover(&self, proxy: &HostProxy, cancel: &CancellationToken) -> Result<()> {
        let mut pipe = Pipe::open(self, Duration::from_secs(60), cancel)?;
        pipe.request("discover", json!({}))?;
        let frame = pipe.read()?;
        let env = pipe.finish(frame)?;
        let data = env.data.and_then(|v| v.as_array().cloned()).ok_or_else(refused)?;
        let mut failed = false;
        for item in data {
            pipe.check()?;
            let path = PathBuf::from(item["workspace"].as_str().ok_or_else(refused)?);
            let id = identity(&item, &path, None)?;
            let owner = LocalOwner::new(self.clone(), path);
            // A concurrent start can have claimed this runtime while discovery
            // was in progress. Do not replace it or skip other workspaces.
            if proxy.resume_workspace(id, Arc::new(owner)).is_err() { failed = true; }
        }
        if failed { return Err(refused()); }
        Ok(())
    }
}

fn identity(frame: &Value, path: &Path, runtime: Option<&str>) -> Result<WorkspaceIdentity> {
    let id: WorkspaceIdentity = serde_json::from_value(frame["identity"].clone()).map_err(|_| refused())?;
    if !path.is_absolute() || !id.valid() || runtime.is_some_and(|r| r != id.runtime_id)
        || id.workspace_key != crate::data_root::workspace_key_for(path, None) {
        return Err(refused());
    }
    Ok(id)
}

struct LocalOwner {
    cli: ManagedCli,
    path: PathBuf,
    control: ControlSlot,
}

impl LocalOwner {
    fn new(cli: ManagedCli, path: PathBuf) -> Self {
        Self { cli, path, control: ControlSlot::default() }
    }
}

#[derive(Default)]
pub(crate) struct ControlSlot(std::sync::Mutex<Option<ManagedControl>>);

pub(super) enum ControlUpdate {
    Keep,
    Replace(Option<ManagedControl>),
}

impl ControlSlot {
    pub(super) fn token(&self) -> Result<Option<String>> {
        Ok(self.0.lock().map_err(|_| refused())?.as_ref().map(|grant| grant.token().to_owned()))
    }

    pub(super) fn commit(&self, id: &WorkspaceIdentity, update: ControlUpdate) -> Result<()> {
        let mut active = self.0.lock().map_err(|_| refused())?;
        match update {
            ControlUpdate::Keep if active.is_none() => return Err(refused()),
            ControlUpdate::Keep => (),
            ControlUpdate::Replace(control) => {
                if control.as_ref().is_some_and(|grant| !grant.activate(id)) { return Err(refused()); }
                *active = control;
            }
        }
        Ok(())
    }
}

impl RuntimeOwner for LocalOwner {
    fn control(&self) -> Option<&ControlSlot> { Some(&self.control) }

    fn workspace_name(&self, _: &WorkspaceIdentity) -> Option<String> {
        self.path.file_name().and_then(|name| name.to_str()).map(str::to_owned)
    }

    fn renew(&self, id: &WorkspaceIdentity, outlet: &HostOutlet) -> std::result::Result<WorkspaceChannel, String> {
        let renew = || -> Result<WorkspaceChannel> {
            let cancel = CancellationToken::new();
            let mut pipe = Pipe::open(&self.cli, Duration::from_secs(60), &cancel)?;
            pipe.request("renew", json!({"workspace":self.path, "identity": {
                "workspace_key":id.workspace_key,"runtime_id":id.runtime_id,"container_id":id.container_id
            }}))?;
            let frame = pipe.read()?;
            if frame["type"] == "result" {
                pipe.finish(frame)?;
                return Err(refused());
            }
            if frame["type"] != "authorize" || identity(&frame, &self.path, None)? != *id { return Err(refused()); }
            let (channel, control) = pipe.authorize(outlet, id, &frame, &self.path, self.control.token()?)?;
            let result = pipe.read()?;
            if result["type"] == "revoke" && identity(&result, &self.path, None)? == *id {
                channel.revoke(id).map_err(|_| refused())?;
                pipe.ack("revoked")?;
                return Err(refused());
            }
            let env = pipe.finish(result)?;
            if !env.data.is_some_and(|v| v["renewed"] == true) || !channel.matches(id, outlet) {
                return Err(refused());
            }
            self.control.commit(id, control)?;
            Ok(channel)
        };
        renew().map_err(|error| {
            if error.message == super::workspace::LOOPBACK_INCOMPATIBLE {
                error.message
            } else {
                super::BLOCKED.into()
            }
        })
    }
}

struct PendingGrant<'a> {
    id: WorkspaceIdentity,
    channel: WorkspaceChannel,
    control: ControlUpdate,
    reopen: Option<super::recovery::Reopen<'a>>,
}

fn prepare_grant(
    proxy: &HostProxy, id: WorkspaceIdentity,
    authorize: impl FnOnce(Option<String>) -> Result<(WorkspaceChannel, ControlUpdate)>,
) -> Result<PendingGrant<'_>> {
    let mut reopen = proxy.begin_reopen(&id).map_err(|_| refused())?;
    let existing = reopen.as_mut().and_then(|attempt| attempt.token.take());
    let (channel, control) = authorize(existing).inspect_err(|error| {
        if error.message == super::workspace::LOOPBACK_INCOMPATIBLE {
            if let Some(attempt) = &mut reopen { attempt.cause = "loopback"; }
        }
    })?;
    Ok(PendingGrant { id, channel, control, reopen })
}

// Bounded reader keeps cancellation responsive even when Docker is busy.
// Closing stdin gives the owner EOF while its rollback stack is still armed.
struct Pipe<'a> {
    child: Child,
    input: Option<ChildStdin>,
    output: mpsc::Receiver<Value>,
    id: String,
    deadline: Instant,
    cancel: &'a CancellationToken,
    banner: ReadyBanner,
}

impl<'a> Pipe<'a> {
    fn open(cli: &ManagedCli, timeout: Duration, cancel: &'a CancellationToken) -> Result<Self> {
        if cancel.is_cancelled() { return Err(WorkbenchError::cli_cancelled()); }
        let mut child = cli.spawn()?;
        let mut reader = BufReader::new(child.stdout.take().ok_or_else(refused)?);
        let (tx, output) = mpsc::sync_channel(4);
        std::thread::spawn(move || loop {
            let mut bytes = Vec::new();
            if reader.by_ref().take(1024*1024).read_until(b'\n', &mut bytes).is_err()
                || bytes.last() != Some(&b'\n') { break; }
            let Ok(frame) = serde_json::from_slice(&bytes) else { break };
            if tx.send(frame).is_err() { break; }
        });
        let mut pipe = Pipe {
            input: child.stdin.take(), child, output, id: uuid::Uuid::new_v4().to_string(),
            deadline: Instant::now() + timeout, cancel, banner: ReadyBanner::default(),
        };
        pipe.write(&json!({"type":"bind", "serve_protocol": SERVE_PROTOCOL, "id":pipe.id}))?;
        let frame = pipe.read().map_err(|e| if e.code == "WB_ERR_CLI_CANCELLED" || e.code == "WB_ERR_CLI_TIMEOUT" {
            e
        } else { WorkbenchError::capability_unsupported() })?;
        if frame["type"] != "ready" || frame["serve_protocol"] != SERVE_PROTOCOL
            || frame["capabilities"]["hostProxyForwarding"] != "aisc.host-proxy-forwarding/v1" {
            return Err(WorkbenchError::capability_unsupported());
        }
        pipe.banner = serde_json::from_value(frame).map_err(|_| refused())?;
        Ok(pipe)
    }

    fn check(&self) -> Result<()> {
        if self.cancel.is_cancelled() { return Err(WorkbenchError::cli_cancelled()); }
        if Instant::now() >= self.deadline { return Err(WorkbenchError::cli_timeout()); }
        Ok(())
    }

    fn write(&mut self, frame: &Value) -> Result<()> {
        self.check()?;
        writeln!(self.input.as_mut().ok_or_else(refused)?, "{frame}").map_err(|_| refused())
    }

    fn request(&mut self, op: &str, args: Value) -> Result<()> {
        self.banner.check_operation(op, &args)?;
        self.write(&json!({"id":self.id,"op":op,"args":args}))
    }

    fn ack(&mut self, kind: &str) -> Result<()> {
        self.write(&json!({"id":self.id,"type":kind}))
    }

    fn read(&self) -> Result<Value> {
        loop {
            self.check()?;
            match self.output.recv_timeout(Duration::from_millis(40)) {
                Ok(frame) if frame["id"] == self.id => { self.check()?; return Ok(frame); }
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                _ => return Err(refused()),
            }
        }
    }

    fn authorize(&mut self, outlet: &HostOutlet, id: &WorkspaceIdentity, frame: &Value,
                 path: &Path, existing: Option<String>) -> Result<(WorkspaceChannel, ControlUpdate)> {
        self.check()?;
        // Only the Workbench-owned listener can supply the endpoint. Never
        // forward a URL from argv, history, environment or the workspace.
        let owner = outlet.owner.upgrade().ok_or_else(refused)?;
        let tools = &owner.host_tools;
        let (control, update) = if tools.whitelist().is_empty() {
            (None, ControlUpdate::Replace(None))
        } else {
            if frame["control"] != "aisc.host-tools/v1" {
                let mut error = WorkbenchError::capability_unsupported();
                error.message = "当前 CLI 或容器不支持本机工具私有交付，请升级 CLI 并重建工作区镜像。".into();
                return Err(error);
            }
            let port = tools.port().filter(|p| *p > 0).ok_or_else(refused)?;
            // The forwarder refreshes agent registrations before returning
            // its result. Never replace a working control token speculatively.
            if let Some(token) = existing {
                (Some((port, token)), ControlUpdate::Keep)
            } else {
                let grant = tools.prepare_control(path, id).ok_or_else(refused)?;
                (Some((port, grant.token().to_owned())), ControlUpdate::Replace(Some(grant)))
            }
        };
        let channel = outlet.open_workspace(id.clone()).map_err(|_| refused())?;
        self.check()?;
        let input = self.input.as_mut().ok_or_else(refused)?;
        let delivered = channel.activate(|grant| {
            if let Some((port, token)) = &control {
                let mut payload: Value = serde_json::from_slice(grant)?;
                payload["host_tools"] = json!({"port": port, "token": token});
                writeln!(input, "{payload}")
            } else {
                input.write_all(grant)
            }
        });
        self.check()?;
        delivered.map_err(|reason| {
            if reason == super::workspace::LOOPBACK_INCOMPATIBLE { incompatible() } else { refused() }
        })?;
        Ok((channel, update))
    }

    fn finish(&mut self, frame: Value) -> Result<Envelope> {
        if frame["type"] != "result" || frame["ok"] != true { return Err(refused()); }
        let env: Envelope = serde_json::from_value(frame["envelope"].clone()).map_err(|_| refused())?;
        if env.meta.protocol != "aisc.cli/v1" || env.meta.command != "runtime"
            || env.meta.run_id.as_deref() != Some(&self.id) { return Err(refused()); }
        self.input.take();
        loop {
            self.check()?;
            if let Some(status) = self.child.try_wait().map_err(|_| refused())? {
                if !status.success() { return Err(refused()); }
                break;
            }
            std::thread::sleep(Duration::from_millis(15));
        }
        // Never reflect a private child's text, even on a protocol error.
        if !env.errors.is_empty() || env.meta.exit_code != 0 {
            if matches!(env.errors.as_slice(), [error] if error.code == "AISC_ERR_DOCKER_LOOPBACK") {
                return Err(incompatible());
            }
            return Err(refused());
        }
        Ok(env)
    }
}

impl Drop for Pipe<'_> {
    fn drop(&mut self) {
        self.input.take();
        // A child that never negotiated authority has no Docker work to unwind.
        let grace = if self.banner.serve_protocol == 0 { 1 } else { 90 };
        let until = Instant::now() + Duration::from_secs(grace);
        while self.child.try_wait().is_ok_and(|s| s.is_none()) && Instant::now() < until {
            std::thread::sleep(Duration::from_millis(25));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}


#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn interrupted_reopen_keeps_the_exact_control_and_recovery_owner_until_stop() {
        let temp = tempfile::tempdir().unwrap();
        let proxy = HostProxy::default();
        let tools = proxy.host_tools();
        tools.set_whitelist(vec![crate::host_mcp::HostToolEntry {
            name: "synthetic".into(), program: "never-run".into(), read_only_preset: None,
        }]);
        let script = temp.path().join("peer.py");
        std::fs::write(&script, r#"import json,sys
bind = json.loads(sys.stdin.readline())
print(json.dumps(dict(bind, type="ready", capabilities={"hostProxyForwarding":"aisc.host-proxy-forwarding/v1"})), flush=True)
assert not sys.stdin.read()
"#).unwrap();
        let cli = ManagedCli::test_peer(temp.path(), script);
        let owner = LocalOwner::new(cli.clone(), temp.path().into());
        let id = WorkspaceIdentity {
            workspace_key: crate::data_root::workspace_key_for(temp.path(), None),
            runtime_id: uuid::Uuid::new_v4().to_string(), container_id: "a".repeat(64),
        };
        let control = tools.prepare_control(temp.path(), &id).unwrap();
        let original = control.token().to_owned();
        owner.control.commit(&id, ControlUpdate::Replace(Some(control))).unwrap();
        proxy.resume_workspace(id.clone(), Arc::new(owner)).unwrap();
        let revision = proxy.status().impact.unwrap().revision;
        proxy.0.state.lock().unwrap().status.phase = super::super::HostProxyPhase::Blocked;
        let mut different = id.clone();
        different.container_id = "b".repeat(64);
        assert!(proxy.begin_reopen(&different).is_err());
        different = id.clone();
        different.runtime_id = uuid::Uuid::new_v4().to_string();
        assert!(proxy.begin_reopen(&different).is_err());
        different = id.clone();
        different.workspace_key = "c".repeat(64);
        assert!(proxy.begin_reopen(&different).is_err());
        for failure in ["loopback", "authentication"] {
            let cancel = CancellationToken::new();
            let mut pipe = Pipe::open(&cli, Duration::from_secs(8), &cancel).unwrap();
            let result = prepare_grant(&proxy, id.clone(), |existing| {
                assert!(existing.as_ref() == Some(&original));
                assert!(proxy.begin_reopen(&id).is_err());
                assert_eq!(tools.managed_workspaces().len(), 1);
                if failure == "loopback" { return Err(incompatible()); }
                cancel.cancel();
                let outlet = HostOutlet { owner: Arc::downgrade(&proxy.0), generation: 0 };
                pipe.authorize(&outlet, &id, &json!({}), temp.path(), existing)
            });
            let error = result.err().unwrap();
            if failure == "authentication" { assert_eq!(error.code, "WB_ERR_CLI_CANCELLED"); }
            else { assert_eq!(error.message, super::super::workspace::LOOPBACK_INCOMPATIBLE); }
            assert_eq!(tools.managed_workspaces().len(), 1);
            assert_eq!(proxy.status().impact.unwrap().revision, revision);
            assert_eq!(proxy.status().recovery[0].cause, failure);
            assert!(proxy.workspace_port(&id.runtime_id, &id.container_id).is_none());
        }
        let late = proxy.begin_reopen(&id).unwrap().unwrap();
        proxy.retire_workspace(&id).unwrap();
        assert!(tools.managed_workspaces().is_empty() && proxy.status().impact.is_none());
        drop(late);
        assert!(proxy.status().recovery.is_empty() && proxy.status().impact.is_none());
    }

    #[test]
    fn rejects_legacy_or_wrong_connection_before_dispatch() {
        for response in [
            r#"{"type":"ready","serve_protocol":4,"id":"current","capabilities":{}}"#,
            r#"{"type":"ready","serve_protocol":4,"id":"current","capabilities":{"hostProxyForwarding":"aisc.host-proxy-forwarding/v0"}}"#,
            r#"{"type":"ready","serve_protocol":4,"capabilities":{}}"#,
            r#"{"type":"ready","serve_protocol":4,"id":"old","capabilities":{"hostProxyForwarding":"aisc.host-proxy-forwarding/v1"}}"#,
        ] {
            let temp = tempfile::tempdir().unwrap();
            let script = temp.path().join("peer.py");
            std::fs::write(&script, format!(
                "import json,sys,pathlib\nbind=json.loads(sys.stdin.readline())\nprint('{response}'.replace('current',bind['id']), flush=True)\nif sys.stdin.readline(): pathlib.Path('unexpected').touch()\n"
            )).unwrap();
            let cli = ManagedCli::test_peer(temp.path(), script);
            let err = cli.discover(&HostProxy::default(), &CancellationToken::new()).unwrap_err();
            assert_eq!(err.code, "WB_ERR_CAPABILITY_UNSUPPORTED");
            assert!(!temp.path().join("unexpected").exists());
        }
    }

    #[test]
    fn private_error_details_are_never_reflected() {
        let temp = tempfile::tempdir().unwrap();
        let script = temp.path().join("peer.py");
        std::fs::write(&script, r#"import json,sys
bind = json.loads(sys.stdin.readline())
print(json.dumps(dict(bind, type="ready", capabilities={"hostProxyForwarding":"aisc.host-proxy-forwarding/v1"})), flush=True)
sys.stdin.readline()
meta = dict(protocol="aisc.cli/v1", command="runtime", run_id=bind["id"], exit_code=1)
err = dict(code="AISC_ERR_NETWORK_INVALID", message="private-marker")
print(json.dumps(dict(type="result", id=bind["id"], ok=True, envelope=dict(meta=meta, errors=[err]))))
"#).unwrap();
        let cli = ManagedCli::test_peer(temp.path(), script);
        let err = cli.discover(&HostProxy::default(), &CancellationToken::new()).unwrap_err();
        assert!(err.technical_detail.is_none());
    }

    #[test]
    fn loopback_failure_exposes_only_the_fixed_compatibility_message() {
        let temp = tempfile::tempdir().unwrap();
        let script = temp.path().join("peer.py");
        std::fs::write(&script, r#"import json,sys
bind = json.loads(sys.stdin.readline())
print(json.dumps(dict(bind, type="ready", capabilities={"hostProxyForwarding":"aisc.host-proxy-forwarding/v1"})), flush=True)
sys.stdin.readline()
meta = dict(protocol="aisc.cli/v1", command="runtime", run_id=bind["id"], exit_code=1)
err = dict(code="AISC_ERR_DOCKER_LOOPBACK", message="private-marker")
print(json.dumps(dict(type="result", id=bind["id"], ok=True, envelope=dict(meta=meta, errors=[err]))))
"#).unwrap();
        let cli = ManagedCli::test_peer(temp.path(), script);
        let err = cli.discover(&HostProxy::default(), &CancellationToken::new()).unwrap_err();
        assert!(err.message.contains("回环") && err.message.contains("不兼容"));
        assert!(!err.message.contains("private-marker") && err.technical_detail.is_none());
        let proxy = HostProxy::default();
        let owner = LocalOwner::new(cli, temp.path().to_owned());
        let id = WorkspaceIdentity {
            workspace_key: crate::data_root::workspace_key_for(temp.path(), None),
            runtime_id: uuid::Uuid::new_v4().to_string(), container_id: "a".repeat(64),
        };
        let outlet = HostOutlet { owner: Arc::downgrade(&proxy.0), generation: 0 };
        let reason = owner.renew(&id, &outlet).err().unwrap();
        assert_eq!(reason, super::super::workspace::LOOPBACK_INCOMPATIBLE);
    }

    #[test]
    fn cancelling_closes_private_input_and_reaps_child_after_cleanup() {
        let temp = tempfile::tempdir().unwrap();
        let script = temp.path().join("peer.py");
        std::fs::write(&script, r#"import json,sys,pathlib
bind = json.loads(sys.stdin.readline())
print(json.dumps(dict(bind, type="ready", capabilities={"hostProxyForwarding":"aisc.host-proxy-forwarding/v1"})), flush=True)
sys.stdin.readline()
pathlib.Path("entered").touch()
assert not sys.stdin.read()
pathlib.Path("cleaned").touch()
"#).unwrap();
        let cli = ManagedCli::test_peer(temp.path(), script);
        let cancel = CancellationToken::new();
        let worker = cancel.clone();
        let thread = std::thread::spawn(move || cli.discover(&HostProxy::default(), &worker));
        let limit = Instant::now() + Duration::from_secs(8);
        while !temp.path().join("entered").exists() {
            assert!(Instant::now() < limit);
            std::thread::sleep(Duration::from_millis(15));
        }
        cancel.cancel();
        assert_eq!(thread.join().unwrap().unwrap_err().code, "WB_ERR_CLI_CANCELLED");
        assert!(temp.path().join("cleaned").exists());
    }
}


#[cfg(test)]
mod guest {
    use super::*;
    use crate::host_proxy::{core::loopback, dual_stack::receive, HostProxyPhase};
    use std::net::{TcpListener, UdpSocket};

    #[test]
    #[ignore = "D-218/D-223 isolated offline guest only"]
    fn guest_private() { exercise(false); }

    #[test]
    #[ignore = "D-224 synthetic control service in offline guest only"]
    fn guest_private_control() { exercise(true); }

    fn exercise(control: bool) {
        assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
        let root = PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap());
        let temp = tempfile::Builder::new().prefix("p14-").tempdir_in(root).unwrap();
        let cli = ManagedCli::guest(temp.path());
        let settings = temp.path().join("settings");
        std::fs::create_dir(&settings).unwrap();
        let ws = temp.path().join("workspace");
        std::fs::create_dir_all(ws.join(".aisc")).unwrap();
        std::fs::write(ws.join(".aisc/config.json"), r#"{"schema_version":1,"defaults":{"mount_docker_sock":false}}"#).unwrap();
        let rid = uuid::Uuid::new_v4().to_string();
        let selected = TcpListener::bind(loopback(0)).unwrap();
        let udp = UdpSocket::bind(loopback(0)).unwrap();
        selected.set_nonblocking(true).unwrap();
        udp.set_nonblocking(true).unwrap();
        let services = tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
        let boot = || {
            let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
            let proxy = HostProxy::controlled_socks(bundle, loopback(selected.local_addr().unwrap().port()),
                                                     "192.0.2.53".parse().unwrap());
            if control {
                let state = proxy.host_tools();
                state.set_whitelist(vec![crate::host_mcp::HostToolEntry {
                    name: "synthetic".into(), program: "never-executed".into(), read_only_preset: None,
                }]);
                let listener = services.block_on(tokio::net::TcpListener::bind(loopback(0))).unwrap();
                services.spawn(crate::host_mcp::serve_listener(state.clone(), listener, false));
                let deadline = Instant::now() + Duration::from_secs(3);
                while state.port().is_none() {
                    assert!(Instant::now() < deadline);
                    std::thread::sleep(Duration::from_millis(20));
                }
            }
            crate::recovery::startup(&settings, Some(&settings)).unwrap_or_else(|err| panic!("startup error {:?}", err.kind())).start_host_proxy(proxy)
        };
        let first = boot();
        let cancel = CancellationToken::new();
        let request = |proxy: &HostProxy, action: &str, id: &str| {
            let mut argv = vec!["runtime".to_string(), action.to_string(), "--runtime-id".into(), id.to_string(),
                                "--workspace".into(), ws.display().to_string(), "--format".into(), "json".into()];
            if matches!(action, "preflight" | "start") {
                argv.extend(["--network".into(), "host_proxy".into(), "--image".into(),
                             std::env::var("AISC_TEST_IMAGE").unwrap(), "--scope".into(), "project".into()]);
            }
            cli.runtime(proxy, &argv, Duration::from_secs(120), &cancel)
        };
        let op = |proxy: &HostProxy, action: &str| request(proxy, action, &rid);
        assert!(op(&first, "preflight").is_err());
        assert_eq!(first.enable().phase, HostProxyPhase::Ready);
        let preflight = op(&first, "preflight").unwrap_or_else(|e| panic!("preflight {}", e.code)).data.unwrap();
        assert!(preflight["can_start"] == true && preflight["spec"]["network"] == "host_proxy");
        assert!(first.status().impact.is_none());
        eprintln!("disabled_denied=true preflight=true");
        let started = op(&first, "start").unwrap_or_else(|e| panic!("start {}", e.code)).data.unwrap();
        assert!(started["ready"] == true && started["config"]["network"] == "host_proxy");
        let cid = started["container_id"].as_str().unwrap();
        let probe = |proxy: &HostProxy, stage: &str| {
            let registered = proxy.host_tools().managed_workspaces();
            if control {
                assert!(registered == [ws.canonicalize().unwrap()]);
                assert!(proxy.host_tools().workspace().is_none());
            } else {
                assert!(registered.is_empty());
            }
            let mut check = cli.observer();
            check.arg(stage).arg(&rid).arg(cid).arg(&ws);
            if control {
                check.env("AISC_TEST_CONTROL_PORT", proxy.host_tools().port().unwrap().to_string());
                check.env("AISC_TEST_DENIED_PORT", selected.local_addr().unwrap().port().to_string());
            }
            assert!(check.status().unwrap().success(), "control or layer check failed at {stage}");
            eprintln!("stage={stage} control={control} other_port_denied={control} writable_layer=true");
        };
        let mut ports = Vec::new();
        let mut verify = |proxy: &HostProxy, marker: &[u8;4]| {
            let port = proxy.workspace_port(&rid, cid).unwrap();
            ports.push(port);
            let mut child = cli.observer().arg(std::str::from_utf8(marker).unwrap()).arg(&rid)
                .arg(cid).arg(&ws).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
            receive(&selected, &udp, &mut child, marker);
            let mut line = String::new();
            BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
            assert_eq!(line.trim(), "observed");
            writeln!(child.stdin.as_mut().unwrap(), "done").unwrap();
            assert!(child.wait().unwrap().success());
            eprintln!("readback=true tcp_udp_dns_ipv6=1/1/1/1");
        };
        verify(&first, b"test");
        probe(&first, "write");
        let prior = first.control_token(&rid);
        assert_eq!(prior.is_some(), control);
        let impact = first.disable().impact.unwrap();
        assert_eq!(impact.workspaces.len(), 1);
        assert_eq!(first.disable_confirmed(Some(&impact.revision)).phase, HostProxyPhase::Disabled);
        assert!(first.workspace_port(&rid, cid).is_none());
        probe(&first, "blocked");
        assert_eq!(first.enable().phase, HostProxyPhase::Ready);
        assert!(first.control_token(&rid) == prior);
        verify(&first, b"next");
        first.shutdown().unwrap();
        assert!(first.host_tools().managed_workspaces().is_empty());
        let second = boot();
        assert_eq!(second.status().phase, HostProxyPhase::Ready);
        cli.discover(&second, &cancel).unwrap();
        if control {
            assert!(second.host_tools().managed_workspaces() == [ws.canonicalize().unwrap()]);
        }
        let reopen = |action: &str| {
            let fresh = uuid::Uuid::new_v4().to_string();
            let report = request(&second, "preflight", &fresh).unwrap().data.unwrap();
            assert!(report["matching_runtime_id"] == rid && report["recommended_action"] == action);
        };
        let discovered = second.control_token(&rid);
        if control { assert!(discovered.is_some() && discovered != prior); }
        reopen("reuse");
        assert!(op(&second, "start").unwrap().data.unwrap()["container_id"] == cid);
        assert!(second.control_token(&rid) == discovered);
        verify(&second, b"boot");
        probe(&second, "reopen");
        assert_eq!(op(&second, "stop").unwrap().data.unwrap()["state"], "stopped");
        assert!(second.workspace_port(&rid, cid).is_none());
        assert!(second.host_tools().managed_workspaces().is_empty());
        reopen("restart");
        assert!(op(&second, "restart").unwrap().data.unwrap()["container_id"] == cid);
        if control { assert!(second.control_token(&rid) != discovered); }
        verify(&second, b"same");
        probe(&second, "restart");
        assert_eq!(op(&second,"stop").unwrap().data.unwrap()["state"], "stopped");
        assert!(second.status().impact.is_none());
        assert!(second.host_tools().managed_workspaces().is_empty());
        assert_eq!(op(&second,"remove").unwrap().data.unwrap()["state"], "not_found");
        second.shutdown().unwrap();
        assert!(cli.observer().arg("clean").arg(&rid).arg(cid).arg(&ws).status().unwrap().success());
        for port in ports {
            let _tcp = TcpListener::bind(loopback(port)).unwrap();
            let _udp = UdpSocket::bind(loopback(port)).unwrap();
        }
        assert_eq!(selected.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
        assert_eq!(udp.recv_from(&mut [0;1024]).unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
        temp.close().unwrap();
        eprintln!("reopen=true same_id=true revoke=true released=tcp+udp extra=0 removed=true control_scope={control} control_retired=true reopen_control_stable={control}");
    }
}

impl HostProxy {
    pub(crate) fn forwarding_ready(&self) -> bool {
        self.outlet().ok().flatten().and_then(|o| o.core().ok()).is_some_and(|c| c.resolver.is_some())
    }
}

impl ManagedCli {
    pub(crate) fn runtime(
        &self, proxy: &HostProxy, argv: &[String], timeout: Duration, cancel: &CancellationToken,
    ) -> Result<Envelope> {
        let value = |key: &str| argv.windows(2).find(|args| args[0] == key)
            .map(|args| args[1].as_str()).ok_or_else(refused);
        let path = PathBuf::from(value("--workspace")?);
        let runtime = value("--runtime-id")?;
        let action = argv.get(1).ok_or_else(refused)?.as_str();
        let launching = matches!(action, "start" | "restart");
        let outlet = if launching || action == "preflight" {
            let outlet = proxy.outlet().map_err(|_| refused())?.ok_or_else(refused)?;
            if outlet.core().map_err(|_| refused())?.resolver.is_none() { return Err(refused()); }
            Some(outlet)
        } else { None };
        if !path.is_absolute() || !matches!(action, "start" | "restart" | "preflight" | "stop" | "remove")
            || argv.first().is_none_or(|s| s != "runtime") || argv.iter().any(|v| v.split('=').next() == Some("--machine")) {
            return Err(refused());
        }
        let mut pipe = Pipe::open(self, timeout, cancel)?;
        pipe.request("cli", json!({"argv": argv}))?;
        let mut pending = None;
        let mut committed = false;
        let mut revoked = None;
        loop {
            let frame = pipe.read()?;
            #[cfg(test)]
            if self.fixture.is_some() { eprintln!("peer authorization={} result={} prepared={} revoke={}",frame["type"]=="authorize",frame["type"]=="result",frame["type"]=="prepared",frame["type"]=="revoke"); }
            match frame["type"].as_str() {
                Some("authorize") if launching && pending.is_none() && !committed => {
                    let id = identity(&frame, &path, Some(runtime))?;
                    pending = Some(prepare_grant(proxy, id.clone(), |existing| {
                        pipe.authorize(outlet.as_ref().ok_or_else(refused)?, &id, &frame, &path, existing)
                    })?);
                }
                Some("revoke") if action != "preflight" && !committed => {
                    let id = identity(&frame, &path, Some(runtime))?;
                    if let Some(attempt) = pending.take() {
                        if id != attempt.id { return Err(refused()); }
                        attempt.channel.revoke(&id).map_err(|_| refused())?;
                    } else {
                        proxy.retire_workspace(&id).map_err(|_| refused())?;
                    }
                    pipe.ack("revoked")?;
                    revoked = Some(id);
                }
                Some("prepared") if !committed && pending.is_some() => {
                    outlet.as_ref().ok_or_else(refused)?.check().map_err(|_| refused())?;
                    pipe.ack("commit")?;
                    committed = true;
                }
                Some("result") => {
                    let env = pipe.finish(frame)?;
                    let data = env.data.as_ref().ok_or_else(refused)?;
                    if launching {
                        let PendingGrant { id, channel, control, reopen } = pending.take().ok_or_else(refused)?;
                        if data["runtime_id"] != runtime || data["container_id"] != id.container_id
                            || data["state"] != "running" || data["config"]["network"] != "host_proxy"
                            || data["stale"] == true || (action == "start" && data["ready"] != true)
                            || (!committed && data["reused"] != true)
                            || crate::data_root::workspace_key_for(Path::new(data["config"]["workspace"]
                                .as_str().ok_or_else(refused)?), None) != id.workspace_key {
                            return Err(refused());
                        }
                        pipe.check()?;
                        if let Some(attempt) = reopen {
                            if action != "start" || data["reused"] != true { return Err(refused()); }
                            attempt.commit(channel, control, || cancel.is_cancelled()).map_err(|_| {
                                pipe.check().err().unwrap_or_else(refused)
                            })?;
                            return Ok(env);
                        }
                        let owner = LocalOwner::new(self.clone(), path);
                        owner.control.commit(&id, control)?;
                        proxy.track_workspace(id.clone(), channel, Arc::new(owner)).map_err(|_| refused())?;
                        if proxy.workspace_port(runtime, &id.container_id).is_none() || cancel.is_cancelled() {
                            let _ = proxy.retire_workspace(&id);
                            pipe.check()?;
                            return Err(refused());
                        }
                    } else if action == "preflight" {
                        outlet.as_ref().ok_or_else(refused)?.check().map_err(|_| refused())?;
                        if data["spec"]["network"] != "host_proxy" || data["spec"]["runtime_id"] != runtime {
                            return Err(refused());
                        }
                    } else {
                        let id = revoked.ok_or_else(refused)?;
                        let expected = if action == "stop" { "stopped" } else { "not_found" };
                        if data["runtime_id"] != runtime || data["container_id"] != id.container_id
                            || data["state"] != expected || data["config"]["network"] != "host_proxy"
                            || data["stale"] != false {
                            return Err(refused());
                        }
                    }
                    return Ok(env);
                }
                _ => return Err(refused()),
            }
        }
    }
}
