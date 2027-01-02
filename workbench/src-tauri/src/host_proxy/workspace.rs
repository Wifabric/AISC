use super::{core::{loopback, Core}, windows, HostOutlet, BLOCKED};
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::{json, Value};
use std::{
    io::{Read, Write},
    net::{TcpListener, TcpStream, UdpSocket},
    sync::Arc,
    time::{Duration, Instant},
};
use uuid::Uuid;

pub(super) const LOOPBACK_INCOMPATIBLE: &str = "Docker 无法通过回环地址完成工作区通道认证，当前环境不兼容。";
const CHANNEL: &str = "本机工作区通道不可用，已阻止外网访问。";

#[derive(serde::Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub(crate) struct WorkspaceIdentity {
    pub workspace_key: String,
    pub runtime_id: String,
    pub container_id: String,
}

impl WorkspaceIdentity {
    pub(super) fn valid(&self) -> bool {
        let digest = |s: &str| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
        digest(&self.workspace_key) && digest(&self.container_id)
            && Uuid::parse_str(&self.runtime_id).is_ok_and(|id| id.get_version_num() == 4 && id.to_string() == self.runtime_id)
    }
}

struct Listener {
    identity: WorkspaceIdentity,
    lease: Uuid,
    nonce: String,
    last_seen: Option<Instant>,
    port: u16,
    key: String,
}

impl Listener {
    fn config(&self) -> Value {
        json!({
            "type": "shadowsocks", "name": self.identity.runtime_id,
            "listen": "127.0.0.1", "port": self.port, "udp": true,
            "cipher": "2022-blake3-aes-128-gcm", "password": self.key,
        })
    }

    fn owned(&self, pid: u32) -> bool {
        windows::owned_udp(self.port, pid)
            && TcpStream::connect_timeout(&loopback(self.port).into(), Duration::from_millis(750))
                .is_ok_and(|s| windows::owned_peer(&s, pid))
    }
}

#[derive(Default)]
pub(super) struct Channels(Vec<Listener>);

impl Channels {
    #[cfg(test)]
    pub(super) fn invalidate_test_key(&self, core: &Core) {
        assert_eq!(self.0.len(), 1);
        let mut config = self.0[0].config();
        config["password"] = STANDARD.encode(Uuid::new_v4().as_bytes()).into();
        core.replace_listeners(Vec::new()).expect("retire synthetic listener");
        core.replace_listeners(vec![config]).expect("rotate synthetic listener");
        assert!(self.0[0].owned(core.pid()));
    }

    // Consume only local verifier traffic. Serialize with grant activation,
    // which also reads this socket and must see its own challenge response.
    pub(super) fn heartbeats(&mut self, core: &Core) {
        let Ok(addr) = core.receiver.local_addr() else { return };
        for _ in 0..self.0.len().saturating_mul(2) {
            let Some(mut socket) = accept(&core.receiver, Duration::from_millis(1)) else { break };
            let mut reply = [0; 32];
            if connect_target(&mut socket, &format!("192.0.2.1:{}", addr.port())).is_some()
                && socket.read_exact(&mut reply).is_ok() {
                if let Some(entry) = self.0.iter_mut().find(|c| c.nonce.as_bytes() == reply) {
                    entry.last_seen = Some(Instant::now());
                    let _ = socket.write_all(b"OK");
                }
            }
        }
    }

    fn apply(&self, core: &Core) -> Result<(), String> {
        if core.replace_listeners(self.0.iter().map(Listener::config).collect()).is_none() {
            // An ambiguous acknowledgement may leave a credential live.
            core.stop();
            return Err(CHANNEL.into());
        }
        Ok(())
    }
}

/// The owner retains this grant for exactly one running container. Never
/// serialize it into runtime state, a Serve result or a diagnostic event.
pub(crate) struct WorkspaceChannel {
    core: Arc<Core>,
    lease: Uuid,
    port: u16,
}

