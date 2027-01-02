//! D-218/D-221/D-222 only. The offline driver owns just one disposable runtime.
use super::*;
use crate::host_proxy::{core::loopback, dual_stack::receive, workspace::{WorkspaceChannel, WorkspaceIdentity}, HostOutlet};
use std::{
    io::{BufRead, BufReader, Write},
    net::{TcpListener, UdpSocket},
    process::{ChildStdin, ChildStdout, Command, Stdio},
    sync::{Arc, Mutex},
};

struct Bridge {
    input: ChildStdin,
    output: BufReader<ChildStdout>,
    ports: Vec<u16>,
    attempts: Vec<Instant>,
}

impl Bridge {
    fn read(&mut self) -> String {
        let mut line = String::new();
        assert!(self.output.read_line(&mut line).unwrap() > 0, "guest ended early");
        line.trim_end().into()
    }

    fn send(&mut self, command: &str) {
        writeln!(self.input, "{command}").unwrap();
    }

    fn activate(&mut self, id: &WorkspaceIdentity, outlet: &HostOutlet) -> Result<WorkspaceChannel, String> {
        let channel = outlet.open_workspace(id.clone())?;
        self.ports.push(channel.port());
        channel.activate(|data| self.input.write_all(data))?;
        Ok(channel)
    }
}

impl RuntimeOwner for Mutex<Bridge> {
    fn workspace_name(&self, _: &WorkspaceIdentity) -> Option<String> {
        Some("workspace".into())
    }

    fn renew(&self, id: &WorkspaceIdentity, outlet: &HostOutlet) -> Result<WorkspaceChannel, String> {
        let mut io = self.lock().unwrap();
        io.attempts.push(Instant::now());
        io.send("renew");
        let line = io.read();
        if line == "denied" { return Err("identity".into()); }
        assert!(serde_json::from_str::<WorkspaceIdentity>(&line).is_ok_and(|verified| verified == *id));
        let result = io.activate(id, outlet);
        if result.is_ok() { assert_eq!(io.read(), "renewed"); }
        result
    }
}

#[test]
#[ignore = "D-218 normal disable and restart, isolated offline guest only"]
fn guest_restart() {
    restart_case("tests/integration/docker/host_restart.py");
}

#[test]
#[ignore = "D-218 T14 local command lifecycle, isolated offline guest only"]
fn guest_commands() {
    restart_case("tests/integration/docker/host_commands.py");
}

