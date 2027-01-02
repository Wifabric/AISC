"""T09 controlled child of the Rust guest test. No public CLI capability."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import shutil
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
from aisc.adapters.docker_ import RealDockerExecutor
from aisc.application.runtime import HostRuntimeAuthority, remove_runtime, start_runtime
from aisc.domain.models import CliError


def report(message):
    print(message, file=sys.stderr, flush=True)


def verify_denial(root, engine, image, port):
    """Additional synthetic no-credential check, only by explicit selection."""
    workspace = root / "unassociated"
    workspace.mkdir()
    registry = root / "other"
    runtime_id = str(uuid.uuid4())
    result = start_runtime(
        runtime_id, str(workspace), image, "direct", "temporary", "workbench", engine,
        registry_root=registry, mount_docker_sock=False,
    )
    try:
        assert result.ready and result.config["network"] == "direct"
        code = """import os, socket, sys
assert not os.path.exists('/var/run/docker.sock')
with socket.create_connection(('host.docker.internal', int(sys.stdin.readline())), timeout=2) as conn:
    conn.sendall(b'test')
    try:
        assert not conn.recv(4)
    except (ConnectionResetError, TimeoutError):
        pass
"""
        checked = engine.run_captured(
            ["exec", "-i", result.container_id, "/usr/bin/python3", "-I", "-c", code],
            input_text=str(port) + "\n", timeout=8,
        )
        assert checked.exit_code == 0
    finally:
        removed = remove_runtime(runtime_id, engine, registry, force=True)
        assert removed.state == "not_found"
    report("unassociated_no_credentials=true")


# Keep NUL-separated argument bytes in captured memory only. The key never
# appears in this command, its input, Docker metadata, logs or test reports.
PROCESS_ARGUMENTS = """import os, sys
seen = set()
for name in os.listdir('/proc'):
    if not name.isdigit():
        continue
    try:
        with open('/proc/' + name + '/cmdline', 'rb') as args:
            raw = args.read()
    except (FileNotFoundError, ProcessLookupError):
        continue
    seen.add(int(name))
    sys.stdout.buffer.write(raw + b'\\0')
assert 1 in seen and os.getpid() in seen
"""


def run(root):
    os.environ.update(AISC_DATA_ROOT=str(root / "data"), XDG_CONFIG_HOME=str(root / "config"))
    workspace = root / "ws"
    workspace.mkdir()
    registry = root / "registry"
    runtime_id = str(uuid.uuid4())
    engine = RealDockerExecutor()
    image = os.environ["AISC_TEST_IMAGE"]
    ports = []

    def authorize(identity):
        cid = identity["container_id"]
        print(json.dumps(identity), flush=True)
        grant = sys.stdin.buffer.readline(1024).decode("ascii")
        if not grant.endswith("\n"):
            return False
        result = engine.run_captured(
            ["exec", "-i", cid, "/usr/local/bin/aisc-workspace-forward", "authorize"],
            input_text=grant, timeout=30,
        )
        if result.exit_code != 0:
            report("delivery_exec_failed=true")
            logs = engine.run_captured(["logs", cid], timeout=4)
            for stage in ("guard", "grant", "gateway", "core", "loopback", "resolver"):
                if "AISC workspace forwarding blocked at " + stage in logs.stderr:
                    report("blocked=" + stage)
            return False
        # Only the dedicated exec stdin may carry the ephemeral key.
        ports.append(json.loads(grant)["port"])
        key = json.loads(grant)["key"]
        for argv in (["inspect", cid], ["logs", cid],
                     ["exec", "--user", "0", cid, "/usr/bin/python3", "-I", "-B", "-c", PROCESS_ARGUMENTS]):
            observed = engine.run_captured(argv, timeout=8)
            if observed.exit_code:
                report("evidence_unavailable=" + argv[0])
                return False
            if key in observed.stdout or key in observed.stderr:
                report("credential_visible=" + argv[0])
                return False
        report("private_delivery=true")
        return True

    def revoke(identity):
        print(json.dumps(identity), flush=True)
        return sys.stdin.buffer.readline(8) == b"OK\n"

    authority = HostRuntimeAuthority(authorize, revoke)
    try:
        result = start_runtime(
            runtime_id, str(workspace), image, "host_proxy", "temporary", "workbench", engine,
            registry_root=registry, mount_docker_sock=False, _host_authority=authority,
        )
    except CliError as exc:
        report("start_failed=" + str(exc.error_code))
        raise SystemExit(1) from None
    try:
        assert result.ready and result.config["network"] == "host_proxy"
        if os.getenv("AISC_TEST_CHANNEL_DENIAL") == "1":
            verify_denial(root, engine, image, ports[0])
        code = """import socket, os
