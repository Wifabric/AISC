//! D-212 P03. A single owner, two controlled selections and a live direct control.
use super::{core::loopback, private::ManagedCli, HostProxy, HostProxyPhase};
use std::{
    io::{BufRead, BufReader, Write},
    net::{TcpListener, UdpSocket},
    path::{Path, PathBuf},
    process::{Child, ChildStdout, Command, Stdio},
    sync::Arc,
    time::{Duration, Instant},
};
use tokio_util::sync::CancellationToken;

#[tokio::test]
async fn unavailable_core_blocks_each_managed_request_before_delivery() {
    let proxy = HostProxy::default();
    assert_eq!(proxy.enable().phase, HostProxyPhase::Blocked);
    let temp = tempfile::tempdir().unwrap();
    let origin = TcpListener::bind(loopback(0)).unwrap();
    origin.set_nonblocking(true).unwrap();
    let port = origin.local_addr().unwrap().port();
    let app = App::new(temp.path(), "synthetic", port, port);
    app.requests(&proxy, HostProxyPhase::Blocked).await;
    assert_eq!(origin.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
}

struct App {
    peer: PathBuf,
    rid: String,
    workspace: String,
    origin: String,
    direct: String,
}

impl App {
    fn new(root: &Path, rid: &str, origin: u16, direct: u16) -> Self {
        Self {
            peer: root.join("cli.cmd"),
            rid: rid.to_string(),
            workspace: root.join("workspace").display().to_string(),
            origin: format!("http://{}", loopback(origin)),
            direct: format!("http://{}/direct", loopback(direct)),
        }
    }

    async fn requests(&self, proxy: &HostProxy, phase: HostProxyPhase) {
        assert_eq!(proxy.status().phase, phase);
        let blocked = phase == HostProxyPhase::Blocked;
        crate::update::observe_scope_update(proxy, &self.origin, blocked).await;
        for url in [format!("{}/import", self.origin), format!("{}/refresh", self.origin), self.direct.clone()] {
            let download = crate::subscription::fetch(proxy, Some(&url)).await;
            if blocked {
                assert!(download.is_err());
            } else {
                let body = download.unwrap().unwrap().body;
                if url == self.direct { assert_eq!(body, b"control"); }
                else { assert_eq!(body, b"sample"); }
            }
        }
        if phase != HostProxyPhase::Disabled {
            crate::record_image::observe_scope_image(proxy, blocked).await;
        }
        let sources = crate::extension_downloads::Sources::controlled(&self.origin);
        let target = crate::cli::CliTarget::Local(self.peer.clone());
        for (op, key, value, field, expected) in [
            ("mcp-search", "--query", "sample", "id", "sample-server"),
            ("skill-search", "--query", "sample", "id", "test/repo:demo"),
            ("skill-describe", "--id", "test/repo:demo", "description", "Synthetic"),
        ] {
            let argv = ["extensions", op, "--runtime-id", &self.rid, "--workspace", &self.workspace,
                        "--format", "json", key, value].map(String::from);
            let result = sources.dispatch(proxy, &target, &argv, Duration::from_secs(40)).await;
            if blocked {
                assert!(result.unwrap_err().message.contains("宿主代理"));
            } else if phase == HostProxyPhase::Disabled {
                assert!(result.unwrap().is_none());
            } else {
                let item = result.unwrap_or_else(|e| panic!("{op} {} {}", e.code, e.message)).unwrap();
                assert_eq!(item["items"][0][field], expected);
            }
        }
    }
}

#[test]
#[ignore = "D-218 offline guest only, optional second run D-222"]
fn guest_scope() {
    assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
    let fault = match std::env::var("AISC_TEST_SCOPE").as_deref() {
        Ok("normal") => false,
        Ok("core") => true,
        _ => panic!("select normal or core"),
    };
    let root = PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap());
    let temp = tempfile::Builder::new().prefix("p16-").tempdir_in(&root).unwrap();
    let runtime = tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
    let result = std::panic::catch_unwind(|| {
        runtime.block_on(run(temp.path(), &root, fault));
    });
    runtime.block_on(crate::serve::drain_pool());
    drop(runtime);
    close_fixture(temp);
    result.unwrap();
}

// A .cmd launcher may exit just before its Python interpreter releases the
// working directory. Retry only that empty directory, never its contents.
fn close_fixture(temp: tempfile::TempDir) {
    let path = temp.path().to_owned();
    if temp.close().is_err() {
        assert!(std::fs::read_dir(&path).unwrap().next().is_none());
        let deadline = Instant::now() + Duration::from_secs(5);
        while let Err(error) = std::fs::remove_dir(&path) {
            assert!(error.raw_os_error() == Some(32) && Instant::now() < deadline,
                    "fixture cleanup failed: {:?}", error.raw_os_error());
            std::thread::sleep(Duration::from_millis(100));
        }
    }
    assert!(!path.try_exists().unwrap());
    eprintln!("fixture_removed=true");
}

// Close stdin even on panic. The guest owns the two independent fixtures and
// cleans them up on EOF. The D-223 runtime is retired through its private CLI.
struct Observer {
    child: Child,
    output: BufReader<ChildStdout>,
}

impl Observer {
    fn read(&mut self) -> String {
        let mut line = String::new();
        assert!(self.output.read_line(&mut line).unwrap() > 0, "observation unavailable");
        line.trim().into()
    }

    fn verify(&mut self, stage: &str, cid: &str) {
        writeln!(self.child.stdin.as_mut().unwrap(), "{stage} {cid}").unwrap();
        assert_eq!(self.read(), "verified");
    }
}

impl Drop for Observer {
    fn drop(&mut self) {
        self.child.stdin.take();
        let _ = self.child.wait();
    }
}

