"""D-218 / D-221. Private child of the T11 Rust test in the offline guest."""
import json
import os
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_channel import PROCESS_ARGUMENTS, fixture_root
from aisc.adapters.docker_ import RealDockerExecutor
from aisc.application.runtime import (
    HostRuntimeAuthority, remove_runtime, resolve_mount_docker_sock,
    restart_runtime, start_runtime, stop_runtime,
)


def request(operation, identity=None):
    print(json.dumps(dict(operation=operation, identity=identity)), flush=True)
    return json.loads(sys.stdin.buffer.readline(4096))


def report(message):
    print(message, file=sys.stderr, flush=True)


# The unassociated control has no NET_ADMIN or host Docker socket. Use a
# temporary loopback-only TCP client of the same offline Shadowsocks binary
# to test a supplied synthetic credential, including on a different port.
PROBE = r"""
import ipaddress, json, os, socket, subprocess, sys, tempfile, time
assert not os.path.exists('/var/run/docker.sock')
mode, port, key = json.load(sys.stdin)
gateway = 'host.docker.internal'
print("probe_started", flush=True)
if mode != "business":
    mapped = next(str(ipaddress.IPv4Address(cols[0])) for line in open('/etc/hosts')
                  if gateway in (cols := line.split())[1:] and ":" not in cols[0])
    print("gateway_match" if socket.gethostbyname(gateway) == mapped else "gateway_different",
          flush=True)
    gateway = mapped

def business(conn):
    conn.sendall(b'test')
    return conn.makefile("rb").read(4) == b'pass'

if mode == 'business':
    with socket.create_connection(('192.0.2.2', 8080), timeout=8) as conn:
        assert business(conn)
elif mode == 'management':
    with socket.create_connection((gateway, port), timeout=3) as conn:
        conn.sendall(b'GET /version HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n')
        assert conn.makefile("rb").read(12) == b'HTTP/1.1 401'
elif mode == 'anonymous':
    with socket.create_connection((gateway, port), timeout=2) as conn:
        try:
            assert not business(conn)
        except (TimeoutError, ConnectionResetError):
            pass
else:
    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        local = free.getsockname()
    config = {
        'allow-lan': False, 'log-level': 'warning', 'tun': {'enable': False},
        'tunnels': [{'network': ['tcp'], 'address': f'127.0.0.1:{local[1]}',
                     'target': '192.0.2.2:8080', 'proxy': 'workbench'}],
        'geo-auto-update': False, 'find-process-mode': 'off', 'mode': 'rule',
        'proxies': [{'type': 'ss', 'name': 'workbench', 'server': gateway, 'udp': True,
                     'port': port, 'cipher': '2022-blake3-aes-128-gcm', 'password': key}],
        'rules': ['MATCH,workbench'],
    }
    print("config_ready", flush=True)
    with tempfile.TemporaryDirectory() as temp:
        core = subprocess.Popen(['/usr/local/bin/mihomo', '-d', temp, '-f', '-'],
            cwd=temp, env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin'},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            with core.stdin as pipe:
                pipe.write(json.dumps(config).encode())
            print("core_spawned", flush=True)
            # A bound TCP listener can precede the core accepting application traffic.
            time.sleep(1)
            for _ in range(60):
                assert core.poll() is None
                try:
                    conn = socket.create_connection(local, timeout=6)
                    print("listener_reached", flush=True)
                    break
                except ConnectionRefusedError:
                    time.sleep(.1)
            else:
                raise RuntimeError()
            with conn:
                delivered = False
                try:
                    delivered = business(conn)
                    print("echo_received" if delivered else "no_echo", flush=True)
                except (TimeoutError, ConnectionResetError, BrokenPipeError) as exc:
                    print(type(exc).__name__, flush=True)
                assert core.poll() is None and delivered == (mode == 'valid')
        finally:
            if core.poll() is None:
                core.terminate()
            core.wait(timeout=4)
            with core.stdout as stream:
                log = stream.read(32768).lower()
            for tag in ("refused", "reset", "permission denied", "timeout", "invalid",
                        "handshake", "resolve", "unreachable", "dial", "reject",
                        "authentication", "EOF", "failed", "proxy", "loopback", "error"):
                if tag.lower().encode() in log:
                    print("category_" + tag.replace(" ", "_"), flush=True)
"""


