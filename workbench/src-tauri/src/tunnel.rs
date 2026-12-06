//! 2.1.10 R4a: local→remote gateway port tunnels.
//!
//! A remote target's web-gateway ports (`127.0.0.1:47000..` on the REMOTE
//! machine) are unreachable from the local browser. The fix is an
//! `ssh -L 127.0.0.1:local:127.0.0.1:remote <target> -N` forward per port,
//! where `local` is a FREE local port — a local runtime's gateway may already
//! hold the remote's host-port number (both machines allocate 47000..47999
//! independently), so reusing the same number would collide. The caller
//! rewrites the service URL to the returned local port; the gateway routes by
//! the `p<port>` host prefix, so the port in the URL is irrelevant to routing.
//!
//! Lifecycle: one tunnel per (target, remote port), created on demand before
//! the opener runs, verified by a local TCP probe; ALL tunnels are torn down
//! on target switch/clear.

use std::collections::HashMap;
use std::net::TcpStream;
use std::sync::Mutex;
use std::time::Duration;

use crate::cli::SshTarget;
use crate::error::WorkbenchError;

/// One established local→remote forward: the local port the opener uses and
/// the ssh process that owns it.
pub struct Tunnel {
    local_port: u16,
    child: tokio::process::Child,
}

#[derive(Default)]
pub struct TunnelRegistry(pub Mutex<HashMap<(String, u16), Tunnel>>);

/// The ssh client binary — the SAME deterministic resolution CliTarget uses
/// (Windows: system OpenSSH absolute path; the GUI PATH may front Git's msys
/// ssh with pipe quirks).
pub fn ssh_program() -> std::ffi::OsString {
    #[cfg(windows)]
    {
        const SYS_SSH: &str = r"C:\Windows\System32\OpenSSH\ssh.exe";
        if std::path::Path::new(SYS_SSH).is_file() {
            return SYS_SSH.into();
        }
    }
    "ssh".into()
}

fn target_key(t: &SshTarget) -> String {
    format!("{}:{}:{:?}", t.host, t.port.unwrap_or(22), t.key_path)
}

/// Ensure a tunnel for (target, remote port) exists and accepts local
/// connections, and return the LOCAL port it binds.
///
/// The remote gateway binds its own loopback host port (47000..47999 on the
/// REMOTE). Reusing that exact number locally is unsafe: a local runtime's
/// gateway can already hold it (the two machines allocate the same range
/// independently), and `ssh -L` then fails to bind. So the tunnel binds a
/// free local port and forwards it to the remote's host port; the caller
/// builds the URL from the returned local port. Idempotent per
/// (target, remote port): a healthy tunnel is reused; a dead child is
/// replaced.
pub async fn ensure_gateway_tunnel(
    registry: &TunnelRegistry,
    t: &SshTarget,
    remote_host_port: u16,
) -> Result<u16, WorkbenchError> {
    let key = (target_key(t), remote_host_port);

    // Reuse: if the child is alive AND the port answers, done.
    {
        let mut guard = registry
            .0
            .lock()
            .map_err(|_| WorkbenchError::cli_protocol().with_detail("tunnel registry"))?;
        if let Some(tunnel) = guard.get_mut(&key) {
            if tunnel.child.try_wait().map(|s| s.is_none()).unwrap_or(false)
                && probe_local(tunnel.local_port, 0)
            {
                return Ok(tunnel.local_port);
            }
            guard.remove(&key);
        }
    }

    let local_port = find_free_local_port()?;

    // Spawn `ssh -N -L 127.0.0.1:local:127.0.0.1:remote <opts> <host>`
    let mut argv: Vec<String> = vec!["-N".into(), "-L".into()];
    argv.push(format!("127.0.0.1:{local_port}:127.0.0.1:{remote_host_port}"));
    // If the freed local port was grabbed before ssh binds, exit rather than
    // stay alive with a dead forward while the probe hits the foreign listener.
    argv.push("-o".into());
    argv.push("ExitOnForwardFailure=yes".into());
    argv.extend(t.client_args());
    argv.push(t.host.clone());

    let mut cmd = tokio::process::Command::new(ssh_program());
    cmd.args(&argv)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("tunnel spawn: {e}")))?;

    // Bounded wait for the local forward to answer (ssh handshake + bind).
    let mut ok = false;
    for _ in 0..40 {
        if child.try_wait().map(|s| s.is_some()).unwrap_or(true) {
            return Err(WorkbenchError::cli_protocol().with_detail(
                "tunnel ssh exited — check the machine's reachability",
            ));
        }
        if probe_local(local_port, 25) {
            ok = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    if !ok {
        let _ = child.kill().await;
        return Err(WorkbenchError::cli_timeout().with_detail("tunnel port never answered"));
    }

    if let Ok(mut guard) = registry.0.lock() {
        guard.insert(key, Tunnel { local_port, child });
    }
    Ok(local_port)
}

/// Bind an ephemeral loopback port, read the number, then release it for the
/// ssh forward to grab. The release→bind window is a TOCTOU: if another process
/// takes the port, `ExitOnForwardFailure=yes` makes ssh exit so the caller
/// errors instead of opening a URL to the wrong service. A foreign listener
/// answering the probe before ssh's bind is a residual, bounded race (the
/// probe loop retries across the ~4s window) — accepted for this fix.
fn find_free_local_port() -> Result<u16, WorkbenchError> {
    let listener = std::net::TcpListener::bind("127.0.0.1:0")
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("no free local port: {e}")))?;
    let port = listener
        .local_addr()
        .map_err(|e| WorkbenchError::cli_protocol().with_detail(format!("local port read: {e}")))?
        .port();
    Ok(port)
}

/// Tear down every tunnel (target switch/clear; Workbench shutdown).
pub fn close_all_tunnels(registry: &TunnelRegistry) {
    if let Ok(mut guard) = registry.0.lock() {
        for (_, tunnel) in guard.drain() {
            let mut child = tunnel.child;
            #[cfg(windows)]
            {
                // tree-kill: ssh may have inherited console children
                use std::os::windows::process::CommandExt;
                if let Some(pid) = child.id() {
                    let _ = std::process::Command::new("taskkill")
                        .args(["/PID", &pid.to_string(), "/T", "/F"])
                        .creation_flags(0x0800_0000)
                        .stdout(std::process::Stdio::null())
                        .stderr(std::process::Stdio::null())
                        .status();
                }
            }
            #[cfg(not(windows))]
            {
                let _ = child.start_kill();
            }
        }
    }
}

/// Is anything answering on 127.0.0.1:port? (timeout_ms per attempt)
fn probe_local(port: u16, timeout_ms: u64) -> bool {
    let addr = format!("127.0.0.1:{port}");
    // Blocking connect with a short-lived socket; 0 timeout = instant check.
    use std::net::ToSocketAddrs;
    let Ok(mut addrs) = addr.to_socket_addrs() else {
        return false;
    };
    let Some(a) = addrs.next() else { return false };
    let dur = Duration::from_millis(if timeout_ms == 0 { 1 } else { timeout_ms });
    TcpStream::connect_timeout(&a, dur).is_ok()
}
