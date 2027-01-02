//! Lifecycle-serialized supervisor. Retries own only startup and private
//! workspace authorization. No business request or terminal is retained.
use super::{HostProxy, HostProxyPhase, HostOutlet, BLOCKED, workspace::{WorkspaceChannel, WorkspaceIdentity}};
use std::sync::Arc;
use std::time::{Duration, Instant};

const DELAYS: [u64; 5] = [1, 2, 4, 8, 15];

#[derive(Clone, Debug, serde::Serialize)]
pub struct Impact {
    pub revision: String,
    pub workspaces: Vec<String>,
}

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
    fn workspace_name(&self, _id: &WorkspaceIdentity) -> Option<String> { None }
    fn control(&self) -> Option<&super::private::ControlSlot> { None }
}

struct Association {
    id: WorkspaceIdentity,
    scope: String,
    channel: Option<WorkspaceChannel>,
    owner: Arc<dyn RuntimeOwner>,
    retry: Option<Retry>,
    reopening: Option<uuid::Uuid>,
}

/// Only the proxy channel is replaced on a verified running-container reuse.
/// Do not retain the owner across I/O: a concurrent stop must revoke control
/// immediately, and a late result must never recreate a detached association.
pub(super) struct Reopen<'a> {
    proxy: &'a HostProxy,
    reservation: uuid::Uuid,
    pub(super) token: Option<String>,
    pub(super) cause: &'static str,
}

impl Reopen<'_> {
    pub(super) fn commit(self, channel: WorkspaceChannel, control: super::private::ControlUpdate,
                         cancelled: impl FnOnce() -> bool) -> Result<(), String> {
        let mut lifecycle = self.proxy.0.lifecycle.lock().unwrap();
        let recovery = &mut lifecycle.recovery;
        let entry = recovery.workspaces.iter_mut()
            .find(|entry| entry.reopening == Some(self.reservation)).ok_or(BLOCKED)?;
        let outlet = self.proxy.outlet()?.ok_or(BLOCKED)?;
        if !channel.matches(&entry.id, &outlet) || channel.interruption(Instant::now()).is_some()
            || cancelled() { return Err(BLOCKED.into()); }
        entry.owner.control().ok_or(BLOCKED)?.commit(&entry.id, control).map_err(|_| BLOCKED)?;
        entry.channel = Some(channel);
        entry.retry = None;
        entry.reopening = None;
        recovery.publish(self.proxy);
        Ok(())
    }
}

impl Drop for Reopen<'_> {
    fn drop(&mut self) {
        let mut lifecycle = self.proxy.0.lifecycle.lock().unwrap();
        let recovery = &mut lifecycle.recovery;
        if let Some(entry) = recovery.workspaces.iter_mut()
            .find(|entry| entry.reopening == Some(self.reservation)) {
            entry.reopening = None;
            entry.retry = Some(Retry::new(self.cause, Instant::now()));
            recovery.publish(self.proxy);
        }
    }
}