def run(root):
    os.environ.update(AISC_DATA_ROOT=str(root / "data"), XDG_CONFIG_HOME=str(root / "cfg"),
                      APPDATA=str(root / "cfg"))
    image = os.environ["AISC_TEST_IMAGE"]
    engine = RealDockerExecutor()
    grants = {}
    owned = {}
    registry = root / "registry"

    def authorize(identity):
        grant = request("open", identity)
        assert grant["workspace_key"] == identity["workspace_key"]
        assert grant["runtime_id"] == identity["runtime_id"]
        assert all(prior["key"] != grant["key"] for prior in grants.values())
        cid = identity["container_id"]
        grants[cid] = grant
        delivered = engine.run_captured(
            ["exec", "-i", cid, "/usr/local/bin/aisc-workspace-forward", "authorize"],
            input_text=json.dumps(grant) + "\n", timeout=30)
        if delivered.exit_code:
            logs = engine.run_captured(["logs", cid], timeout=5)
            for stage in ("guard", "grant", "gateway", "core", "loopback", "resolver"):
                if "AISC workspace forwarding blocked at " + stage in logs.stderr:
                    report("blocked=" + stage)
            return False
        return True

    authority = HostRuntimeAuthority(authorize, lambda identity: request("revoke", identity))

    def start(name, mode="host_proxy"):
        ws = root / name
        (ws / ".aisc").mkdir(parents=True)
        (ws / ".aisc/config.json").write_text(
            '{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
        assert not resolve_mount_docker_sock(ws)
        rid = str(uuid.uuid4())
        result = start_runtime(rid, str(ws), image, mode, "temporary", "workbench", engine,
                               registry, mount_docker_sock=False, _host_authority=authority)
        owned[rid] = result.container_id
        assert result.ready and result.config["network"] == mode
        audit(result.container_id)
        return rid

    def audit(cid):
        for argv in (["inspect", cid], ["logs", cid],
                     ["exec", "--user", "0", cid, "/usr/bin/python3", "-I", "-B", "-c", PROCESS_ARGUMENTS]):
            result = engine.run_captured(argv, timeout=8)
            if result.exit_code:
                report("evidence_unavailable=" + argv[0])
                raise RuntimeError("private delivery evidence unavailable")
            if argv[0] == "inspect":
                mounts = json.loads(result.stdout)[0]["Mounts"]
                assert not any(m["Destination"] == "/var/run/docker.sock" for m in mounts)
            for grant in grants.values():
                assert grant["key"] not in result.stdout + result.stderr

    def probe(label, rid, mode="business", port=None, key=None):
        before = request("count")
        checked = engine.run_captured(
            ["exec", "-i", owned[rid], "/usr/bin/python3", "-I", "-c", PROBE],
            input_text=json.dumps([mode, port, key]) + "\n", timeout=18,
        )
        after = request("count")
        report(f"{label} client={checked.exit_code} selected={after - before}")
        if checked.exit_code or mode in ("valid", "anonymous", "management"):
            for stage in ("probe_started", "gateway_match", "gateway_different",
                          "config_ready", "core_spawned", "listener_reached",
                          "TimeoutError", "ConnectionResetError", "BrokenPipeError",
                          "echo_received", "no_echo"):
                if stage in checked.stdout.splitlines():
                    report("probe_stage=" + stage)
            for tag in ("refused", "reset", "permission_denied", "timeout", "invalid",
                        "handshake", "resolve", "unreachable", "dial", "reject",
                        "authentication", "EOF", "failed", "proxy", "loopback", "error"):
                if "category_" + tag in checked.stdout.splitlines():
                    report("probe_category=" + tag)
            for reason in ("PermissionError", "ConnectionRefusedError", "ConnectionResetError",
                           "TimeoutError", "FileNotFoundError", "AssertionError", "RuntimeError",
                           "OSError", "gaierror"):
                if reason in checked.stderr:
                    report("probe_error=" + reason)
        assert checked.exit_code == 0 and after - before == int(mode in ("business", "valid"))

    def rebuild(rid, mode):
        stopped = stop_runtime(rid, engine, registry, _host_authority=authority)
        assert stopped.state == "stopped"
        assert not resolve_mount_docker_sock(stopped.workspace)
        fresh = restart_runtime(rid, engine, registry, _host_authority=authority, _network=mode)
        assert fresh.state == "running" and fresh.network == mode
        assert (fresh.container_id == owned[rid]) == (mode == stopped.network)
        owned[rid] = fresh.container_id
        audit(fresh.container_id)

    def remove(rid):
        result = remove_runtime(rid, engine, registry, force=True, _host_authority=authority)
        assert result.state == "not_found"
        check = engine.run_captured(
            ["ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + rid], timeout=8)
        assert check.exit_code == 0 and not check.stdout.strip()
        del owned[rid]

    try:
        a = start("a")
        b = start("b")
        control = start("control", "direct")
        old, other = grants[owned[a]], grants[owned[b]]
        assert old["port"] != other["port"]
        probe("a", a)
        probe("b", b)
        probe("anonymous", control, "anonymous", old["port"])
        probe("management_401", control, "management", request("management"))
        probe("a_after_b", a)
        try:
            probe("control_positive", control, "valid", old["port"], old["key"])
        except AssertionError:
            probe("a_after_control", a)
            probe("b_control", control, "valid", other["port"], other["key"])
            raise
        probe("a_to_b", control, "deny", other["port"], old["key"])
        probe("b_to_a", control, "deny", old["port"], other["key"])
        probe("b_after_cross", b)
        rebuild(a, "host_proxy")
        new = grants[owned[a]]
        probe("old_to_renewed", control, "deny", new["port"], old["key"])
        probe("renewed", a)
        probe("renewed_positive", control, "valid", new["port"], new["key"])
        probe("b_after_rotation", b)
        rebuild(a, "direct")
        probe("after_switch", control, "deny", new["port"], new["key"])
        probe("b_after_switch", b)
        remove(b)
        probe("after_destroy", control, "deny", other["port"], other["key"])
        for cid in owned.values():
            audit(cid)
        for path in (root / "data/logs").glob("aisc.log*"):
            assert all(g["key"] not in path.read_text(encoding="utf-8") for g in grants.values())
        report("synthetic_keys_private=true")
    finally:
        errors = 0
        for rid in list(owned):
            try:
                remove(rid)
            except Exception:
                errors += 1
                engine.remove_container(owned[rid], force=True)
        assert not errors
        report("all_containers_removed=true")


if __name__ == "__main__":
    if (os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001"
            or os.getenv("AISC_TEST_CHANNEL_DENIAL") != "1"
            or not sys.flags.isolated or not __debug__):
        raise SystemExit(2)
    with fixture_root("t11-") as root:
        run(root)