fn restart_case(driver: &str) {
    assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
    let root = tempfile::tempdir().unwrap();
    let selected = TcpListener::bind(loopback(0)).unwrap();
    let udp = UdpSocket::bind(loopback(0)).unwrap();
    selected.set_nonblocking(true).unwrap();
    udp.set_nonblocking(true).unwrap();
    let upstream = loopback(selected.local_addr().unwrap().port());
    let boot = || {
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let proxy = HostProxy::controlled_socks(bundle, upstream, "192.0.2.53".parse().unwrap());
        crate::recovery::startup(root.path(), Some(root.path())).unwrap().start_host_proxy(proxy)
    };
    let first = boot();
    assert_eq!(first.enable().phase, HostProxyPhase::Ready);
    let outlet = first.outlet().unwrap().unwrap();
    let mut child = Command::new(std::env::var_os("AISC_TEST_PYTHON").unwrap())
        .current_dir(std::env::var_os("AISC_TEST_ROOT").unwrap())
        .args(["-I", "-B", driver])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut io = Bridge {
        input: child.stdin.take().unwrap(),
        output: BufReader::new(child.stdout.take().unwrap()),
        ports: Vec::new(), attempts: Vec::new(),
    };
    let id = serde_json::from_str::<WorkspaceIdentity>(&io.read()).expect("initial identity");
    let channel = io.activate(&id, &outlet).unwrap();
    let bridge = Arc::new(Mutex::new(io));
    first.track_workspace(id.clone(), channel, bridge.clone()).unwrap();
    let discover = |proxy: &HostProxy| {
        let found = {
            let mut io = bridge.lock().unwrap();
            io.send("discover");
            serde_json::from_str::<WorkspaceIdentity>(&io.read()).expect("verified identity")
        };
        assert!(found == id);
        proxy.resume_workspace(found, bridge.clone()).unwrap();
    };
    let fresh = |child: &mut std::process::Child, marker: &[u8; 4]| {
        let mut io = bridge.lock().unwrap();
        io.send("fresh");
        receive(&selected, &udp, child, marker);
        assert_eq!(io.read(), "fresh");
        eprintln!("tcp_udp_dns_ipv6=1/1/1/1");
    };
    let blocked = || {
        let mut io = bridge.lock().unwrap();
        io.send(&format!("blocked {}", upstream.port()));
        assert_eq!(io.read(), "blocked");
        let addr = loopback(*io.ports.last().unwrap());
        let _tcp = TcpListener::bind(addr).unwrap();
        let _udp = UdpSocket::bind(addr).unwrap();
        assert_eq!(selected.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
        assert_eq!(udp.recv_from(&mut [0;1024]).unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    };
    let impact = first.disable().impact.unwrap();
    assert_eq!(impact.workspaces.len(), 1);
    assert!(impact.workspaces[0].starts_with("workspace"));
    outlet.check().unwrap();
    fresh(&mut child, b"test");
    assert_eq!(first.disable_confirmed(Some(&impact.revision)).phase, HostProxyPhase::Disabled);
    assert!(outlet.check().is_err() && first.outlet().unwrap().is_none());
    blocked();
    first.shutdown().unwrap();
    let second = boot();
    discover(&second);
    assert_eq!(second.status().phase, HostProxyPhase::Disabled);
    assert!(bridge.lock().unwrap().attempts.is_empty());
    assert_eq!(second.enable().phase, HostProxyPhase::Ready);
    let outlet = second.outlet().unwrap().unwrap();
    fresh(&mut child, b"next");
    second.shutdown().unwrap();
    assert!(outlet.check().is_err());
    blocked();
    let third = boot();
    assert_eq!(third.status().phase, HostProxyPhase::Ready);
    discover(&third);
    fresh(&mut child, b"boot");
    third.detach_workspace(&id).unwrap();
    third.shutdown().unwrap();
    let mut io = bridge.lock().unwrap();
    assert_eq!(io.attempts.len(), 2);
    io.send("stop");
    assert!(child.wait().unwrap().success());
    for &port in &io.ports {
        let _tcp = TcpListener::bind(loopback(port)).unwrap();
        let _udp = UdpSocket::bind(loopback(port)).unwrap();
    }
    assert_eq!(selected.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    assert_eq!(udp.recv_from(&mut [0;1024]).unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    eprintln!("impact=1 cancel=true disabled_boot=true enabled_boot=true renewals=2 extra=0 released=tcp+udp");
}

#[test]
#[ignore = "D-218 plus independently selected D-221/D-222 offline guest case"]
fn guest_recovery() {
    assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
    let scenario = std::env::var("AISC_TEST_RECOVERY").unwrap();
    assert!(matches!(scenario.as_str(), "rotation" | "core" | "port"));
    let selected = TcpListener::bind(loopback(0)).unwrap();
    let udp = UdpSocket::bind(loopback(0)).unwrap();
    selected.set_nonblocking(true).unwrap();
    udp.set_nonblocking(true).unwrap();
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let proxy = HostProxy::controlled_socks(bundle, loopback(selected.local_addr().unwrap().port()),
                                             "192.0.2.53".parse().unwrap());
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    let outlet = proxy.outlet().unwrap().unwrap();
    let mut child = Command::new(std::env::var_os("AISC_TEST_PYTHON").unwrap())
        .current_dir(std::env::var_os("AISC_TEST_ROOT").unwrap())
        .args(["-I", "-B", "tests/integration/docker/host_recovery.py"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut io = Bridge {
        input: child.stdin.take().unwrap(),
        output: BufReader::new(child.stdout.take().unwrap()),
        ports: Vec::new(), attempts: Vec::new(),
    };
    let id = serde_json::from_str::<WorkspaceIdentity>(&io.read()).expect("initial identity");
    let channel = io.activate(&id, &outlet).unwrap();
    let port = channel.port();
    receive(&selected, &udp, &mut child, b"test");
    assert_eq!(io.read(), "ready");
    eprintln!("normal_tcp_udp_dns_ipv6=1/1/1/1");
    let bridge = Arc::new(Mutex::new(io));
    proxy.track_workspace(id.clone(), channel, bridge.clone()).unwrap();
    let conflict;
    {
        // Keep the outage observable until a distinct failed business request
        // has completed. Then release the normal lifecycle worker.
        let _guard = proxy.0.lifecycle.lock().unwrap();
        let core = outlet.core().unwrap();
        conflict = match scenario.as_str() {
            "core" => { assert!(core.stop()); None }
            "port" => {
                core.replace_listeners(Vec::new()).unwrap();
                Some((TcpListener::bind(loopback(port)).unwrap(), UdpSocket::bind(loopback(port)).unwrap()))
            }
            "rotation" => { core.channels.lock().unwrap().invalidate_test_key(&core); None }
            _ => unreachable!(),
        };
        let mut io = bridge.lock().unwrap();
        io.send(&format!("blocked {}", selected.local_addr().unwrap().port()));
        assert_eq!(io.read(), "blocked");
    }
    let deadline = Instant::now() + Duration::from_secs(150);
    let mut saw_failure = false;
    loop {
        assert!(Instant::now() < deadline, "recovery timeout");
        let status = proxy.status();
        if let Some(progress) = status.recovery.first() {
            if !saw_failure {
                eprintln!("detected={}", progress.cause);
                assert_eq!(progress.cause, if scenario == "rotation" { "authentication" } else { &scenario });
                saw_failure = true;
            }
            if progress.exhausted {
                assert_eq!(scenario, "rotation");
                std::thread::sleep(Duration::from_secs(2));
                {
                    let io = bridge.lock().unwrap();
                    assert_eq!(io.attempts.len(), 5);
                    for (pair, delay) in io.attempts.windows(2).zip([2,4,8,15]) {
                        assert!(pair[1].duration_since(pair[0]) >= Duration::from_secs(delay));
                    }
                }
                eprintln!("limit=5 manual_retry=true");
                assert!(proxy.enable().recovery.is_empty());
            }
        } else if saw_failure && status.phase == HostProxyPhase::Ready { break; }
        std::thread::sleep(Duration::from_millis(100));
    }
    {
        let mut io = bridge.lock().unwrap();
        assert_eq!(io.attempts.len(), if scenario == "rotation" { 6 } else { 1 });
        assert_ne!(io.ports[1], port);
        io.send("fresh");
        receive(&selected, &udp, &mut child, b"next");
        assert_eq!(io.read(), "fresh");
    }
    proxy.detach_workspace(&id).unwrap();
    let mut io = bridge.lock().unwrap();
    io.send("stop");
    assert!(child.wait().unwrap().success());
    assert_eq!(selected.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    assert_eq!(udp.recv_from(&mut [0;1024]).unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    drop(conflict);
    for port in &io.ports {
        let _tcp = TcpListener::bind(loopback(*port)).unwrap();
        let _udp = UdpSocket::bind(loopback(*port)).unwrap();
    }
    assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
    eprintln!("fresh_tcp_udp_dns_ipv6=1/1/1/1 extra=0 released=tcp+udp");
}
