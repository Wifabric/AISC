//! Offline synthetic destination. No fixture endpoint is allowed by the
//! production loader just for the sake of this test.
use super::read_image;
use crate::host_proxy::{HostProxy, HostProxyPhase};
use std::net::{Ipv4Addr, SocketAddrV4};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::time::{timeout, Duration};

async fn head(socket: &mut TcpStream) -> String {
    let mut buf = Vec::new();
    while !buf.ends_with(b"\r\n\r\n") {
        buf.push(socket.read_u8().await.unwrap());
        assert!(buf.len() < 8192);
    }
    let request = String::from_utf8(buf).unwrap().to_ascii_lowercase();
    for header in ["authorization:", "referer:", "cookie:"] {
        assert!(!request.contains(header));
    }
    request
}

#[tokio::test]
#[ignore = "requires approved offline AISC_TEST_HOST_BUNDLE"]
async fn embedded_image_follows_only_safe_redirects_on_the_selected_core() {
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let upstream = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await.unwrap();
    let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, upstream.local_addr().unwrap().port());
    let proxy = HostProxy::controlled(bundle, addr);
    let status = proxy.enable();
    assert_eq!(status.phase, HostProxyPhase::Ready, "{status:?}");
    let receiver = async {
        for (path, response) in [
            ("start", "302 Found\r\nLocation: /final.png\r\nContent-Length: 0\r\n\r\n"),
            ("final", "200 OK\r\nContent-Type: image/gif\r\nContent-Length: 34\r\n\r\n"),
            ("redirect", "302 Found\r\nLocation: http://127.0.0.1/denied.png\r\nContent-Length: 0\r\n\r\n"),
            ("html", "200 OK\r\nContent-Type: text/html\r\nContent-Length: 6\r\n\r\nGIF89a"),
            ("svg", "200 OK\r\nContent-Type: image/png\r\nContent-Length: 6\r\n\r\n<svg/>"),
            ("large", "200 OK\r\nContent-Type: image/png\r\nContent-Length: 8388609\r\n\r\n"),
            ("denied", "403 Forbidden\r\nContent-Length: 0\r\n\r\n"),
        ] {
            let (mut socket, _) = upstream.accept().await.unwrap();
            assert!(head(&mut socket).await.starts_with("connect images.example:80 "));
            socket.write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n").await.unwrap();
            assert!(head(&mut socket).await.starts_with(&format!("get /{path}.png ")));
            socket.write_all(format!("HTTP/1.1 {response}").as_bytes()).await.unwrap();
            if path == "final" {
                // Complete 1×1 GIF, no external asset.
                socket.write_all(b"GIF89a\x01\0\x01\0\x80\0\0\0\0\0\xff\xff\xff,\0\0\0\0\x01\0\x01\0\0\x02\x01L\0;").await.unwrap();
            }
        }
    };
    let client = async {
        let data = read_image(&proxy, "http://images.example/start.png").await.unwrap();
        assert_eq!(data, "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==");
        for path in ["redirect", "html", "svg", "large", "denied"] {
            let url = format!("http://images.example/{path}.png");
            let error = read_image(&proxy, &url).await.unwrap_err();
            assert!(!error.contains(path));
        }
    };
    timeout(Duration::from_secs(10), async { tokio::join!(receiver, client) }).await.unwrap();
    assert!(timeout(Duration::from_millis(200), upstream.accept()).await.is_err());
    assert_eq!(proxy.status().phase, HostProxyPhase::Ready);
    assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
}