assert not os.path.exists('/var/run/docker.sock')
assert not os.path.exists('/etc/mihomo/config.yaml')
for name in list(os.environ):
    if name.lower().endswith('_proxy'):
        del os.environ[name]
with socket.create_connection(('192.0.2.2', 8080), timeout=8) as conn:
    conn.sendall(b'test')
    assert conn.makefile("rb").read(4) == b'pass'
"""
        sent = engine.run_captured(
            ["exec", result.container_id, "/usr/bin/python3", "-I", "-c", code], timeout=12
        )
        if sent.exit_code != 0:
            report("business_failed")
            raise SystemExit(1)
        report("transparent_tcp=true")
        if os.getenv("AISC_TEST_CHANNEL_DUAL_STACK") == "1":
            dual_stack(engine, result.container_id)
    finally:
        removed = remove_runtime(runtime_id, engine, registry, force=True, _host_authority=authority)
        assert removed.state == "not_found"
        check = engine.run_captured(
            ["ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + runtime_id], timeout=8
        )
        assert check.exit_code == 0 and not check.stdout.strip()
        report("container_removed=true")


def dual_stack(engine, cid):
    """Run in the same container as the TCP probe. Report only fixed stages."""
    code = """import os, socket
assert not os.path.exists('/var/run/docker.sock')
for name in list(os.environ):
    if name.lower().endswith('_proxy'):
        del os.environ[name]
assert [line.split()[1] for line in open('/etc/resolv.conf')
        if line.startswith('nameserver ')] == ['127.0.0.1']
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as conn:
    conn.settimeout(6)
    conn.sendto(b'echo', ('192.0.2.3', 8080))
    assert conn.recvfrom(512) == (b'pong', ('192.0.2.3', 8080))
print('udp', flush=True)
assert socket.gethostbyname('probe.test.') == '192.0.2.42'
print('dns', flush=True)
with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as conn:
    conn.settimeout(6)
    conn.connect(('2001:db8::2', 8080))
    conn.sendall(b'ipv6')
    assert conn.makefile("rb").read(4) == b'pass'
print('ipv6', flush=True)
"""
    sent = engine.run_captured(
        ["exec", "-e", "RES_OPTIONS=attempts:1 timeout:6", cid, "/usr/bin/python3", "-I", "-c", code],
        timeout=24,
    )
    for stage in ("udp", "dns", "ipv6"):
        if stage not in sent.stdout.splitlines():
            report("delivery_failed=" + stage)
            raise SystemExit(1)
        report("transparent_" + stage + "=true")
    assert sent.exit_code == 0


@contextmanager
def fixture_root(prefix):
    if not prefix.isascii() or not prefix.rstrip("-").isalnum():
        raise ValueError("invalid fixture prefix")
    # Docker Desktop must be able to traverse the mount source. Use a fresh
    # child of the isolated guest test root and inherit its normal permissions.
    base = Path(os.environ["AISC_TEST_ROOT"]).resolve(strict=True)
    if base != Path(__file__).resolve().parents[3]:
        raise SystemExit(2)
    fixture = base / (prefix + uuid.uuid4().hex)
    fixture.mkdir()
    try:
        yield fixture
    finally:
        if fixture.resolve(strict=True) != fixture or fixture.parent != base:
            raise RuntimeError("unexpected fixture path")
        shutil.rmtree(fixture)
        report("fixture_removed=true")


if __name__ == "__main__":
    if os.environ.get("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001" or not sys.flags.isolated:
        raise SystemExit(2)
    with fixture_root("t09-") as root:
        run(root)