impl HostProxy {
    pub(super) fn begin_reopen(&self, id: &WorkspaceIdentity) -> Result<Option<Reopen<'_>>, String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        if lifecycle.exiting || matches!(self.0.state.lock().unwrap().status.phase,
            HostProxyPhase::Disabled | HostProxyPhase::Stopping) { return Err(BLOCKED.into()); }
        let recovery = &mut lifecycle.recovery;
        let Some(entry) = recovery.workspaces.iter_mut().find(|entry|
            entry.id.runtime_id == id.runtime_id || entry.id.container_id == id.container_id
        ) else { return Ok(None) };
        if &entry.id != id || entry.reopening.is_some() { return Err(BLOCKED.into()); }
        let token = entry.owner.control().ok_or(BLOCKED)?.token().map_err(|_| BLOCKED)?;
        if let Some(channel) = entry.channel.take() {
            if let Err(error) = channel.revoke(id) {
                entry.retry = Some(Retry::new("authentication", Instant::now()));
                recovery.publish(self);
                return Err(error);
            }
        }
        let reservation = uuid::Uuid::new_v4();
        entry.reopening = Some(reservation);
        entry.retry = None;
        recovery.publish(self);
        Ok(Some(Reopen { proxy: self, reservation, token, cause: "authentication" }))
    }

    pub(crate) fn track_workspace(&self, id: WorkspaceIdentity, channel: WorkspaceChannel,
                                 owner: Arc<dyn RuntimeOwner>) -> Result<(), String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        let recovery = &mut lifecycle.recovery;
        let outlet = self.outlet()?.ok_or(BLOCKED)?;
        if !channel.matches(&id, &outlet) {
            return Err(BLOCKED.into());
        }
        recovery.associate(id, Some(channel), owner)?;
        recovery.publish(self);
        recovery.watch(self);
        Ok(())
    }

    /// Called by the private local owner after registry and Docker discovery.
    /// A disabled preference keeps the association without requesting a grant.
    pub(crate) fn resume_workspace(&self, id: WorkspaceIdentity, owner: Arc<dyn RuntimeOwner>) -> Result<(), String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        if lifecycle.exiting { return Err(BLOCKED.into()); }
        let recovery = &mut lifecycle.recovery;
        recovery.associate(id, None, owner)?;
        recovery.publish(self);
        if self.status().phase == HostProxyPhase::Ready {
            recovery.restore_workspaces(self, 0);
            recovery.watch(self);
        }
        Ok(())
    }

    #[cfg(test)]
    pub(super) fn control_token(&self, runtime: &str) -> Option<String> {
        let lifecycle = self.0.lifecycle.lock().unwrap();
        let entry = lifecycle.recovery.workspaces.iter().find(|entry| entry.id.runtime_id == runtime)?;
        entry.owner.control()?.token().unwrap()
    }

    pub(crate) fn workspace_port(&self, runtime: &str, container: &str) -> Option<u16> {
        let lifecycle = self.0.lifecycle.lock().ok()?;
        let entry = lifecycle.recovery.workspaces.iter().find(|entry|
            entry.id.runtime_id == runtime && entry.id.container_id == container)?;
        let channel = entry.channel.as_ref()?;
        let outlet = self.outlet().ok()??;
        (channel.matches(&entry.id, &outlet) && channel.interruption(Instant::now()).is_none())
            .then(|| channel.port())
    }

    pub(crate) fn retire_workspace(&self, id: &WorkspaceIdentity) -> Result<(), String> {
        self.detach(id, true)
    }

    pub(crate) fn detach_workspace(&self, id: &WorkspaceIdentity) -> Result<(), String> {
        self.detach(id, false)
    }

    fn detach(&self, id: &WorkspaceIdentity, absent_ok: bool) -> Result<(), String> {
        let mut lifecycle = self.0.lifecycle.lock().unwrap();
        let recovery = &mut lifecycle.recovery;
        if absent_ok && !recovery.workspaces.iter().any(|e|
            e.id.runtime_id == id.runtime_id || e.id.container_id == id.container_id) {
            // A previous stop or a complete exit has already retired this grant.
            return Ok(());
        }
        let index = recovery.workspaces.iter().position(|e| &e.id == id).ok_or(BLOCKED)?;
        let entry = recovery.workspaces.remove(index);
        recovery.refresh_revision();
        recovery.publish(self);
        if let Some(channel) = entry.channel { channel.revoke(id)?; }
        Ok(())
    }
}

#[derive(Default)]
pub(super) struct Recovery {
    workspaces: Vec<Association>,
    revision: Option<String>,
    core: Option<Retry>,
    watching: bool,
}

impl Recovery {
    pub(super) fn revision(&self) -> Option<&str> { self.revision.as_deref() }

    fn refresh_revision(&mut self) {
        self.revision = (!self.workspaces.is_empty()).then(|| uuid::Uuid::new_v4().to_string());
    }

