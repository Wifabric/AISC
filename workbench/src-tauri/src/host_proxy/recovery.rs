//! Lifecycle-serialized supervisor. Retries own only startup and private
//! workspace authorization. No business request or terminal is retained.
use super::{HostProxy, HostProxyPhase, HostOutlet, BLOCKED, workspace::{WorkspaceChannel, WorkspaceIdentity}};
use std::sync::Arc;
use std::time::{Duration, Instant};

const DELAYS: [u64; 5] = [1, 2, 4, 8, 15];

#[derive(Clone, Debug, serde::Serialize)]
pub struct Progress {
    pub scope: String,
    pub cause: &'static str,
    pub attempt: usize,
    pub exhausted: bool,
}

struct Retry {
    cause: &'static str,
    attempt: usize,
    due: Option<Instant>,
}

impl Retry {
    fn new(cause: &'static str, now: Instant) -> Self {
        Self { cause, attempt: 0, due: Some(now + Duration::from_secs(DELAYS[0])) }
    }

    fn progress(&self, scope: String) -> Progress {
        Progress { scope, cause: self.cause, attempt: self.attempt, exhausted: self.due.is_none() }
    }

    fn failed(&mut self, now: Instant) {
        self.due = DELAYS.get(self.attempt).map(|s| now + Duration::from_secs(*s));
    }
}

/// T11's trusted private owner. Recheck the exact running container before
/// opening and delivering a new grant and again before returning it.
pub(crate) trait RuntimeOwner: Send + Sync {
    fn renew(&self, id: &WorkspaceIdentity, outlet: &HostOutlet) -> Result<WorkspaceChannel, String>;
}

struct Association {
    id: WorkspaceIdentity,
    channel: Option<WorkspaceChannel>,
    owner: Arc<dyn RuntimeOwner>,
    retry: Option<Retry>,
}

impl HostProxy {
    pub(crate) fn track_workspace(&self, id: WorkspaceIdentity, channel: WorkspaceChannel,
                                 owner: Arc<dyn RuntimeOwner>) -> Result<(), String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        let recovery = &mut lifecycle.recovery;
        let outlet = self.outlet()?.ok_or(BLOCKED)?;
        if !channel.matches(&id, &outlet) || recovery.workspaces.iter().any(|entry|
            entry.id.runtime_id == id.runtime_id || entry.id.container_id == id.container_id) {
            return Err(BLOCKED.into());
        }
        recovery.workspaces.push(Association { id, channel: Some(channel), owner, retry: None });
        recovery.watch(self);
        Ok(())
    }

    pub(crate) fn detach_workspace(&self, id: &WorkspaceIdentity) -> Result<(), String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        let recovery = &mut lifecycle.recovery;
        let index = recovery.workspaces.iter().position(|e| &e.id == id).ok_or(BLOCKED)?;
        let entry = recovery.workspaces.remove(index);
        recovery.publish(self);
        if let Some(channel) = entry.channel { channel.revoke(id)?; }
        Ok(())
    }
}

#[derive(Default)]
pub(super) struct Recovery {
    workspaces: Vec<Association>,
    core: Option<Retry>,
    watching: bool,
}

impl Recovery {
    pub(super) fn watch(&mut self, proxy: &HostProxy) {
        if self.watching { return; }
        self.watching = true;
        let weak = std::sync::Arc::downgrade(&proxy.0);
        std::thread::spawn(move || loop {
            std::thread::sleep(Duration::from_millis(500));
            let Some(manager) = weak.upgrade() else { break };
            let mut lifecycle = manager.lifecycle.lock().unwrap();
            if lifecycle.exiting || manager.state.lock().unwrap().status.phase == HostProxyPhase::Disabled {
                lifecycle.recovery.watching = false;
                break;
            }
            lifecycle.recovery.poll(&HostProxy(manager.clone()), Instant::now());
        });
    }

    fn publish(&self, proxy: &HostProxy) {
        let mut state = proxy.0.state.lock().unwrap();
        let progress = self.core.iter().map(|r| r.progress("Workbench".into()));
        state.status.recovery = progress.chain(self.workspaces.iter().filter_map(|entry| {
            let retry = entry.retry.as_ref().or(self.core.as_ref())?;
            Some(retry.progress(format!("{} / {}", &entry.id.workspace_key[..8], &entry.id.runtime_id[..8])))
        })).collect();
    }

    fn interrupt_core(&mut self, proxy: &HostProxy, now: Instant) {
        let mut state = proxy.0.state.lock().unwrap();
        state.status.phase = HostProxyPhase::Blocked;
        state.status.reason = Some("宿主代理核心或控制接口不可用，受管请求已阻止。".into());
        let core = state.core.clone();
        drop(state);
        if let Some(core) = core { core.stop(); }
        for entry in &mut self.workspaces { entry.channel = None; }
        self.core = Some(Retry::new("core", now));
        self.publish(proxy);
    }

