//! Application-scoped supervisor. Only explicit disable or exit restores the original transport.
mod core;
#[cfg(windows)]
mod windows;

use core::Core;
use serde::Serialize;
use std::net::SocketAddrV4;
use std::sync::{Arc, Mutex, Weak};

const BLOCKED: &str = "宿主代理未就绪，受管请求已阻止。";

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum HostProxyPhase {
    #[default]
    Disabled,
    Starting,
    Ready,
    Blocked,
    Stopping,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct HostProxyStatus {
    pub phase: HostProxyPhase,
    pub generation: u64,
    pub version: Option<String>,
    pub reason: Option<String>,
    #[cfg(windows)]
    pub recovery: Vec<recovery::Progress>,
    #[cfg(windows)]
    pub impact: Option<recovery::Impact>,
}

#[derive(Default)]
struct State {
    status: HostProxyStatus,
    core: Option<Arc<Core>>,
}

struct Outbound {
    server: SocketAddrV4,
    transport: Transport,
    #[cfg(test)]
    direct_target: Option<SocketAddrV4>,
}

enum Transport {
    Http,
    Socks5 { resolver: std::net::Ipv4Addr },
}

#[derive(Default)]
struct Lifecycle {
    config: Option<std::path::PathBuf>,
    exiting: bool,
    #[cfg(windows)]
    recovery: recovery::Recovery,
}

#[derive(Default)]
struct Manager {
    // Lifecycle operations run on blocking workers. Readers never wait for startup.
    lifecycle: Mutex<Lifecycle>,
    state: Mutex<State>,
    outbound: Option<Outbound>,
    host_tools: Arc<crate::host_mcp::HostMcpState>,
    #[cfg(test)]
    bundle: Option<std::path::PathBuf>,
}

#[derive(Clone)]
pub struct HostProxy(Arc<Manager>);

impl Default for HostProxy {
    fn default() -> Self {
        Self::new(None)
    }
}

impl HostProxy {
    pub(crate) fn host_tools(&self) -> Arc<crate::host_mcp::HostMcpState> {
        self.0.host_tools.clone()
    }

    /// Trusted application assembly only. The UI never supplies a server,
    /// control address, executable or raw core configuration.
    pub(crate) fn new(selected_http: Option<SocketAddrV4>) -> Self {
        Self(Arc::new(Manager {
            outbound: selected_http.map(|server| Outbound {
                server,
                transport: Transport::Http,
                #[cfg(test)]
                direct_target: None,
            }),
            ..Default::default()
        }))
    }

    #[cfg(test)]
    pub(crate) fn controlled(bundle: std::path::PathBuf, upstream: SocketAddrV4) -> Self {
        assert!(upstream.ip().is_loopback() && upstream.port() != 0);
        let mut proxy = Self::new(Some(upstream));
        Arc::get_mut(&mut proxy.0).unwrap().bundle = Some(bundle);
        proxy
    }

    #[cfg(all(windows, test))]
    fn controlled_socks(bundle: std::path::PathBuf, upstream: SocketAddrV4, resolver: std::net::Ipv4Addr) -> Self {
        let mut proxy = Self::controlled(bundle, upstream);
        let outbound = Arc::get_mut(&mut proxy.0).unwrap().outbound.as_mut().unwrap();
        outbound.transport = Transport::Socks5 { resolver };
        proxy
    }

    #[cfg(all(windows, test))]
    pub(crate) fn with_direct_target(mut self, target: SocketAddrV4) -> Self {
        assert!(target.ip().is_loopback() && target.port() != 0);
        let outbound = Arc::get_mut(&mut self.0).unwrap().outbound.as_mut().unwrap();
        outbound.direct_target = Some(target);
        self
    }

    fn launch(&self) -> Result<Core, String> {
        // A reviewed selection comes from B4. Never synthesize a fallback.
        let outbound = self.0.outbound.as_ref().ok_or("宿主代理缺少已确认的出站配置，受管请求已阻止。")?;
        #[cfg(test)]
        if let Some(bundle) = &self.0.bundle {
            return Core::launch(crate::host_proxy_resources::verify_bundle(bundle)?, outbound);
        }
        Core::launch(crate::host_proxy_resources::installed()?, outbound)
    }

    /// Run before the first window can issue requests. A restored preference
    /// attempts startup once, without rewriting the recovered document.
    #[cfg(windows)]
    pub(crate) fn startup(self, config: std::path::PathBuf, enabled: bool) -> Self {
        {
            let mut lifecycle = self.0.lifecycle.lock().unwrap();
            lifecycle.config = Some(config);
            if enabled && self.start_locked(None).phase == HostProxyPhase::Ready {
                lifecycle.recovery.watch(&self);
            }
        }
        self
    }

    pub fn enable(&self) -> HostProxyStatus {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        if lifecycle.exiting {
            return self.status();
        }
        #[cfg(windows)]
        if !lifecycle.recovery.allow_enable() { return self.status(); }
        let status = self.start_locked(lifecycle.config.as_deref());
        #[cfg(windows)]
        if status.phase == HostProxyPhase::Ready {
            lifecycle.recovery.manual(self);
            lifecycle.recovery.watch(self);
            return self.status();
        }
        status
    }

    fn start_locked(&self, save_to: Option<&std::path::Path>) -> HostProxyStatus {
        let status = self.status();
        if status.phase == HostProxyPhase::Ready { return status; }
        let old = {
            let mut state = self.0.state.lock().unwrap();
            state.status = HostProxyStatus { phase: HostProxyPhase::Starting, generation: status.generation + 1,
                #[cfg(windows)] recovery: status.recovery,
                #[cfg(windows)] impact: status.impact, ..Default::default() };
            state.core.take()
        };
        if let Some(old) = old {
            if !old.stop() { return self.cleanup_failed(old); }
        }
        let result = if save_to.is_some_and(|dir| crate::settings::save_host_proxy_enabled(dir, true).is_err()) {
            Err("宿主代理启用偏好保存失败，请检查设置文件并重试。".to_string())
        } else {
            self.launch()
        };
        let mut state = self.0.state.lock().unwrap();
        match result {
            Ok(core) => {
                state.status.version = Some(core.version.clone());
                state.core = Some(Arc::new(core));
                state.status.phase = HostProxyPhase::Ready;
            }
            Err(reason) => {
                state.status.phase = HostProxyPhase::Blocked;
                state.status.reason = Some(reason);
            }
        }
        state.status.clone()
    }

    fn cleanup_failed(&self, core: Arc<Core>) -> HostProxyStatus {
        let mut state = self.0.state.lock().unwrap();
        state.core = Some(core);
        state.status.phase = HostProxyPhase::Blocked;
        state.status.reason = Some("宿主代理进程清理未完成，请重试关闭。".into());
        state.status.clone()
    }

    pub fn disable(&self) -> HostProxyStatus {
        self.disable_confirmed(None)
    }

    fn disable_confirmed(&self, _revision: Option<&str>) -> HostProxyStatus {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        if lifecycle.exiting {
            return self.status();
        }
        // Compare under the same lock as track, detach, renewal and stop.
        #[cfg(windows)]
        if lifecycle.recovery.revision() != _revision {
            return self.status();
        }
        if lifecycle.config.as_deref().is_some_and(|dir| crate::settings::save_host_proxy_enabled(dir, false).is_err()) {
            let mut state = self.0.state.lock().unwrap();
            state.status.reason = Some("宿主代理关闭偏好保存失败，状态未变，请检查设置文件并重试。".into());
            return state.status.clone();
        }
        #[cfg(windows)]
        lifecycle.recovery.pause();
        self.stop_locked();
        #[cfg(windows)]
        lifecycle.recovery.publish(self);
        self.status()
    }

    /// Confirmed process exit is terminal and never changes the restart choice.
    pub(crate) fn shutdown(&self) -> Result<(), String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        lifecycle.exiting = true;
        #[cfg(windows)]
        lifecycle.recovery.cancel();
        let status = self.stop_locked();
        if status.phase == HostProxyPhase::Disabled {
            Ok(())
        } else {
            lifecycle.exiting = false;
            Err(status.reason.unwrap_or_else(|| BLOCKED.into()))
        }
    }

    fn stop_locked(&self) -> HostProxyStatus {
        let old = {
            let mut state = self.0.state.lock().unwrap();
            // Exit after a manual stop must clear the paused impact list too.
            state.status.phase = HostProxyPhase::Stopping;
            state.core.take()
        };
        if let Some(old) = old {
            if !old.stop() { return self.cleanup_failed(old); }
        }
        let mut state = self.0.state.lock().unwrap();
        state.status = HostProxyStatus { generation: state.status.generation, ..Default::default() };
        state.status.clone()
    }

    pub fn status(&self) -> HostProxyStatus {
        let (generation, core) = {
            let state = self.0.state.lock().unwrap();
            if state.status.phase != HostProxyPhase::Ready { return state.status.clone(); }
            (state.status.generation, state.core.clone())
        };
        let healthy = core.is_some_and(|c| c.running() && c.verified_control());
        let mut state = self.0.state.lock().unwrap();
        if !healthy && state.status.generation == generation && state.status.phase == HostProxyPhase::Ready {
            state.status.phase = HostProxyPhase::Blocked;
            state.status.reason = Some("宿主代理核心或控制接口不可用，受管请求已阻止。".into());
        }
        state.status.clone()
    }

    pub fn outlet(&self) -> Result<Option<HostOutlet>, String> {
        let state = self.0.state.lock().unwrap();
        match state.status.phase {
            // The only application-level change is this binding. Detaching it
            // also invalidates prior outlets before we wait for the owned child.
            HostProxyPhase::Disabled | HostProxyPhase::Stopping => Ok(None),
            HostProxyPhase::Ready if state.core.as_ref().is_some_and(|c| c.running()) =>
                Ok(Some(HostOutlet { owner: Arc::downgrade(&self.0), generation: state.status.generation })),
            _ => Err(state.status.reason.clone().unwrap_or_else(|| BLOCKED.into())),
        }
    }
}

#[derive(Clone)]
pub struct HostOutlet {
    owner: Weak<Manager>,
    generation: u64,
}

impl HostOutlet {
    pub fn generation(&self) -> u64 { self.generation }

    fn core(&self) -> Result<Arc<Core>, String> {
        let owner = self.owner.upgrade().ok_or(BLOCKED)?;
        let state = owner.state.lock().unwrap();
        if state.status.generation != self.generation || state.status.phase != HostProxyPhase::Ready {
            return Err(BLOCKED.into());
        }
        state.core.clone().filter(|c| c.running()).ok_or_else(||BLOCKED.into())
    }

    pub fn check(&self) -> Result<(), String> { self.core().map(drop) }

    pub fn apply(&self, builder: reqwest::ClientBuilder) -> Result<reqwest::ClientBuilder, String> {
        Ok(builder.no_proxy().proxy(self.core()?.proxy()?).retry(reqwest::retry::never()))
    }

    /// Keep each hop on this generation. Subscription URLs and signed
    /// download links must not be sent to a redirect target as a Referer.
    pub(crate) fn apply_with_redirects(
        &self,
        builder: reqwest::ClientBuilder,
        limit: usize,
    ) -> Result<reqwest::ClientBuilder, String> {
        let outlet = self.clone();
        let policy = reqwest::redirect::Policy::custom(move |attempt| {
            if outlet.check().is_err() {
                attempt.error(BLOCKED)
            } else {
                reqwest::redirect::Policy::limited(limit).redirect(attempt)
            }
        });
        Ok(self.apply(builder)?.referer(false).redirect(policy))
    }
}

enum Action {
    Enable,
    Disable(Option<String>),
    Status,
}

impl HostProxy {
    async fn perform(&self, action: Action) -> Result<HostProxyStatus, String> {
        let manager = self.clone();
        tauri::async_runtime::spawn_blocking(move || {
            let status = match action {
                Action::Enable => manager.enable(),
                Action::Disable(revision) => manager.disable_confirmed(revision.as_deref()),
                Action::Status => return manager.status(),
            };
            #[cfg(not(test))]
            crate::logging::append_event(
                if status.phase == HostProxyPhase::Blocked { "warn" } else { "info" },
                "app", "host_proxy_lifecycle", None,
                serde_json::json!({"phase": status.phase, "generation": status.generation, "reason": status.reason}),
            );
            status
        }).await.map_err(|_| BLOCKED.to_string())
    }
}

#[tauri::command]
pub async fn host_proxy_status(proxy: tauri::State<'_, HostProxy>) -> Result<HostProxyStatus, String> {
    proxy.perform(Action::Status).await
}

#[tauri::command]
pub async fn enable_host_proxy(proxy: tauri::State<'_, HostProxy>) -> Result<HostProxyStatus, String> {
    proxy.perform(Action::Enable).await
}

#[tauri::command]
pub async fn disable_host_proxy(proxy: tauri::State<'_, HostProxy>, revision: Option<String>) -> Result<HostProxyStatus, String> {
    proxy.perform(Action::Disable(revision)).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_explicit_disable_restores_unmanaged_transport() {
        let proxy = HostProxy::default();
        let second_window = proxy.clone();
        assert!(proxy.outlet().unwrap().is_none());
        let status = proxy.enable();
        assert_eq!(status.phase, HostProxyPhase::Blocked);
        assert!(status.reason.unwrap().contains("出站"));
        assert!(second_window.outlet().is_err());
        assert_eq!(second_window.disable().phase, HostProxyPhase::Disabled);
        assert!(proxy.outlet().unwrap().is_none());
    }

    #[test]
    fn missing_offline_resources_block_a_configured_instance_without_exposing_paths() {
        let temp = tempfile::tempdir().unwrap();
        let proxy = HostProxy::controlled(
            temp.path().join("private-marker"),
            SocketAddrV4::new(std::net::Ipv4Addr::LOCALHOST, 12345),
        );
        let status = proxy.enable();
        assert_eq!(status.phase, HostProxyPhase::Blocked);
        assert!(status.reason.as_ref().unwrap().contains("修复"));
        assert!(!serde_json::to_string(&status).unwrap().contains("private-marker"));
        assert!(proxy.outlet().is_err());
    }
}

#[cfg(all(windows, test))]
mod windows_tests {
    use super::*;
    use std::net::{TcpListener, Ipv4Addr, SocketAddrV4};
    use std::thread;

    #[test]
    #[ignore = "requires an approved offline AISC_TEST_HOST_BUNDLE"]
    fn two_windows_share_one_verified_core_and_revoke_the_outlet_on_stop() {
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let upstream = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, upstream.local_addr().unwrap().port());
        // Separate application owner with the same executable. Neither owner
        // may attach to or terminate the other's process.
        let independent = HostProxy::controlled(bundle, addr);
        assert_eq!(independent.enable().phase, HostProxyPhase::Ready);
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let proxy = HostProxy::controlled(bundle, addr);
        let window = proxy.clone();
        let other = thread::spawn(move || window.enable());
        let first = proxy.enable();
        let second = other.join().unwrap();
        assert_eq!(first.phase, HostProxyPhase::Ready, "{first:?}");
        assert_eq!(first.version.as_deref(), Some("v1.19.36"));
        assert_eq!(second.phase, HostProxyPhase::Ready, "{second:?}");
        assert_eq!(second.generation, first.generation);
        assert_eq!(proxy.status().phase, HostProxyPhase::Ready);
        let outlet = proxy.outlet().unwrap().unwrap();
        outlet.check().unwrap();
        assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
        assert!(outlet.check().is_err());
        assert!(proxy.outlet().unwrap().is_none());
        assert_eq!(independent.status().phase, HostProxyPhase::Ready);
        assert_eq!(independent.disable().phase, HostProxyPhase::Disabled);
    }

    #[tokio::test]
    #[ignore = "requires an approved offline AISC_TEST_HOST_BUNDLE"]
    async fn managed_request_reaches_only_the_selected_local_upstream() {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        use tokio::time::{timeout, Duration};
        let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
        let bind = (Ipv4Addr::LOCALHOST, 0);
        let origin = TcpListener::bind(bind).unwrap();
        origin.set_nonblocking(true).unwrap();
        let upstream = tokio::net::TcpListener::bind(bind).await.unwrap();
        let addr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, upstream.local_addr().unwrap().port());
        let proxy = HostProxy::controlled(bundle, addr);
        let status = proxy.perform(Action::Enable).await.unwrap();
        assert_eq!(status.phase, HostProxyPhase::Ready, "{status:?}");
        let transport = proxy.outlet().unwrap().unwrap();
        let client = transport.apply(reqwest::Client::builder()).unwrap().build().unwrap();
        let target = origin.local_addr().unwrap();
        let receiver = async {
            let (mut socket, _) = upstream.accept().await.unwrap();
            let mut head = Vec::new();
            for step in 0..2 {
                while !head.ends_with(b"\r\n\r\n") {
                    head.push(socket.read_u8().await.unwrap());
                    assert!(head.len() < 8192);
                }
                let request = String::from_utf8(head).unwrap();
                assert!(!request.to_ascii_lowercase().contains("proxy-authorization"));
                if step == 0 {
                    assert!(request.starts_with(&format!("CONNECT {target} ")));
                    socket.write_all(b"HTTP/1.1 200 Connection Established\r\n\r\n").await.unwrap();
                } else {
                    assert!(request.starts_with("GET /check HTTP/1."));
                    socket.write_all(b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n").await.unwrap();
                }
                head = Vec::new();
            }
        };
        let send = async {
            let response = client.get(format!("http://{target}/check")).send().await.unwrap();
            assert_eq!(response.status(), 204);
        };
        timeout(Duration::from_secs(5), async { tokio::join!(receiver, send) }).await.unwrap();
        assert_eq!(origin.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
        assert_eq!(proxy.perform(Action::Disable(None)).await.unwrap().phase, HostProxyPhase::Disabled);
        assert!(transport.apply(reqwest::Client::builder()).is_err());
    }
}

#[cfg(windows)]
pub(crate) mod workspace;
#[cfg(all(windows, test))]
mod matrix;
#[cfg(all(windows, test))]
mod dual_stack;
#[cfg(windows)]
pub(crate) mod recovery;

#[cfg(windows)]
pub(crate) mod private;

#[cfg(all(windows, test))]
mod scope;
