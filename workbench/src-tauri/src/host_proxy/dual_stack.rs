//! D-212 controlled receiver. No live network, DNS or user profile.
use super::{core::loopback, workspace::WorkspaceIdentity, HostProxy, HostProxyPhase};
use std::{
    io::{BufRead, BufReader, Read, Write},
    net::{TcpListener, TcpStream, UdpSocket},
    path::PathBuf,
    process::{Command, Stdio},
    time::{Duration, Instant},
};

// Only the four synthetic destinations are served. No external connects.
// Resolve the fixture's IPv6 documentation address to a real IPv6-only
// receiver. This must fail if the guest lacks IPv6 loopback.
fn ipv6_reply(payload: &[u8]) -> [u8; 4] {
    let listener = TcpListener::bind("[::1]:0").expect("IPv6 receiver unavailable");
    let timeout = Duration::from_secs(3);
    let mut relay = TcpStream::connect_timeout(&listener.local_addr().unwrap(), timeout).unwrap();
    relay.set_read_timeout(Some(timeout)).unwrap();
    relay.write_all(payload).unwrap();
    let (mut receiver, peer) = listener.accept().unwrap();
    assert!(peer.is_ipv6() && peer.ip().is_loopback());
    receiver.set_read_timeout(Some(timeout)).unwrap();
    let mut data = [0; 4];
    receiver.read_exact(&mut data).unwrap();
    assert_eq!(&data, b"ipv6");
    receiver.write_all(b"pass").unwrap();
    relay.read_exact(&mut data).unwrap();
    data
}

pub(super) fn receive(selected: &TcpListener, udp: &UdpSocket, runtime: &mut std::process::Child, expected: &[u8; 4]) {
    let deadline = Instant::now() + Duration::from_secs(60);
    let mut associations = Vec::new();
    let mut data = [0; 1024];
    let mut counts = [0; 4];
    while counts != [1; 4] {
        assert!(Instant::now() < deadline, "receiver counts {counts:?}");
        assert!(runtime.try_wait().unwrap().is_none(), "driver exited at counts {counts:?}");
        if let Ok((mut conn, _)) = selected.accept() {
            conn.set_nonblocking(false).unwrap();
            conn.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            conn.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
            conn.read_exact(&mut data[..2]).unwrap();
            assert_eq!(data[0], 5);
            let n = data[1] as usize;
            conn.read_exact(&mut data[..n]).unwrap();
            assert!(data[..n].contains(&0));
            conn.write_all(&[5, 0]).unwrap();
            conn.read_exact(&mut data[..4]).unwrap();
            let command = data[1];
            let n = match data[3] { 1 => 4, 4 => 16, _ => panic!("unexpected SOCKS target") };
            conn.read_exact(&mut data[..n + 2]).unwrap();
            let mut response = [5, 0, 0, 1, 127, 0, 0, 1, 0, 0];
            response[8..].copy_from_slice(&udp.local_addr().unwrap().port().to_be_bytes());
            conn.write_all(&response).unwrap();
            if command == 3 {
                associations.push(conn);
                continue;
            }
            assert_eq!(command, 1);
            assert_eq!(&data[n..n + 2], &8080u16.to_be_bytes());
            let mut mark = [0; 4];
            conn.read_exact(&mut mark).unwrap();
            if n == 4 {
                assert_eq!(&data[..n], &[192, 0, 2, 2]);
                assert_eq!(&mark, expected);
                conn.write_all(b"pass").unwrap();
                counts[0] += 1;
            } else {
                assert_eq!(&data[..n], &"2001:db8::2".parse::<std::net::Ipv6Addr>().unwrap().octets());
                conn.write_all(&ipv6_reply(&mark)).unwrap();
                counts[3] += 1;
            }
        }
        if let Ok((n, peer)) = udp.recv_from(&mut data) {
            assert!(n >= 10 && data[..4] == [0, 0, 0, 1]);
            let mut reply = data[..10].to_vec();
            match &data[4..10] {
                [192, 0, 2, 3, 0x1f, 0x90] => {
                    assert_eq!(&data[10..n], b"echo");
                    reply.extend_from_slice(b"pong");
                    counts[1] += 1;
                }
                [192, 0, 2, 53, 0, 53] => {
                    assert!(n >= 22);
                    assert_eq!(&data[14..16], &[0, 1]);
                    let question = b"\x05probe\x04test\0\0\x01\0\x01";
                    assert!(data[22..n].starts_with(question));
                    reply.extend_from_slice(&data[10..12]);
                    reply.extend_from_slice(b"\x81\x80\0\x01\0\x01\0\0\0\0");
                    reply.extend_from_slice(question);
                    reply.extend_from_slice(b"\xc0\x0c\0\x01\0\x01\0\0\0\x1e\0\x04\xc0\0\x02\x2a");
                    counts[2] += 1;
                }
                _ => panic!("unexpected datagram target"),
            }
            udp.send_to(&reply, peer).unwrap();
        }
        assert!(counts.iter().all(|&n| n <= 1), "duplicates {counts:?}");
        std::thread::sleep(Duration::from_millis(5));
    }
}