impl HostOutlet {
    pub(crate) fn open_workspace(&self, identity: WorkspaceIdentity) -> Result<WorkspaceChannel, String> {
        let core = self.core()?;
        let mut channels = core.channels.lock().map_err(|_| BLOCKED)?;
        if !identity.valid() || channels.0.iter().any(|c| {
            c.identity.runtime_id == identity.runtime_id || c.identity.container_id == identity.container_id
        }) {
            return Err(CHANNEL.into());
        }
        let mut identity = identity;
        for _ in 0..5 {
            let tcp = TcpListener::bind(loopback(0)).map_err(|_| CHANNEL)?;
            let port = tcp.local_addr().map_err(|_| CHANNEL)?.port();
            let Ok(udp) = UdpSocket::bind(loopback(port)) else { continue };
            let mut key = [0; 16];
            getrandom::fill(&mut key).map_err(|_| CHANNEL)?;
            let lease = Uuid::new_v4();
            channels.0.push(Listener {
                identity, lease, nonce: Uuid::new_v4().simple().to_string(),
                last_seen: None, port, key: STANDARD.encode(key),
            });
            drop((tcp, udp));
            channels.apply(&core)?;
            if channels.0.last().unwrap().owned(core.pid()) && self.check().is_ok() {
                drop(channels);
                return Ok(WorkspaceChannel { core, lease, port });
            }
            identity = channels.0.pop().unwrap().identity;
            channels.apply(&core)?;
        }
        Err(CHANNEL.into())
    }
}

fn accept(listener: &TcpListener, timeout: Duration) -> Option<TcpStream> {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        match listener.accept() {
            Ok((socket, _)) => {
                // Winsock inherits the nonblocking listener mode. This connection
                // still needs to wait for the client's reply after HTTP CONNECT.
                socket.set_nonblocking(false).ok()?;
                let bound = Some(Duration::from_secs(2));
                socket.set_read_timeout(bound).ok()?;
                socket.set_write_timeout(bound).ok()?;
                return Some(socket);
            }
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock =>
                std::thread::sleep(Duration::from_millis(20)),
            _ => return None,
        }
    }
    None
}

fn connect_target(socket: &mut TcpStream, expected: &str) -> Option<()> {
    let mut header = Vec::new();
    while !header.ends_with(b"\r\n\r\n") {
        if header.len() >= 4096 { return None; }
        let mut byte = [0];
        socket.read_exact(&mut byte).ok()?;
        header.push(byte[0]);
    }
    if !header.starts_with(format!("CONNECT {expected} HTTP/1.").as_bytes()) { return None; }
    socket.write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n").ok()
}

impl WorkspaceChannel {
    /// Deliver once through a private child pipe. A successful Docker exec
    /// alone does not prove this runtime reached the owned core.
    pub(crate) fn activate(
        &self, deliver: impl FnOnce(&[u8]) -> std::io::Result<()>,
    ) -> Result<(), String> {
        let mut channels = self.core.channels.lock().map_err(|_| BLOCKED)?;
        let channel = channels.0.iter_mut().find(|c| c.lease == self.lease).ok_or(BLOCKED)?;
        if channel.last_seen.is_some() || !self.core.running() { return Err(BLOCKED.into()); }
        let result = self.deliver_once(channel, deliver);
        channel.last_seen = Some(Instant::now());
        drop(channels);
        if result.is_err() {
            self.release(None)?;
        }
        result
    }

