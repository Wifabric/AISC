//! D-218 guest only. A fresh D-223 owner runs alongside two ordinary workspaces.
use super::{core::loopback, private::ManagedCli, HostProxy, HostProxyPhase};
use std::{
    io::{BufRead, BufReader, Write},
    net::{TcpListener, UdpSocket},
    path::PathBuf,
    process::{Command, Stdio},
    time::Duration,
};
use tokio_util::sync::CancellationToken;

#[test]
#[ignore = "D-218 isolated offline Windows and Docker Desktop guest only"]
fn guest_matrix() {
    assert_eq!(std::env::var("AISC_TEST_OFFLINE_GUEST").unwrap(), "b3-proxy-001");
    let base = PathBuf::from(std::env::var_os("AISC_TEST_ROOT").unwrap());
    let temp = tempfile::Builder::new().prefix("t15-").tempdir_in(&base).unwrap();
    let root = temp.path();
    let cli = ManagedCli::guest(root);
    let settings = root.join("settings");
    std::fs::create_dir(&settings).unwrap();
    let ws = root.join("workspace");
    std::fs::create_dir_all(ws.join(".aisc")).unwrap();
    std::fs::write(
        ws.join(".aisc/config.json"),
        r#"{"schema_version":1,"defaults":{"mount_docker_sock":false}}"#,
    ).unwrap();

    let mut driver = Command::new(std::env::var_os("AISC_TEST_PYTHON").unwrap())
        .current_dir(root)
        .args(["-I", "-B"])
        .arg(base.join("tests/integration/docker/host_matrix.py"))
        .env("AISC_DATA_ROOT", root.join("data"))
        .env("XDG_CONFIG_HOME", root.join("cfg"))
        .env("APPDATA", root.join("cfg"))
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut reader = BufReader::new(driver.stdout.take().unwrap());
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    let receiver = loopback(line.trim().parse().expect("host receiver unavailable"));
    let bundle = std::env::var_os("AISC_TEST_HOST_BUNDLE").unwrap().into();
    let controlled = HostProxy::controlled_socks(bundle, receiver, "192.0.2.53".parse().unwrap());
    let proxy = crate::recovery::startup(&settings, Some(&settings)).unwrap().start_host_proxy(controlled);
    assert_eq!(proxy.enable().phase, HostProxyPhase::Ready);
    let rid = uuid::Uuid::new_v4().to_string();
    let cancel = CancellationToken::new();
    let op = |action: &str| {
        let mut argv = vec![
            "runtime".into(), action.into(), "--runtime-id".into(), rid.clone(),
            "--workspace".into(), ws.display().to_string(), "--format".into(), "json".into(),
        ];
        if matches!(action, "preflight" | "start") {
            argv.extend([
                "--network".into(), "host_proxy".into(), "--image".into(),
                std::env::var("AISC_TEST_IMAGE").unwrap(), "--scope".into(), "temporary".into(),
            ]);
        }
        cli.runtime(&proxy, &argv, Duration::from_secs(120), &cancel)
            .unwrap_or_else(|err| panic!("{action} {}", err.code)).data.unwrap()
    };
    let preflight = op("preflight");
    assert!(preflight["can_start"] == true && preflight["spec"]["network"] == "host_proxy");
    let started = op("start");
    let cid = started["container_id"].as_str().unwrap();
    let port = proxy.workspace_port(&rid, cid).unwrap();
    let sent = writeln!(driver.stdin.take().unwrap(), "{rid} {cid}");
    let result = driver.wait().unwrap();

    // A failed observation must not leave the authorized C workspace behind.
    assert_eq!(op("stop")["state"], "stopped");
    assert!(proxy.status().impact.is_none());
    assert_eq!(op("remove")["state"], "not_found");
    proxy.shutdown().unwrap();
    let _tcp = TcpListener::bind(loopback(port)).unwrap();
    let _udp = UdpSocket::bind(loopback(port)).unwrap();
    temp.close().unwrap();
    eprintln!("host_removed=true revoked=true released=tcp+udp root_removed=true");
    sent.unwrap();
    assert!(started["ready"] == true && started["config"]["network"] == "host_proxy");
    assert!(result.success(), "matrix driver failed");
    line.clear();
    reader.read_line(&mut line).unwrap();
    assert_eq!(line.trim(), "verified");
}
