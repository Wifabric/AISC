//! Process ownership checks for local endpoints. Never select a process by name.
use std::mem::size_of_val;
use std::net::{Ipv4Addr, TcpStream};
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::process::Child;
use std::ptr;
use windows_sys::Win32::{
    Foundation::ERROR_INSUFFICIENT_BUFFER,
    NetworkManagement::IpHelper::*,
    Networking::WinSock::AF_INET,
    System::JobObjects::*,
};

/// Attach before delivering configuration. If Workbench exits abnormally the
/// last handle closes and Windows also terminates this specific child.
pub(super) fn supervise(child: &Child) -> Option<OwnedHandle> {
    unsafe {
        let handle = CreateJobObjectW(ptr::null(), ptr::null());
        if handle.is_null() {
            return None;
        }
        // Newly created, non-inheritable handle. OwnedHandle closes on every exit.
        let job = OwnedHandle::from_raw_handle(handle);
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(handle, JobObjectExtendedLimitInformation,
            (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(), size_of_val(&limits) as u32) == 0
            || AssignProcessToJobObject(handle, child.as_raw_handle()) == 0 {
            return None;
        }
        Some(job)
    }
}

// Check the exact accepted connection before sending either credential.
// The resource check and a successful bind probe alone cannot exclude races.
pub(super) fn owned_peer(stream: &TcpStream, pid: u32) -> bool {
    let (Ok(client), Ok(server)) = (stream.local_addr(), stream.peer_addr()) else {
        return false;
    };
    let mut bytes = 0;
    let mut table = Vec::<u32>::new();
    for _ in 0..4 {
        let buffer = if table.is_empty() { ptr::null_mut() } else { table.as_mut_ptr().cast() };
        // The Windows IPv4 owner table is a DWORD count followed by DWORD-aligned rows.
        let result = unsafe { GetExtendedTcpTable(buffer, &mut bytes, 0, AF_INET.into(), TCP_TABLE_OWNER_PID_ALL, 0) };
        if result == ERROR_INSUFFICIENT_BUFFER {
            table.resize((bytes as usize).div_ceil(4), 0);
            continue;
        }
        if result != 0 || table.is_empty() {
            return false;
        }
        let loopback = u32::from_ne_bytes(Ipv4Addr::LOCALHOST.octets());
        let words = std::mem::size_of::<MIB_TCPROW_OWNER_PID>() / 4;
        return table[1..].chunks_exact(words).take(table[0] as usize).any(|row| {
            // Complete row, aligned as above. All fields are u32.
            let row = unsafe { &*row.as_ptr().cast::<MIB_TCPROW_OWNER_PID>() };
            row.dwState == MIB_TCP_STATE_ESTAB as u32
                && row.dwOwningPid == pid
                && row.dwLocalAddr == loopback && row.dwRemoteAddr == loopback
                && u16::from_be(row.dwLocalPort as u16) == server.port()
                && u16::from_be(row.dwRemotePort as u16) == client.port()
        });
    }
    false
}

/// Require the IPv4 UDP socket on this exact loopback port to belong to the
/// same managed core as the authenticated control and accepted TCP sockets.
pub(super) fn owned_udp(port: u16, pid: u32) -> bool {
    let mut bytes = 0;
    let mut table = Vec::<u32>::new();
    for _ in 0..4 {
        let buffer = if table.is_empty() { ptr::null_mut() } else { table.as_mut_ptr().cast() };
        let result = unsafe {
            GetExtendedUdpTable(buffer, &mut bytes, 0, AF_INET.into(), UDP_TABLE_OWNER_PID, 0)
        };
        if result == ERROR_INSUFFICIENT_BUFFER {
            table.resize((bytes as usize).div_ceil(4), 0);
            continue;
        }
        if result != 0 || table.is_empty() { return false; }
        let words = std::mem::size_of::<MIB_UDPROW_OWNER_PID>() / 4;
        return table[1..].chunks_exact(words).take(table[0] as usize).any(|row| {
            // As for TCP above, all fields are DWORDs.
            let row = unsafe { &*row.as_ptr().cast::<MIB_UDPROW_OWNER_PID>() };
            row.dwOwningPid == pid
                && row.dwLocalAddr == u32::from_ne_bytes(Ipv4Addr::LOCALHOST.octets())
                && u16::from_be(row.dwLocalPort as u16) == port
        });
    }
    false
}
