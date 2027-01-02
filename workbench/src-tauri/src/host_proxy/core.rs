use super::Outbound;
use crate::host_proxy_resources::VerifiedResources;
use base64::{engine::general_purpose::STANDARD, Engine};
use serde_json::json;
use std::{
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddrV4, TcpListener, TcpStream},
    process::Child,
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};
use uuid::Uuid;

const PROCESS: &str = "宿主代理核心未能安全启动或已退出。";
const CONTROL: &str = "宿主代理控制接口未通过身份或版本核验。";
const DATA: &str = "宿主代理本地出口未通过认证和传输检查。";
const TIMEOUT: Duration = Duration::from_millis(750);

pub(super) fn loopback(port: u16) -> SocketAddrV4 {
    SocketAddrV4::new(Ipv4Addr::LOCALHOST, port)
}

struct Endpoint {
    addr: SocketAddrV4,
    secret: String,
}

impl Endpoint {
    fn reserve() -> Result<(Self, TcpListener), String> {
        let listener = TcpListener::bind(loopback(0)).map_err(|_| PROCESS)?;
        let port = listener.local_addr().map_err(|_| PROCESS)?.port();
        Ok((Self { addr: loopback(port), secret: Uuid::new_v4().simple().to_string() }, listener))
    }

    fn connect(&self, pid: u32) -> Option<TcpStream> {
        let stream = TcpStream::connect_timeout(&self.addr.into(), TIMEOUT).ok()?;
        stream.set_read_timeout(Some(TIMEOUT)).ok()?;
        stream.set_write_timeout(Some(TIMEOUT)).ok()?;
        #[cfg(windows)]
        if !super::windows::owned_peer(&stream, pid) { return None; }
        Some(stream)
    }
}

pub(super) struct Core {
    child: Mutex<Child>,
    #[cfg(windows)]
    job: Option<std::os::windows::io::OwnedHandle>,
    _home: tempfile::TempDir,
    // Keep the sole loopback health destination reserved for this generation.
    pub(super) receiver: TcpListener,
    #[cfg(windows)]
    pub(super) resolver: Option<Ipv4Addr>,
    #[cfg(windows)]
    pub(super) channels: Mutex<super::workspace::Channels>,
    #[cfg(windows)]
    base: serde_json::Value,
    control: Endpoint,
    http: Endpoint,
    pub(super) version: String,
}

impl Core {
    #[cfg(not(windows))]
    pub(super) fn launch(_: VerifiedResources, _: &Outbound) -> Result<Self, String> {
        Err("宿主代理需要 Windows。".into())
    }