    fn associate(&mut self, id: WorkspaceIdentity, channel: Option<WorkspaceChannel>,
                 owner: Arc<dyn RuntimeOwner>) -> Result<(), String> {
        if !id.valid() || self.workspaces.iter().any(|entry|
            entry.id.runtime_id == id.runtime_id || entry.id.container_id == id.container_id) {
            return Err(BLOCKED.into());
        }
        let short = format!("{} / {}", &id.workspace_key[..8], &id.runtime_id[..8]);
        let scope = match owner.workspace_name(&id) {
            Some(name) => format!("{name} · {short}"),
            None => short,
        };
        self.workspaces.push(Association { id, scope, channel, owner, retry: None, reopening: None });
        self.refresh_revision();
        Ok(())
    }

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

    pub(super) fn publish(&self, proxy: &HostProxy) {
        let mut state = proxy.0.state.lock().unwrap();
        state.status.impact = self.revision.as_ref().map(|revision| Impact {
            revision: revision.clone(),
            workspaces: self.workspaces.iter().map(|entry| entry.scope.clone()).collect(),
        });
        let progress = self.core.iter().map(|r| r.progress("Workbench".into()));
        state.status.recovery = progress.chain(self.workspaces.iter().filter_map(|entry| {
            let retry = entry.retry.as_ref().or(self.core.as_ref())?;
            Some(retry.progress(entry.scope.clone()))
        })).collect();
    }

