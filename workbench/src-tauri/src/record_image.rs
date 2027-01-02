//! Record images are untrusted. The renderer receives a raster data URL or a
//! fixed error, never a transport handle, response headers or network errors.
use crate::host_proxy::{HostOutlet, HostProxy};
use crate::workspace::{record_image_data_url, RECORD_IMAGE_MAX};
use reqwest::{header, Client, Url};
use std::time::Duration;

const UNAVAILABLE: &str = "图片不可用。";
const BLOCKED: &str = "宿主代理未就绪，图片不可用。";

#[tauri::command]
pub async fn record_web_image(proxy: tauri::State<'_, HostProxy>, url: String) -> Result<String, &'static str> {
    read_image(&proxy, &url).await
}

async fn read_image(proxy: &HostProxy, url: &str) -> Result<String, &'static str> {
    let route = match proxy.outlet().map_err(|_| BLOCKED)? {
        Some(outlet) => Route::Managed(outlet),
        None => match crate::subscription::system_http_proxy() {
            Some(address) => Route::System(reqwest::Proxy::all(address).map_err(|_| UNAVAILABLE)?),
            None => Route::Direct,
        },
    };
    let url = Url::parse(url).map_err(|_| UNAVAILABLE)?;
    // A record may contain many images. Bound simultaneous buffers and keep
    // queued requests on their original route, including the outlet generation.
    static SLOTS: tokio::sync::Semaphore = tokio::sync::Semaphore::const_new(6);
    tokio::time::timeout(Duration::from_secs(15), async {
        let _slot = SLOTS.acquire().await.ok()?;
        fetch(route, url).await
    }).await.map_err(|_| UNAVAILABLE)?.ok_or(UNAVAILABLE)
}

enum Route {
    Managed(HostOutlet),
    System(reqwest::Proxy),
    Direct,
}

impl Route {
    async fn client(&self, url: &Url) -> Option<Client> {
        let host = image_host(url)?;
        let builder = Client::builder()
            .no_proxy()
            .retry(reqwest::retry::never())
            .redirect(reqwest::redirect::Policy::none())
            .referer(false);
        // Proxy DNS belongs to the selected upstream. Never perform a local
        // lookup or switch transport if that upstream refuses a destination.
        match self {
            Self::Managed(outlet) => outlet.apply(builder).ok()?,
            Self::System(proxy) => builder.proxy(proxy.clone()),
            Self::Direct => {
                let addresses = tokio::net::lookup_host((host, url.port_or_known_default()?))
                    .await.ok()?.collect::<Vec<_>>();
                if addresses.is_empty() || !addresses.iter().all(|addr| public_address(addr.ip())) {
                    return None;
                }
                // Pin the entire checked answer for this hop to prevent a second lookup.
                builder.resolve_to_addrs(host, &addresses)
            }
        }.build().ok()
    }
}

fn public_address(addr: std::net::IpAddr) -> bool {
    match addr {
        std::net::IpAddr::V4(ip) => {
            !ip.is_private() && !ip.is_loopback() && !ip.is_link_local()
                && !ip.is_documentation() && !matches!(ip.octets(),
                    [0 | 224..=255, ..] | [100, 64..=127, ..] | [192, 0, 0, _]
                    | [192, 88, 99, _] | [198, 18..=19, ..])
        }
        // Global unicast only, excluding special-purpose, documentation
        // and transition ranges (including addresses wrapping IPv4).
        std::net::IpAddr::V6(ip) => {
            let [first, second, ..] = ip.segments();
            (0x2000..=0x3fff).contains(&first)
                && !matches!((first, second), (0x2001, 0..=0x1ff | 0xdb8) | (0x2002, _))
                && !(0x3fff == first && second <= 0xfff)
        }
    }
}

// Only a named public image on the scheme's default port is eligible. Parse
// and revalidate every Location, including scheme-relative URLs. Never pass
// an IP literal (including a normalized numeric alias) to a proxy.
fn image_host(url: &Url) -> Option<&str> {
    if url.as_str().len() > 8192 || !matches!(url.scheme(), "http" | "https")
        || !url.username().is_empty() || url.password().is_some() || url.port().is_some() {
        return None;
    }
    let host = url.domain()?;
    let (_, suffix) = host.rsplit_once('.')?;
    if !suffix.bytes().all(|c| c.is_ascii_alphabetic() || c == b'-')
        || matches!(suffix, "localhost" | "local" | "internal" | "lan" | "home" | "arpa" | "onion")
        || host.split('.').any(|part| part.is_empty() || part.len() > 63
            || part.starts_with('-') || part.ends_with('-')
            || !part.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')) {
        return None;
    }
    Some(host)
}