    #[cfg(windows)]
    pub(super) fn launch(resources: VerifiedResources, outbound: &Outbound) -> Result<Self, String> {
        use std::{os::windows::process::CommandExt, process::{Command, Stdio}};

        let home = tempfile::tempdir().map_err(|_| PROCESS)?;
        for name in ["country.mmdb", "geoip.metadb", "geosite.dat"] {
            std::fs::copy(resources.directory.join(name), home.path().join(name)).map_err(|_| PROCESS)?;
        }
        let (control, reserved_control) = Endpoint::reserve()?;
        let (http, reserved_http) = Endpoint::reserve()?;
        let receiver = TcpListener::bind(loopback(0)).map_err(|_| DATA)?;
        receiver.set_nonblocking(true).map_err(|_| DATA)?;
        let port = receiver.local_addr().map_err(|_| DATA)?.port();
        // Only the reserved health target can use DIRECT in production.
        let mut rules = vec![format!("AND,((NETWORK,TCP),(IP-CIDR,127.0.0.1/32,no-resolve),(DST-PORT,{port})),DIRECT")];
        #[cfg(test)]
        if let Some(target) = outbound.direct_target {
            rules.push(format!("AND,((IP-CIDR,{}/32,no-resolve),(DST-PORT,{})),DIRECT", target.ip(), target.port()));
        }
        rules.push(format!("AND,((NETWORK,TCP),(IP-CIDR,192.0.2.1/32,no-resolve),(DST-PORT,{port})),workspace-check"));
        // A delayed heartbeat from a previous generation must never reach
        // the selected external upstream.
        rules.push("IP-CIDR,192.0.2.1/32,REJECT,no-resolve".into());
        // HTTP has no UDP transport. Never allow an unsupported network
        // to fall through to mihomo's unmatched direct path.
        let (kind, resolver) = match outbound.transport {
            super::Transport::Http => {
                rules.push("NETWORK,UDP,REJECT".to_owned());
                ("http", None)
            }
            super::Transport::Socks5 { resolver } => ("socks5", Some(resolver)),
        };
        rules.push("MATCH,selected".to_owned());
        // Never fall through to implicit DIRECT for an unsupported network.
        rules.push("MATCH,REJECT".to_owned());
        let config = json!({
            "mode": "rule", "allow-lan": false, "port": http.addr.port(),
            "external-controller": control.addr.to_string(), "secret": control.secret,
            "authentication": [format!("aisc:{}", http.secret)], "skip-auth-prefixes": [],
            "log-level": "silent", "geo-auto-update": false, "find-process-mode": "off",
            "tun": {"enable": false}, "dns": {"enable": false}, "ipv6": true,
            "proxies": [{"type": kind, "name": "selected", "server": outbound.server.ip().to_string(),
                        "port": outbound.server.port(), "udp": resolver.is_some()},
                        {"type": "http", "name": "workspace-check", "server": "127.0.0.1", "port": port}],
            "rules": rules
        });
        let child = Command::new(resources.executable)
            .current_dir(home.path()).env_clear()
            .env("SystemRoot", std::env::var_os("SystemRoot").ok_or(PROCESS)?)
            .arg("-d").arg(home.path()).args(["-f", "-"])
            .creation_flags(0x08000000)
            .stdin(Stdio::piped()).stdout(Stdio::null()).stderr(Stdio::null())
            .spawn().map_err(|_| PROCESS)?;
        let mut core = Self {
            child: Mutex::new(child),
            job: None,
            _home: home,
            receiver,
            resolver,
            channels: Mutex::default(),
            base: config,
            control,
            http,
            version: resources.version,
        };
        let child = core.child.get_mut().unwrap();
        core.job = Some(super::windows::supervise(child).ok_or(PROCESS)?);
        drop((reserved_control, reserved_http));
        // Private inherited pipe. No secrets in argv, environment or files.
        child.stdin.take().ok_or(PROCESS)?.write_all(core.base.to_string().as_bytes()).map_err(|_| PROCESS)?;
        let deadline = Instant::now() + Duration::from_secs(8);
        let mut failure = CONTROL;
        while Instant::now() < deadline {
            if !core.running() { return Err(PROCESS.into()); }
            if core.verified_control() {
                failure = DATA;
                if core.probe().is_some() && core.running() {
                    return Ok(core);
                }
            }
            thread::sleep(Duration::from_millis(80));
        }
        Err(failure.into())
    }

    pub(super) fn running(&self) -> bool {
        matches!(self.child.lock().unwrap().try_wait(), Ok(None))
    }

    pub(super) fn proxy(&self) -> Result<reqwest::Proxy, String> {
        let proxy = reqwest::Proxy::all(format!("http://{}", self.http.addr)).map_err(|_| DATA)?;
        Ok(proxy.basic_auth("aisc", &self.http.secret))
    }

    #[cfg(all(windows, test))]
    pub(super) fn control_port(&self) -> u16 { self.control.addr.port() }

    pub(super) fn pid(&self) -> u32 {
        self.child.lock().unwrap().id()
    }