    fn interrupt_core(&mut self, proxy: &HostProxy, now: Instant) {
        let mut state = proxy.0.state.lock().unwrap();
        state.status.phase = HostProxyPhase::Blocked;
        state.status.reason = Some("宿主代理核心或控制接口不可用，受管请求已阻止。".into());
        let core = state.core.clone();
        drop(state);
        if let Some(core) = core { core.stop(); }
        for entry in &mut self.workspaces {
            entry.channel = None;
            entry.reopening = None;
        }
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
                self.renew(proxy, index, proxy.outlet().ok().flatten());
            }
        }
    }

    fn renew(&mut self, proxy: &HostProxy, index: usize, outlet: Option<HostOutlet>) {
        self.publish(proxy);
        let entry = &mut self.workspaces[index];
        let result = outlet.ok_or_else(|| BLOCKED.to_string()).and_then(|outlet| {
            let channel = entry.owner.renew(&entry.id, &outlet)?;
            if !channel.matches(&entry.id, &outlet) { return Err(BLOCKED.into()); }
            Ok(channel)
        });
        match result {
            Ok(channel) => {
                entry.channel = Some(channel);
                entry.retry = None;
            }
            Err(reason) => {
                let retry = entry.retry.as_mut().unwrap();
                retry.cause = if reason == super::workspace::LOOPBACK_INCOMPATIBLE {
                    "loopback"
                } else {
                    "identity"
                };
                retry.failed(Instant::now());
            }
        }
        self.publish(proxy);
    }

    fn restore_workspaces(&mut self, proxy: &HostProxy, attempt: usize) {
        for index in 0..self.workspaces.len() {
            let entry = &mut self.workspaces[index];
            if entry.reopening.is_none() && entry.retry.is_none() && entry.channel.is_none() {
                let mut retry = Retry::new("core", Instant::now());
                retry.attempt = attempt;
                entry.retry = Some(retry);
                self.renew(proxy, index, proxy.outlet().ok().flatten());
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
        self.restore_workspaces(proxy, 0);
        self.publish(proxy);
    }

    pub(super) fn pause(&mut self) {
        self.core = None;
        for entry in &mut self.workspaces {
            entry.retry = None;
            entry.channel = None;
            entry.reopening = None;
        }
        self.refresh_revision();
    }

    pub(super) fn cancel(&mut self) {
        self.core = None;
        self.workspaces.clear();
        self.refresh_revision();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::host_proxy::{HostProxy, HostProxyPhase};

    struct Unavailable;
    impl RuntimeOwner for Unavailable {
        fn renew(&self, _: &WorkspaceIdentity, _: &HostOutlet) -> Result<WorkspaceChannel, String> {
            panic!("no authorization while disabled or blocked");
        }
    }

    #[test]
    fn disable_requires_current_impact_and_keeps_workspaces_protected() {
        let proxy = HostProxy::default();
        let identity = |prefix: &str| WorkspaceIdentity {
            workspace_key: prefix.repeat(64),
            container_id: prefix.repeat(64),
            runtime_id: uuid::Uuid::new_v4().to_string(),
        };
        let first = identity("a");
        proxy.resume_workspace(first.clone(), Arc::new(Unavailable)).unwrap();
        assert!(proxy.outlet().unwrap().is_none());
        let status = proxy.enable();
        let preview = status.impact.unwrap();
        assert_eq!(preview.workspaces.len(), 1);
        assert!(preview.workspaces[0].contains("aaaaaaaa"));
        assert_eq!(proxy.disable().phase, HostProxyPhase::Blocked);
        assert!(proxy.outlet().is_err());
        proxy.resume_workspace(identity("b"), Arc::new(Unavailable)).unwrap();
        let changed = proxy.disable_confirmed(Some(&preview.revision));
        assert_eq!(changed.phase, HostProxyPhase::Blocked);
        let current = changed.impact.unwrap();
        assert_eq!(current.workspaces.len(), 2);
        let closed = proxy.disable_confirmed(Some(&current.revision));
        assert_eq!(closed.phase, HostProxyPhase::Disabled);
        assert!(closed.recovery.is_empty());
        assert!(proxy.outlet().unwrap().is_none());
        assert_eq!(closed.impact.unwrap().workspaces.len(), 2);
        proxy.detach_workspace(&first).unwrap();
        assert_eq!(proxy.status().impact.unwrap().workspaces.len(), 1);
        proxy.shutdown().unwrap();
        assert!(proxy.resume_workspace(first, Arc::new(Unavailable)).is_err());
    }

    #[test]
    fn close_during_backoff_cancels_future_attempts_and_exit_drops_paused_owners() {
        let proxy = HostProxy::default();
        let id = WorkspaceIdentity {
            workspace_key: "a".repeat(64),
            container_id: "b".repeat(64),
            runtime_id: uuid::Uuid::new_v4().to_string(),
        };
        proxy.resume_workspace(id, Arc::new(Unavailable)).unwrap();
        proxy.enable();
        let now = Instant::now();
        // The same synthetic clock and unavailable transport as the T12 limit test.
        proxy.0.lifecycle.lock().unwrap().recovery.interrupt_core(&proxy, now);
        let pending = proxy.status();
        assert_eq!(pending.recovery.len(), 2);
        let closed = proxy.disable_confirmed(Some(&pending.impact.unwrap().revision));
        assert!(closed.recovery.is_empty());
        for seconds in [1, 3, 7, 15, 30, 3600] {
            proxy.0.lifecycle.lock().unwrap().recovery.poll(&proxy, now + Duration::from_secs(seconds));
            assert_eq!(proxy.status().generation, closed.generation);
            assert!(proxy.outlet().unwrap().is_none());
        }
        proxy.shutdown().unwrap();
        assert!(proxy.status().impact.is_none());
    }

    #[test]
    fn review_followup_recovery_publishes_loopback_without_exposing_other_errors() {
        struct Failed(&'static str);
        impl RuntimeOwner for Failed {
            fn renew(&self, _: &WorkspaceIdentity, _: &HostOutlet) -> Result<WorkspaceChannel, String> {
                Err(self.0.into())
            }
        }
        for (reason, expected) in [
            (super::super::workspace::LOOPBACK_INCOMPATIBLE, "loopback"),
            ("private-marker", "identity"),
        ] {
            let proxy = HostProxy::default();
            let mut recovery = Recovery::default();
            let id = WorkspaceIdentity {
                workspace_key: "a".repeat(64), runtime_id: uuid::Uuid::new_v4().to_string(),
                container_id: "b".repeat(64),
            };
            recovery.associate(id, None, Arc::new(Failed(reason))).unwrap();
            recovery.workspaces[0].retry = Some(Retry::new("authentication", Instant::now()));
            let outlet = HostOutlet { owner: Arc::downgrade(&proxy.0), generation: 0 };
            recovery.renew(&proxy, 0, Some(outlet));
            let status = proxy.status();
            assert_eq!(status.recovery[0].cause, expected);
            assert!(!serde_json::to_string(&status).unwrap().contains("private-marker"));
        }
    }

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