    fn deliver_once(
        &self, channel: &Listener, deliver: impl FnOnce(&[u8]) -> std::io::Result<()>,
    ) -> Result<(), String> {
        let nonce = &channel.nonce;
        let health = self.core.receiver.local_addr().map_err(|_| CHANNEL)?.port();
        let grant = json!({
            "port": self.port, "key": channel.key,
            "runtime_id": channel.identity.runtime_id, "workspace_key": channel.identity.workspace_key,
            "health": health, "nonce": nonce, "resolver": self.core.resolver,
        });
        deliver(format!("{grant}\n").as_bytes()).map_err(|_| CHANNEL)?;
        let deadline = Instant::now() + Duration::from_secs(18);
        while let Some(mut socket) = accept(&self.core.receiver, deadline.saturating_duration_since(Instant::now())) {
            if connect_target(&mut socket, &format!("192.0.2.1:{health}")).is_none() { continue; }
            let mut reply = [0; 32];
            if socket.read_exact(&mut reply).is_ok() && reply == nonce.as_bytes() && self.core.running() {
                return socket.write_all(b"OK").map_err(|_| CHANNEL.into());
            }
        }
        Err(LOOPBACK_INCOMPATIBLE.into())
    }

    pub(super) fn matches(&self, id: &WorkspaceIdentity, outlet: &HostOutlet) -> bool {
        if !outlet.core().is_ok_and(|core| Arc::ptr_eq(&core, &self.core)) { return false; }
        self.core.channels.lock().is_ok_and(|channels| channels.0.iter().any(|c|
            c.lease == self.lease && c.last_seen.is_some() && &c.identity == id))
    }

    pub(super) fn interruption(&self, now: Instant) -> Option<&'static str> {
        let channels = self.core.channels.lock().ok()?;
        let Some(c) = channels.0.iter().find(|c| c.lease == self.lease) else { return Some("identity"); };
        if !c.owned(self.core.pid()) { return Some("port"); }
        if c.last_seen.is_none_or(|last| now.saturating_duration_since(last) >= Duration::from_secs(12)) {
            return Some("authentication");
        }
        None
    }

    pub(crate) fn port(&self) -> u16 { self.port }

    /// Acknowledgement to the trusted lifecycle owner, never to a workspace.
    pub(crate) fn revoke(&self, identity: &WorkspaceIdentity) -> Result<(), String> {
        self.release(Some(identity))
    }

    fn release(&self, expected: Option<&WorkspaceIdentity>) -> Result<(), String> {
        let Ok(mut channels) = self.core.channels.lock() else {
            self.core.stop();
            return Err(BLOCKED.into());
        };
        // A late Drop or duplicate stop must never act on a recycled port.
        let Some(index) = channels.0.iter().position(|c| c.lease == self.lease) else {
            return Ok(());
        };
        if expected.is_some_and(|id| *id != channels.0[index].identity) {
            return Err(CHANNEL.into());
        }
        channels.0.remove(index);
        if self.core.running() {
            channels.apply(&self.core)?;
            if windows::owned_udp(self.port, self.core.pid())
                || TcpStream::connect_timeout(&loopback(self.port).into(), Duration::from_millis(200))
                    .is_ok_and(|s| windows::owned_peer(&s, self.core.pid()))
            {
                self.core.stop();
                return Err(CHANNEL.into());
            }
        }
        Ok(())
    }
}

impl Drop for WorkspaceChannel {
    fn drop(&mut self) {
        let _ = self.release(None);
    }
}