fn delivery(guest: bool) {
    let root = PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap());
    let selected = TcpListener::bind(loopback(0)).unwrap();
    let udp = UdpSocket::bind(loopback(0)).unwrap();
    selected.set_nonblocking(true).unwrap();
    udp.set_nonblocking(true).unwrap();
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let proxy = HostProxy::controlled_socks(bundle, loopback(selected.local_addr().unwrap().port()),
                                             "192.0.2.53".parse().unwrap());
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    let outlet = proxy.outlet().unwrap().unwrap();
    let script = if guest { "tests/integration/docker/host_channel.py" }
                 else { "tests/integration/docker/loopback_channel.py" };
    let mut runtime = Command::new(std::env::var_os("AISC_TEST_PYTHON").unwrap())
        .current_dir(&root).args(["-I", "-B", script])
        .env("AISC_TEST_CHANNEL_DUAL_STACK", "1").env_remove("AISC_TEST_CHANNEL_DENIAL")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut reader = BufReader::new(runtime.stdout.take().unwrap());
    let mut request = String::new();
    reader.read_line(&mut request).unwrap();
    let identity: WorkspaceIdentity = serde_json::from_str(&request).expect("runtime identity");
    let channel = outlet.open_workspace(identity).unwrap();
    let addr = loopback(channel.port());
    let mut input = runtime.stdin.take().unwrap();
    let activated = channel.activate(|bytes| input.write_all(bytes));
    if let Err(e) = activated {
        drop(input);
        let _ = runtime.wait();
        panic!("{e}");
    }
    eprintln!("channel_nonce_verified=true");
    if guest {
        super::workspace::serve_guest(runtime, reader, input, channel, |runtime| {
            receive(&selected, &udp, runtime, b"test");
        });
    } else {
        drop(input);
        receive(&selected, &udp, &mut runtime, b"test");
        assert!(runtime.wait().unwrap().success());
        drop(channel);
    }
    assert_eq!(selected.accept().unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    assert_eq!(udp.recv_from(&mut [0; 1024]).unwrap_err().kind(), std::io::ErrorKind::WouldBlock);
    let _tcp = TcpListener::bind(addr).unwrap();
    let _udp = UdpSocket::bind(addr).unwrap();
    assert_eq!(proxy.disable().phase, HostProxyPhase::Disabled);
    eprintln!("tcp=1 udp=1 dns=1 ipv6=1 extra=0 released=tcp+udp");
}

#[test]
#[ignore = "two verified Windows cores on synthetic loopback only, no TUN or Docker"]
fn loopback_workspace_delivery() {
    delivery(false);
}

#[test]
#[ignore = "D-218 isolated offline Docker Desktop guest only"]
fn guest_workspace_delivery() {
    assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
    delivery(true);
}