async fn fetch(route: Route, mut url: Url) -> Option<String> {
    for _ in 0..=4 {
        let client = route.client(&url).await?;
        let mut response = client.get(url.clone())
            .header(header::ACCEPT, "image/png,image/jpeg,image/gif,image/webp")
            .send().await.ok()?;
        if matches!(response.status().as_u16(), 301 | 302 | 303 | 307 | 308) {
            let next = url.join(response.headers().get(header::LOCATION)?.to_str().ok()?).ok()?;
            if url.scheme() == "https" && next.scheme() != "https" { return None; }
            url = next;
            continue;
        }
        if response.status() != 200 || response.content_length().is_some_and(|n| n > RECORD_IMAGE_MAX as u64) {
            return None;
        }
        let mime = response.headers().get(header::CONTENT_TYPE)?.to_str().ok()?
            .split(';').next()?.trim().to_ascii_lowercase();
        if !matches!(mime.as_str(), "image/png" | "image/jpeg" | "image/gif" | "image/webp") {
            return None;
        }
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await.ok()? {
            if bytes.len() + chunk.len() > RECORD_IMAGE_MAX { return None; }
            bytes.extend_from_slice(&chunk);
        }
        if let Route::Managed(outlet) = &route {
            outlet.check().ok()?;
        }
        let data = record_image_data_url(&bytes).ok()?;
        return data.starts_with(&format!("data:{mime};")).then_some(data);
    }
    None
}

#[cfg(test)]
mod tests {
    use crate::host_proxy::{HostProxy, HostProxyPhase};

    #[test]
    fn direct_image_resolution_rejects_special_and_embedded_addresses() {
        for ip in [
            "127.0.0.1", "10.0.0.1", "100.64.0.1", "169.254.169.254", "192.168.1.1",
            "198.18.0.1", "224.0.0.1", "::1", "::ffff:127.0.0.1", "fc00::1", "fe80::1",
            "64:ff9b::7f00:1", "2002:7f00:1::", "2001:db8::1",
        ] {
            assert!(!super::public_address(ip.parse().unwrap()), "{ip}");
        }
        for ip in ["1.1.1.1", "2606:4700:4700::1111"] {
            assert!(super::public_address(ip.parse().unwrap()));
        }
    }

    #[tokio::test]
    async fn original_proxy_receives_only_external_images_and_no_private_redirect() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        use tokio::net::TcpListener;
        use tokio::time::{timeout, Duration};
        let receiver = TcpListener::bind(("127.0.0.1", 0)).await.unwrap();
        let address = format!("http://{}", receiver.local_addr().unwrap());
        let read = |url: &'static str| super::fetch(
            super::Route::System(reqwest::Proxy::all(&address).unwrap()),
            reqwest::Url::parse(url).unwrap(),
        );
        let accept = async {
            let (mut socket, _) = receiver.accept().await.unwrap();
            let mut bytes = Vec::new();
            while !bytes.ends_with(b"\r\n\r\n") {
                bytes.push(socket.read_u8().await.unwrap());
                assert!(bytes.len() < 8192);
            }
            assert!(bytes.starts_with(b"GET http://images.example/start.png "));
            socket.write_all(b"HTTP/1.1 302 Found\r\nLocation: http://[::1]/unsafe.png\r\nContent-Length: 0\r\n\r\n").await.unwrap();
        };
        let request = async {
            for url in [
                "file:///pic.png", "http://2130706433/pic.png", "http://localhost/pic.png",
                "http://test.localhost/pic.png", "http://test.local/pic.png",
                "http://metadata.google.internal/pic.png", "http://169.254.169.254/pic.png",
                "https://user:password@images.example/pic.png", "https://images.example:8181/pic.png",
                "http://images.example/start.png",
            ] {
                assert!(read(url).await.is_none());
            }
        };
        timeout(Duration::from_secs(3), async { tokio::join!(accept, request) }).await.unwrap();
        assert!(timeout(Duration::from_millis(100), receiver.accept()).await.is_err());
    }

    #[tokio::test]
    async fn blocked_images_never_fall_back_or_echo_the_url() {
        let proxy = HostProxy::default();
        assert_eq!(proxy.enable().phase, HostProxyPhase::Blocked);
        let message = super::read_image(&proxy, "https://images.example.org/private-marker.png")
            .await
            .unwrap_err();
        assert!(message.contains("代理"));
        assert!(!message.contains("private-marker"));
    }
}

#[cfg(all(windows, test))]
mod managed;

#[cfg(all(windows, test))]
pub(crate) async fn observe_scope_image(proxy: &HostProxy, blocked: bool) {
    let image = read_image(proxy, "http://images.example/image.gif").await;
    if blocked {
        assert_eq!(image.unwrap_err(), BLOCKED);
    } else {
        assert_eq!(image.unwrap(), "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==");
    }
}