/// Read the owner's revocation independently of the business receiver.
/// Rollback can precede the first business request.
#[cfg(test)]
pub(super) fn serve_guest(
    mut runtime: std::process::Child,
    mut reader: std::io::BufReader<std::process::ChildStdout>,
    mut input: std::process::ChildStdin,
    channel: WorkspaceChannel,
    receive: impl FnOnce(&mut std::process::Child),
) {
    use std::io::BufRead;
    std::thread::scope(|scope| {
        let revoke = scope.spawn(move || {
            let mut request = String::new();
            reader.read_line(&mut request).unwrap();
            let identity = serde_json::from_str(&request).expect("runtime revocation");
            channel.revoke(&identity).unwrap();
            input.write_all(b"OK\n").unwrap();
        });
        receive(&mut runtime);
        let status = runtime.wait().unwrap();
        revoke.join().unwrap();
        assert!(status.success(), "workspace driver failed");
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::host_proxy::{HostProxy, HostProxyPhase};
    use std::net::{TcpListener, UdpSocket};

    #[test]
    #[ignore = "controlled Windows bundle and synthetic loopback only"]
    fn workspace_channels_have_disjoint_loopback_ports_and_release_both_transports() {
        let upstream = TcpListener::bind("127.0.0.1:0").unwrap();
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let proxy = HostProxy::controlled(bundle, loopback(upstream.local_addr().unwrap().port()));
        assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
        let outlet = proxy.outlet().unwrap().unwrap();
        let identity = |c: &str| WorkspaceIdentity {
            workspace_key: c.repeat(64),
            runtime_id: Uuid::new_v4().to_string(),
            container_id: c.repeat(64),
        };
        let a = outlet.open_workspace(identity("a")).unwrap();
        let b = outlet.open_workspace(identity("b")).unwrap();
        assert_ne!(a.port(), b.port());
        let addr = loopback(a.port());
        assert!(TcpListener::bind(addr).is_err());
        assert!(UdpSocket::bind(addr).is_err());
        drop(a);
        let _tcp = TcpListener::bind(addr).unwrap();
        let _udp = UdpSocket::bind(addr).unwrap();
        assert!(TcpListener::bind(loopback(b.port())).is_err());
        drop(b);
        assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
    }

    #[test]
    #[ignore = "only on the isolated offline Docker Desktop guest"]
    fn guest_workspace_tcp_delivery() {
        use std::io::{BufRead, BufReader, Write};
        use std::process::{Command, Stdio};

        assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
        let root = std::path::PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap());
        let upstream = TcpListener::bind(loopback(0)).unwrap();
        upstream.set_nonblocking(true).unwrap();
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let proxy = HostProxy::controlled(bundle, loopback(upstream.local_addr().unwrap().port()));
        let status = proxy.enable();
        assert_eq!(status.phase, HostProxyPhase::Ready, "{status:?}");
        let outlet = proxy.outlet().unwrap().unwrap();
        let mut runtime = Command::new(std::env::var_os("AISC_TEST_PYTHON").unwrap())
            .current_dir(&root).args(["-I", "-B", "tests/integration/docker/host_channel.py"])
            .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        let mut reader = BufReader::new(runtime.stdout.take().unwrap());
        let mut request = String::new();
        reader.read_line(&mut request).unwrap();
        let identity: WorkspaceIdentity = serde_json::from_str(&request).expect("runtime identity");
        let channel = outlet.open_workspace(identity).unwrap();
        let addr = loopback(channel.port());
        let mut input = runtime.stdin.take().unwrap();
        let sent = channel.activate(|bytes| input.write_all(bytes));
        if let Err(e) = sent {
            drop(input);
            let _ = runtime.wait();
            panic!("{e}");
        }
        eprintln!("channel_nonce_verified=true");
        serve_guest(runtime, reader, input, channel, |runtime| {
            let deadline = Instant::now() + Duration::from_secs(60);
            let mut socket = loop {
                if let Some(socket) = accept(&upstream, Duration::from_millis(100)) {
                    break socket;
                }
                assert!(runtime.try_wait().unwrap().is_none(), "driver exited before TCP delivery");
                assert!(Instant::now() < deadline, "selected receiver timeout");
            };
            assert!(connect_target(&mut socket, "192.0.2.2:8080").is_some());
            let mut mark = [0u8; 4];
            socket.read_exact(&mut mark).unwrap();
            assert_eq!(&mark, b"test");
            socket.write_all(b"pass").unwrap();
        });
        assert_eq!(upstream.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
        let _tcp = TcpListener::bind(addr).unwrap();
        let _udp = UdpSocket::bind(addr).unwrap();
        assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
        eprintln!("selected=1 extra=0 released=tcp+udp");
    }
}

#[cfg(test)]
mod identity_tests;
