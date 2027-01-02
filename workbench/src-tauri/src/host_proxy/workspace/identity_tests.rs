use super::*;
use crate::host_proxy::{HostProxy, HostProxyPhase};

#[test]
#[ignore = "controlled Windows bundle on the offline guest only"]
fn revoke_requires_the_current_workspace_runtime_and_container() {
    let upstream = TcpListener::bind(loopback(0)).unwrap();
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let proxy = HostProxy::controlled(bundle, loopback(upstream.local_addr().unwrap().port()));
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    let outlet = proxy.outlet().unwrap().unwrap();
    let id = WorkspaceIdentity {
        workspace_key: "a".repeat(64),
        container_id: "b".repeat(64),
        runtime_id: Uuid::new_v4().to_string(),
    };
    let channel = outlet.open_workspace(id.clone()).unwrap();
    let addr = loopback(channel.port());
    for other in [
        WorkspaceIdentity { workspace_key: "c".repeat(64), ..id.clone() },
        WorkspaceIdentity { container_id: "d".repeat(64), ..id.clone() },
        WorkspaceIdentity { runtime_id: Uuid::new_v4().to_string(), ..id.clone() },
    ] {
        assert!(channel.revoke(&other).is_err());
        assert!(TcpListener::bind(addr).is_err());
    }
    channel.revoke(&id).unwrap();
    let _tcp = TcpListener::bind(addr).unwrap();
    let _udp = UdpSocket::bind(addr).unwrap();
    let renewed = outlet.open_workspace(id).unwrap();
    drop(channel);
    assert!(TcpListener::bind(loopback(renewed.port())).is_err());
    let mut deliveries = 0;
    for _ in 0..2 {
        assert!(renewed.activate(|_| {
            deliveries += 1;
            Err(std::io::ErrorKind::BrokenPipe.into())
        }).is_err());
    }
    assert_eq!(deliveries, 1);
    drop(renewed);
    assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
}

/// The private child is the sole driver. Count *every* upstream CONNECT,
/// even one whose sender times out without seeing the response.
#[test]
#[ignore = "D-218 + D-221 offline guest; two owned runtimes and one unassociated control"]
fn guest_workspace_authorization() {
    use std::collections::HashMap;
    use std::io::{BufRead, BufReader};
    use std::process::{Command, Stdio};
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering::SeqCst};

    assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
    assert_eq!(std::env::var("AISC_TEST_CHANNEL_DENIAL").unwrap(), "1");
    let root = std::path::PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap());
    let upstream = TcpListener::bind(loopback(0)).unwrap();
    upstream.set_nonblocking(true).unwrap();
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let proxy = HostProxy::controlled(bundle, loopback(upstream.local_addr().unwrap().port()));
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    let outlet = proxy.outlet().unwrap().unwrap();
    let count = Arc::new(AtomicUsize::new(0));
    let done = Arc::new(AtomicBool::new(false));
    let receiver = {
        let count = count.clone();
        let done = done.clone();
        std::thread::spawn(move || while !done.load(SeqCst) {
            let Some(mut socket) = accept(&upstream, Duration::from_millis(100)) else { continue };
            count.fetch_add(1, SeqCst);
            assert!(connect_target(&mut socket, "192.0.2.2:8080").is_some());
            let mut mark = [0u8; 4];
            socket.read_exact(&mut mark).unwrap();
            assert!(mark == *b"test");
            socket.write_all(b"pass").unwrap();
        })
    };
    let mut child = Command::new(std::env::var_os("AISC_TEST_PYTHON").unwrap())
        .current_dir(root).args(["-I", "-B", "tests/integration/docker/host_identity.py"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    let mut active = HashMap::<String, WorkspaceChannel>::new();
    let mut released = 0;
    for line in BufReader::new(child.stdout.take().unwrap()).lines() {
        let request: Value = serde_json::from_str(&line.unwrap()).unwrap();
        match request["operation"].as_str().unwrap() {
            "open" => {
                let id: WorkspaceIdentity = serde_json::from_value(request["identity"].clone()).unwrap();
                let rid = id.runtime_id.clone();
                let channel = outlet.open_workspace(id).unwrap();
                assert!(channel.activate(|bytes| input.write_all(bytes)).is_ok());
                assert!(active.insert(rid, channel).is_none());
            }
            "revoke" => {
                let id: WorkspaceIdentity = serde_json::from_value(request["identity"].clone()).unwrap();
                if let Some(channel) = active.get(&id.runtime_id) {
                    channel.revoke(&id).unwrap();
                    let addr = loopback(channel.port());
                    let _tcp = TcpListener::bind(addr).expect("TCP release");
                    let _udp = UdpSocket::bind(addr).expect("UDP release");
                    active.remove(&id.runtime_id);
                    released += 1;
                }
                writeln!(input, "true").unwrap();
            }
            "count" => {
                assert!(!receiver.is_finished());
                writeln!(input, "{}", count.load(SeqCst)).unwrap();
            }
            "management" => writeln!(input, "{}", outlet.core().unwrap().control_port()).unwrap(),
            _ => panic!("unexpected synthetic operation"),
        }
    }
    drop(input);
    let success = child.wait().unwrap().success();
    done.store(true, SeqCst);
    receiver.join().unwrap();
    assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
    assert!(success && active.is_empty());
    assert_eq!(released, 3);
    eprintln!("released=3 tcp+udp=true received={}", count.load(SeqCst));
}