    fn poll(&mut self, proxy: &HostProxy, now: Instant) {
        let status = proxy.status();
        if self.core.is_none() && status.phase == HostProxyPhase::Blocked && status.version.is_some() {
            self.interrupt_core(proxy, now);
        }
        if self.core.as_ref().and_then(|r| r.due).is_some_and(|deadline| now >= deadline) {
            self.core.as_mut().unwrap().attempt += 1;
            self.publish(proxy);
            if proxy.start_locked(None).phase == HostProxyPhase::Ready {
                let retry = self.core.take().unwrap();
                self.restore_workspaces(proxy, retry.attempt);
            } else {
                self.core.as_mut().unwrap().failed(now.max(Instant::now()));
            }
            self.publish(proxy);
        }
        if self.core.is_some() || status.phase != HostProxyPhase::Ready { return; }
        let core = proxy.0.state.lock().unwrap().core.clone();
        if let Some(core) = core {
            if let Ok(mut channels) = core.channels.lock() { channels.heartbeats(&core); }
        }
        for index in 0..self.workspaces.len() {
            let entry = &mut self.workspaces[index];
            if let Some(cause) = entry.channel.as_ref().and_then(|channel| channel.interruption(now)) {
                entry.channel = None; // revoke the old grant before scheduling repair
                entry.retry = Some(Retry::new(cause, Instant::now()));
                self.publish(proxy);
            } else if entry.retry.as_ref().and_then(|r| r.due).is_some_and(|due| now >= due) {
                entry.retry.as_mut().unwrap().attempt += 1;
                self.renew(proxy, index);
            }
        }
    }

    fn renew(&mut self, proxy: &HostProxy, index: usize) {
        self.publish(proxy);
        let entry = &mut self.workspaces[index];
        let channel = proxy.outlet().ok().flatten().and_then(|outlet| {
            entry.owner.renew(&entry.id, &outlet).ok().filter(|c| c.matches(&entry.id, &outlet))
        });
        if let Some(channel) = channel {
            entry.channel = Some(channel);
            entry.retry = None;
        } else {
            let retry = entry.retry.as_mut().unwrap();
            retry.cause = "identity";
            retry.failed(Instant::now());
        }
        self.publish(proxy);
    }

    fn restore_workspaces(&mut self, proxy: &HostProxy, attempt: usize) {
        for index in 0..self.workspaces.len() {
            let entry = &mut self.workspaces[index];
            if entry.retry.is_none() && entry.channel.is_none() {
                let mut retry = Retry::new("core", Instant::now());
                retry.attempt = attempt;
                entry.retry = Some(retry);
                self.renew(proxy, index);
            }
        }
    }

    pub(super) fn allow_enable(&mut self) -> bool {
        if self.core.as_ref().is_some_and(|retry| retry.due.is_some()) { return false; }
        self.core = None;
        true
    }

    pub(super) fn manual(&mut self, proxy: &HostProxy) {
        if self.core.is_some() { return; }
        for entry in &mut self.workspaces {
            if entry.retry.as_ref().is_some_and(|r| r.due.is_none()) { entry.retry = None; }
        }
        self.restore_workspaces(proxy, 1);
        self.publish(proxy);
    }

    pub(super) fn cancel(&mut self) {
        self.core = None;
        self.workspaces.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::host_proxy::{HostProxy, HostProxyPhase};

    #[test]
    fn interrupted_host_blocks_and_exhausts_once_until_manual_retry() {
        // Synthetic transport with no selected upstream. A recovery start
        // deterministically fails without creating a process or a socket.
        let proxy = HostProxy::default();
        let now = Instant::now();
        let mut supervisor = Recovery::default();
        supervisor.interrupt_core(&proxy, now);
        for (attempt, seconds) in [1, 3, 7, 15, 30].into_iter().enumerate() {
            let deadline = now + Duration::from_secs(seconds);
            supervisor.poll(&proxy, deadline - Duration::from_millis(1));
            assert_eq!(proxy.status().generation, attempt as u64);
            assert!(proxy.outlet().is_err());
            supervisor.poll(&proxy, deadline);
            assert_eq!(proxy.status().generation, attempt as u64 + 1);
        }
        supervisor.poll(&proxy, now + Duration::from_secs(3600));
        let status = proxy.status();
        assert_eq!(status.phase, HostProxyPhase::Blocked);
        assert_eq!(status.generation, 5);
        assert!(status.recovery[0].exhausted);
        assert_eq!(status.recovery[0].attempt, 5);
        assert_eq!(proxy.enable().generation, 6);
    }
}

#[cfg(test)]
mod guest;