async fn run(root: &Path, pack: &Path, fault: bool) {
    let script = pack.join("tests/integration/docker/host_scope.py");
    let python = std::env::var_os("AISC_TEST_PYTHON").unwrap();
    let rid = uuid::Uuid::new_v4().to_string();
    let ws = root.join("workspace");
    std::fs::create_dir_all(ws.join(".aisc")).unwrap();
    std::fs::write(ws.join(".aisc/config.json"),
        r#"{"schema_version":1,"defaults":{"mount_docker_sock":false}}"#).unwrap();
    let mut cmd = Command::new(&python);
    if let Some(dir) = crate::env::docker_bin_dir() {
        cmd.env("PATH", format!("{};{}", dir.display(), std::env::var("PATH").unwrap()));
    }
    let mut child = cmd.args(["-I", "-B"]).arg(&script).arg("observe").arg(&rid)
        .current_dir(root).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut observer = Observer { output: BufReader::new(child.stdout.take().unwrap()), child };
    let [origin, direct, first, second]: [u16; 4] = observer.read().split_whitespace()
        .map(|s| s.parse().unwrap()).collect::<Vec<_>>().try_into().unwrap();
    let app = App::new(root, &rid, origin, direct);
    std::fs::write(&app.peer, format!(
        "@echo off\r\ncd /d \"%~dp0\"\r\n\"{}\" -I -B \"{}\" cli %*\r\n",
        Path::new(&python).display(), script.display()
    )).unwrap();
    let session = || crate::serve::pooled_local_session(crate::serve::global_pool(), &app.peer);
    let resident = session().await.unwrap();
    let cli = ManagedCli::guest(root);
    let cancel = CancellationToken::new();
    let manager = |port| HostProxy::controlled_socks(
        std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into(),
        loopback(port), "192.0.2.53".parse().unwrap()
    ).with_direct_target(loopback(direct));
    let op = |proxy: &HostProxy, action: &str| {
        let mut argv = ["runtime", action, "--runtime-id", &rid, "--workspace", &app.workspace,
                        "--format", "json"].map(String::from).to_vec();
        if action == "start" {
            argv.extend(["--network".into(), "host_proxy".into(), "--image".into(),
                         std::env::var("AISC_TEST_IMAGE").unwrap(), "--scope".into(), "temporary".into()]);
        }
        cli.runtime(proxy, &argv, Duration::from_secs(120), &cancel)
            .unwrap_or_else(|e| panic!("runtime {action} {}", e.code)).data.unwrap()
    };
    let proxy = manager(first);
    app.requests(&proxy, HostProxyPhase::Disabled).await;
    observer.verify("base", "-");
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    let started = op(&proxy, "start");
    let cid = started["container_id"].as_str().unwrap();
    observer.verify("prepare", cid);
    let mut ports = vec![proxy.workspace_port(&rid, cid).unwrap()];
    app.requests(&proxy, HostProxyPhase::Ready).await;
    observer.verify("one1", cid);
    let impact = proxy.disable().impact.unwrap();
    assert_eq!(impact.workspaces.len(), 1);
    assert_eq!(proxy.disable_confirmed(Some(&impact.revision)).phase, HostProxyPhase::Disabled);
    app.requests(&proxy, HostProxyPhase::Disabled).await;
    observer.verify("off1", cid);
    proxy.shutdown().unwrap();

    // B4 owns live switching. Use a second controlled selection and re-discover
    // the very same runtime, retaining all observers and the resident CLI.
    let proxy = manager(second);
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    cli.discover(&proxy, &cancel).unwrap();
    ports.push(proxy.workspace_port(&rid, cid).unwrap());
    app.requests(&proxy, HostProxyPhase::Ready).await;
    observer.verify("two2", cid);
    if fault {
        {
            let _guard = proxy.0.lifecycle.lock().unwrap();
            assert!(proxy.outlet().unwrap().unwrap().core().unwrap().stop());
            app.requests(&proxy, HostProxyPhase::Blocked).await;
            observer.verify("lost", cid);
        }
        let deadline = Instant::now() + Duration::from_secs(100);
        while proxy.workspace_port(&rid, cid).is_none() {
            assert!(Instant::now() < deadline, "recovery timeout");
            std::thread::sleep(Duration::from_millis(100));
        }
        ports.push(proxy.workspace_port(&rid, cid).unwrap());
        app.requests(&proxy, HostProxyPhase::Ready).await;
        observer.verify("new3", cid);
    }
    assert!(Arc::ptr_eq(&resident, &session().await.unwrap()));
    drop(resident);
    assert_eq!(op(&proxy, "stop")["state"], "stopped");
    assert_eq!(op(&proxy, "remove")["state"], "not_found");
    proxy.shutdown().unwrap();
    for port in ports {
        let _tcp = TcpListener::bind(loopback(port)).unwrap();
        let _udp = UdpSocket::bind(loopback(port)).unwrap();
    }
    observer.verify("done", cid);
    assert!(observer.child.wait().unwrap().success());
    eprintln!("resident_same=true released=tcp+udp removed=true");
}

#[test]
fn fixture_cleanup_waits_for_a_departing_child() {
    let temp = tempfile::tempdir().unwrap();
    let path = temp.path().to_owned();
    let mut child = Command::new("python")
        .args(["-I", "-B", "-c", "import time;print('ready',flush=True);time.sleep(.5)"])
        .current_dir(&path).stdout(Stdio::piped()).spawn().unwrap();
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
    assert_eq!(line.trim(), "ready");
    let removed = std::panic::catch_unwind(|| close_fixture(temp));
    assert!(child.wait().unwrap().success());
    removed.unwrap();
    assert!(!path.try_exists().unwrap());
}
