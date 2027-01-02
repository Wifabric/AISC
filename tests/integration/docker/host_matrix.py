"""D-207 offline receivers. No credential handling or external forwarding."""
import contextlib
import ipaddress
import json
import os
import socket
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

CALIBRATION = (b"calA", b"calB", b"calC")
REQUESTS = (b"reqA", b"reqB", b"reqC")


def verify(records):
    assert len(records) == 3 and all(log for log in records), "missing observations"
    assert tuple(log[0] for log in records) == CALIBRATION, "invalid controls"
    counts = tuple(tuple(log.count(mark) for log in records) for mark in REQUESTS)
    assert counts == ((1, 0, 0), (0, 1, 0), (0, 0, 1)), f"delivery matrix {counts}"
    assert all(len(log) == 2 for log in records), "unexpected traffic"
    return counts


class Receiver:
    """Record by listening socket, never route or filter on the marker."""

    def __init__(self, *, socks):
        self.socks = socks
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.marks = []
        self.stopping = threading.Event()

    def __enter__(self):
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.task = self.pool.submit(self.serve)
        return self

    def __exit__(self, *args):
        self.stopping.set()
        try:
            self.task.result(timeout=10)
        finally:
            self.listener.close()
            self.pool.shutdown()

    def serve(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except socket.timeout:
                if self.stopping.is_set():
                    return
                continue
            with conn, conn.makefile("rb") as stream:
                conn.settimeout(6)
                if self.socks:
                    version, n = stream.read(2)
                    assert version == 5 and 0 in stream.read(n)
                    conn.sendall(bytes([5, 0]))
                    # Only TCP CONNECT to the documentation address, never forwarded.
                    assert stream.read(10) == bytes([5, 1, 0, 1, 192, 0, 2, 2, 31, 144])
                    conn.sendall(bytes([5, 0, 0, 1, 127, 0, 0, 1, 0, 0]))
                data = stream.read(4)
                assert len(data) == 4
                self.marks.append(data)
                conn.sendall(b"pass")


def report(message):
    print(message, file=sys.stderr, flush=True)


def require_guest():
    if (not sys.flags.isolated or not __debug__
            or os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001"):
        raise SystemExit(2)


def docker(*args):
    require_guest()
    from aisc.adapters.docker_ import RealDockerExecutor

    out = RealDockerExecutor().run_captured(list(args), timeout=16)
    assert not out.exit_code, f"Docker {args[0]} failed"
    return out.stdout.strip()


@dataclass(frozen=True)
class Workspace:
    rid: str
    cid: str
    ws: Path
    network: str
    gateway: str = ""

    def check(self):
        from aisc.cli.commands.runtime import cmd_runtime_inspect
        from aisc.adapters.docker_ import RealDockerExecutor

        data = cmd_runtime_inspect(self.rid, str(self.ws), executor=RealDockerExecutor())
        assert data["state"] == "running" and not data["stale"]
        assert data["container_id"] == self.cid and data["config"]["network"] == self.network
        assert Path(data["config"]["workspace"]) == self.ws
        info, = json.loads(docker("inspect", self.cid))
        assert info["Id"] == self.cid and info["State"]["Running"]
        assert all(m["Destination"] != "/var/run/docker.sock" for m in info["Mounts"])
        return info["Image"]


@contextlib.contextmanager
def workspace(root, network, port=None, *, gateway=""):
    require_guest()
    from aisc.adapters.docker_ import RealDockerExecutor
    from aisc.application.runtime import resolve_mount_docker_sock
    from aisc.cli.commands.runtime import cmd_runtime_preflight, cmd_runtime_start, cmd_runtime_remove

    assert network in ("direct", "proxy")
    ws = root / network
    (ws / ".aisc").mkdir(parents=True)
    (ws / ".aisc/config.json").write_text('{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
    assert resolve_mount_docker_sock(ws) is False
    args = dict(runtime_id=str(uuid.uuid4()), workspace=str(ws), executor=RealDockerExecutor())
    choice = dict(**args, image=os.environ["AISC_TEST_IMAGE"], scope="temporary", network=network)
    preflight = cmd_runtime_preflight(**choice)
    assert preflight["can_start"] and preflight["spec"]["network"] == network
    if network == "proxy":
        # Keep the normal subscription conversion and TUN. No downloaded profile.
        assert ipaddress.IPv4Address(gateway).is_private and 0 < port < 65536
        path = root / "container.yaml"
        path.write_text(f"""mode: rule
log-level: silent
geo-auto-update: false
dns:
  enable: false
proxies:
  - {{name: controlled, type: socks5, server: {gateway}, port: {port}}}
proxy-groups:
  - {{name: isolated, type: select, proxies: [controlled]}}
rules:
  - IP-CIDR,192.0.2.2/32,isolated,no-resolve
  - MATCH,REJECT
""")
        choice["proxy_config"] = str(path)
    started = cmd_runtime_start(**choice)
    try:
        assert started["ready"] and started["config"]["network"] == network
        cid = started["container_id"]
        if network == "direct":
            hosts = docker("exec", cid, "cat", "/etc/hosts")
            gateway = next(cols[0] for line in hosts.splitlines()
                           if "host.docker.internal" in (cols := line.split())[1:] and ":" not in cols[0])
        report(f"{network}_started=true")
        yield Workspace(args["runtime_id"], cid, ws, network, gateway)
    finally:
        assert cmd_runtime_remove(**args, force=True)["state"] == "not_found"
        assert not docker("ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + args["runtime_id"])
        report(f"{network}_removed=true")


# All clients announce readiness before the driver releases any request.
# The two TUN clients see exactly the same destination. Direct has no route
# to TEST-NET, so its controlled target is the guest's loopback mapping.
PROGRAM = """
import os, signal, socket, sys
signal.alarm(30)
assert not os.path.exists('/var/run/docker.sock')
assert os.environ['AISC_RUNTIME_ID'] == sys.argv[1]
for name in list(os.environ):
    if name.lower().endswith('_proxy'):
        del os.environ[name]
print('ready', flush=True)
mark = sys.stdin.buffer.read(4)
assert len(mark) == 4
with socket.create_connection((sys.argv[2], int(sys.argv[3])), timeout=8) as conn:
    conn.sendall(mark)
    assert conn.makefile('rb').read(4) == b'pass'
"""


def dispatch(workspaces, marks, direct_port):
    require_guest()
    assert len(workspaces) == len(marks) and all(len(mark) == 4 for mark in marks)
    barrier = threading.Barrier(len(workspaces), timeout=16)

    def send(item, mark):
        target = (item.gateway, direct_port) if item.network == "direct" else ("192.0.2.2", 8080)
        with subprocess.Popen(
            ["docker", "exec", "-i", item.cid, "/usr/bin/python3", "-I", "-c",
             PROGRAM, item.rid, target[0], str(target[1])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as client:
            try:
                assert client.stdout.readline().strip() == b"ready", f"{item.network} not ready"
                barrier.wait()
                client.communicate(mark, timeout=14)
                assert client.returncode == 0, f"{item.network} delivery failed"
            finally:
                if client.poll() is None:
                    client.kill()

    with ThreadPoolExecutor(max_workers=len(workspaces)) as pool:
        list(pool.map(send, workspaces, marks))


def queries(actions):
    # Demand actual exec observations for each container, including the direct one.
    commands = [a.removeprefix("exec_create: ") for a in actions if a.startswith("exec_create: ")]
    assert any(c.startswith("/usr/bin/python3 -I -c ") for c in commands), "missing Docker exec events"
    return sum("aisc-proxy-nodes" in c for c in commands)


def controls(workspaces):
    from types import SimpleNamespace
    from aisc.cli.commands.network import cmd_proxy_nodes
    from aisc.domain.models import CliError

    def select(ws, runtime):
        return cmd_proxy_nodes(SimpleNamespace(
            workspace=ws.ws, runtime_id=runtime.rid, action="select",
            group="isolated", node="controlled", value="",
        ))

    direct, proxy, host = workspaces
    assert select(proxy, proxy)["selected"] == "controlled"
    denied = 0
    for ws in workspaces:
        for runtime in workspaces:
            if ws is proxy and runtime is proxy:
                continue
            try:
                select(ws, runtime)
            except CliError as error:
                assert error.error_code == "AISC_ERR_NETWORK_INVALID"
                denied += 1
    assert denied == 8
    report("control_allowed=1 rejected_cross=6 rejected_non_proxy=2")


def audit_queries(workspaces):
    import time

    # Query the engine's bounded history only for our three new IDs. Avoid
    # wall clock skew and leave one second after the last exec before cutoff.
    time.sleep(2)
    counts = []
    for item in workspaces:
        lines = docker("events", "--since", "15m", "--until", "1s",
                       "--filter", "container=" + item.cid, "--format", "{{json .Action}}")
        counts.append(queries([json.loads(line) for line in lines.splitlines()]))
    report(f"node_exec={counts}")
    assert counts == [0, 1, 0]


def main():
    require_guest()
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
    root = Path.cwd()
    with Receiver(socks=False) as direct, Receiver(socks=True) as proxy, Receiver(socks=True) as host:
        print(host.port, flush=True)
        rid, cid = sys.stdin.readline().split()
        c = Workspace(rid, cid, root / "workspace", "host_proxy")
        with workspace(root, "direct") as a, workspace(root, "proxy", proxy.port, gateway=a.gateway) as b:
            workspaces = [a, b, c]
            assert all(len({getattr(item, key) for item in workspaces}) == 3 for key in ("rid", "cid", "ws"))
            assert len({item.check() for item in workspaces}) == 1
            report("readbacks=3 same_image=true management_mounts=0")
            controls(workspaces)
            receivers = (direct, proxy, host)
            dispatch(workspaces, CALIBRATION, direct.port)
            assert all(r.marks == [m] and not r.task.done() for r, m in zip(receivers, CALIBRATION))
            report("calibrated=1/1/1")
            dispatch(workspaces, REQUESTS, direct.port)
            audit_queries(workspaces)
    # Stop producers, drain and join every listener before interpreting zeros.
    counts = verify([r.marks for r in receivers])
    report(f"delivery={counts}")
    print("verified", flush=True)


if __name__ == "__main__":
    main()
