//! Normal-path development check using T03's real core and isolated receivers.
use super::*;
use crate::host_proxy::{HostProxy, HostProxyPhase};
use std::net::{Ipv4Addr, SocketAddrV4};
use std::sync::{Arc, Mutex};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};

async fn head(socket: &mut TcpStream) -> String {
    let mut buf = Vec::new();
    while !buf.ends_with(b"\r\n\r\n") {
        buf.push(socket.read_u8().await.unwrap());
        assert!(buf.len() < 8192);
    }
    let request = String::from_utf8(buf).unwrap().to_ascii_lowercase();
    assert!(!request.contains("authorization:"));
    assert!(!request.contains("referer:"));
    request
}

struct Receiver {
    addr: SocketAddrV4,
    paths: Arc<Mutex<Vec<String>>>,
    task: tokio::task::JoinHandle<()>,
}

impl Receiver {
    async fn start(tunnel: bool) -> Self {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
        let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, listener.local_addr().unwrap().port());
        let paths = Arc::new(Mutex::new(Vec::new()));
        let seen = paths.clone();
        let task = tokio::spawn(async move {
            loop {
                let (mut socket, _) = listener.accept().await.unwrap();
                if tunnel {
                    assert!(head(&mut socket).await.starts_with("connect 127.0.0.1:"));
                    socket.write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n").await.unwrap();
                }
                let request = head(&mut socket).await;
                let path = request.split_whitespace().nth(1).unwrap();
                seen.lock().unwrap().push(path.to_owned());
                let mut headers = String::new();
                let body = match path {
                    "/atom" => "<entry><id>test/v2.0.0</id></entry>".into(),
                    "/v2.0.0/src/aisc/version" => "0.4.0".into(),
                    "/sha" => body_hash(b"package"),
                    "/setup" | "/import" => {
                        headers = format!("Location: {path}-redirect\r\n");
                        String::new()
                    }
                    "/setup-redirect" => "package".into(),
                    "/import-redirect" | "/refresh" => {
                        headers = "Subscription-Userinfo: total=123\r\n".into();
                        "sample".into()
                    }
                    _ => "control".into()
                };
                let status = match path {
                    "/restricted" | "/private-marker" => "403 Forbidden",
                    _ if headers.starts_with("Location:") => "302 Found",
                    _ => "200 OK",
                };
                let response = format!(
                    "HTTP/1.1 {status}\r\n{headers}Connection: close\r\nContent-Length: {}\r\n\r\n{body}", body.len()
                );
                socket.write_all(response.as_bytes()).await.unwrap();
            }
        });
        Self { addr, paths, task }
    }

    fn assert_paths(&self, paths: &[&str]) {
        assert!(!self.task.is_finished());
        assert_eq!(*self.paths.lock().unwrap(), paths);
    }
}

impl Drop for Receiver {
    fn drop(&mut self) {
        self.task.abort();
    }
}

#[tokio::test]
#[ignore = "requires an approved offline AISC_TEST_HOST_BUNDLE"]
async fn managed_update_and_subscription_reach_selected_receiver_including_redirects() {
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let upstream = Receiver::start(true).await;
    let direct = Receiver::start(false).await;
    let origin = Receiver::start(false).await;
    let proxy = HostProxy::controlled(bundle, upstream.addr).with_direct_target(direct.addr);
    let root = format!("http://{}", origin.addr);
    let control = client_builder(None).unwrap().get(format!("{root}/control")).send().await.unwrap();
    assert_eq!(control.status(), 200);
    let status = proxy.enable();
    assert_eq!(status.phase, HostProxyPhase::Ready, "{status:?}");
    tokio::time::timeout(Duration::from_secs(12), async {
        let info = check_update(
            &proxy, "1.0.0".into(), None,
            UpdateEndpoints {
                atom: &format!("{root}/atom"),
                api: &format!("{root}/api"),
                raw: &root,
            },
        ).await.unwrap();
        assert_eq!(info.latest.as_deref(), Some("2.0.0"));
        assert_eq!(info.cli_latest.as_deref(), Some("0.4.0"));
        let (response, expected) = fetch_update(
            &proxy, &format!("{root}/setup"), &format!("{root}/sha"),
        ).await.unwrap();
        let temp = tempfile::tempdir().unwrap();
        let dest = temp.path().join("fixture.bin");
        stage_update_response(response, &dest, &expected, None, |_| {}).await.unwrap();
        assert_eq!(std::fs::read(&dest).unwrap(), b"package");
        for path in ["import", "refresh"] {
            let dl = crate::subscription::fetch(&proxy, Some(&format!("{root}/{path}")))
                .await.unwrap().expect("must not delegate to urllib");
            assert_eq!(dl.body, b"sample");
            assert_eq!(dl.userinfo.as_deref(), Some("total=123"));
        }
        let Err(no_url) = crate::subscription::fetch(&proxy, None).await else {
            panic!("no saved URL must not start a Python fetch");
        };
        assert!(no_url.message.contains("导入"));
        let dl = crate::subscription::fetch(&proxy, Some(&format!("http://{}/direct", direct.addr)))
            .await.unwrap().unwrap();
        assert_eq!(dl.body, b"control");

        // Ordinary HTTP refusals from a synthetic endpoint. The API fallback
        // and the Python downloader must not get a second chance.
        let denied = check_update(
            &proxy, "1.0.0".into(), None,
            UpdateEndpoints {
                atom: &format!("{root}/restricted"),
                api: &format!("{root}/api"),
                raw: &root,
            },
        ).await.unwrap_err();
        assert!(denied.technical_detail.unwrap().contains("403"));
        let Err(sub_error) = crate::subscription::fetch(&proxy, Some(&format!("{root}/private-marker"))).await else {
            panic!("refused subscription must not fall back");
        };
        let message = serde_json::to_string(&sub_error).unwrap();
        assert!(!message.contains("private-marker") && !message.contains("control"));
        assert!(sub_error.message.contains("宿主代理") && sub_error.message.contains("403"));
    }).await.unwrap();
    assert_eq!(proxy.status().phase, HostProxyPhase::Ready);
    assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
    assert!(crate::subscription::fetch(&proxy, None).await.unwrap().is_none());
    upstream.assert_paths(&[
        "/atom", "/v2.0.0/src/aisc/version", "/sha", "/setup", "/setup-redirect",
        "/import", "/import-redirect", "/refresh",
        "/restricted", "/private-marker",
    ]);
    direct.assert_paths(&["/direct"]);
    origin.assert_paths(&["/control"]);
}