    // Keep operations typed and local to the owned core. Channel management
    // can add fixed actions here without sharing the credential or a URL.
    fn version_reply(&self, authenticated: bool) -> Option<String> {
        let mut conn = self.control.connect(self.pid())?;
        let auth = if authenticated {
            format!("Authorization: Bearer {}\r\n", self.control.secret)
        } else { String::new() };
        write!(conn, "GET /version HTTP/1.1\r\nHost: {}\r\n{auth}Connection: close\r\n\r\n", self.control.addr).ok()?;
        let mut reply = String::new();
        conn.take(4096).read_to_string(&mut reply).ok()?;
        Some(reply)
    }

    pub(super) fn verified_control(&self) -> bool {
        if !self.version_reply(false).is_some_and(|r| r.starts_with("HTTP/1.1 401 ")) {
            return false;
        }
        let Some(reply) = self.version_reply(true) else { return false; };
        let Some((head, body)) = reply.split_once("\r\n\r\n") else { return false; };
        head.starts_with("HTTP/1.1 200 ") && serde_json::from_str::<serde_json::Value>(body)
            .is_ok_and(|v| v["version"] == self.version)
    }

    #[cfg(windows)]
    pub(super) fn replace_listeners(&self, listeners: Vec<serde_json::Value>) -> Option<()> {
        let mut config = self.base.clone();
        config["listeners"] = listeners.into();
        let body = json!({"payload": config.to_string()}).to_string();
        let mut conn = self.control.connect(self.pid())?;
        write!(conn, "PUT /configs?force=true HTTP/1.1\r\nHost: {}\r\nAuthorization: Bearer {}\r\n\
            Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            self.control.addr, self.control.secret, body.len()).ok()?;
        let mut status = [0; 12];
        conn.read_exact(&mut status).ok()?;
        (&status == b"HTTP/1.1 204").then_some(())
    }

    fn probe(&self) -> Option<()> {
        let addr = self.receiver.local_addr().ok()?;
        let request = format!("HEAD http://{addr}/ HTTP/1.1\r\nHost: {addr}\r\nConnection: close\r\n");
        let mut anonymous = self.http.connect(self.pid())?;
        write!(anonymous, "{request}\r\n").ok()?;
        let mut status = [0;12];
        anonymous.read_exact(&mut status).ok()?;
        if &status != b"HTTP/1.1 407" { return None; }
        let mut client = self.http.connect(self.pid())?;
        let credentials = STANDARD.encode(format!("aisc:{}", self.http.secret));
        write!(client, "{request}Proxy-Authorization: Basic {credentials}\r\n\r\n").ok()?;
        let deadline = Instant::now() + TIMEOUT;
        let mut server = loop {
            match self.receiver.accept() {
                Ok((server, _)) => break server,
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock && Instant::now() < deadline => thread::sleep(Duration::from_millis(10)),
                _ => return None
            }
        };
        server.set_nonblocking(false).ok()?;
        server.set_read_timeout(Some(TIMEOUT)).ok()?;
        server.set_write_timeout(Some(TIMEOUT)).ok()?;
        let mut head = [0u8;4096];
        let mut n = 0;
        while !head[..n].ends_with(b"\r\n\r\n") {
            let bytes = server.read(&mut head[n..]).ok()?;
            if bytes == 0 { return None; }
            n += bytes;
        }
        if !head.starts_with(b"HEAD / HTTP/1.") { return None; }
        let challenge = Uuid::new_v4().simple().to_string();
        write!(server, "HTTP/1.1 204 No Content\r\nX-Health: {challenge}\r\nConnection: close\r\n\r\n").ok()?;
        drop(server);
        let mut reply = String::new();
        client.take(4096).read_to_string(&mut reply).ok()?;
        (reply.starts_with("HTTP/1.1 204 ") && reply.contains(&challenge)).then_some(())
    }

    pub(super) fn stop(&self) -> bool {
        let mut child = self.child.lock().unwrap();
        if matches!(child.try_wait(), Ok(Some(_))) { return true; }
        child.kill().is_ok() && child.wait().is_ok()
    }
}

impl Drop for Core {
    fn drop(&mut self) {
        self.stop();
    }
}
