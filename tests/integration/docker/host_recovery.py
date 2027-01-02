"""T12 offline D-218 / D-221 / D-222. Run only under the private Rust harness."""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_channel import PROCESS_ARGUMENTS, dual_stack, fixture_root, report
from aisc.adapters.docker_ import RealDockerExecutor
from aisc.application.runtime import (
    HostRuntimeAuthority, reauthorize_host_runtime, remove_runtime, start_runtime,
)


BUSINESS = """
import os, socket, sys
assert not os.path.exists('/var/run/docker.sock')
for name in list(os.environ):
    if name.lower().endswith('_proxy'):
        del os.environ[name]
mark = sys.argv[1].encode()
try:
    with socket.create_connection(('192.0.2.2', 8080), timeout=4) as conn:
        conn.sendall(mark)
        reply = conn.makefile('rb').read(4)
except OSError:
    if mark != b'lost':
        raise
    reply = b''
if mark != b'lost':
    assert reply == b'pass'
else:
    assert not reply
    # The host mapping is excluded from TUN. A connection to the independently
    # observed loopback test port must also fail under default-deny.
    host = next(cols[0] for line in open('/etc/hosts')
                if 'host.docker.internal' in (cols := line.split())[1:] and ':' not in cols[0])
    try:
        with socket.create_connection((host, int(sys.argv[2])), timeout=2):
            raise AssertionError()
    except OSError:
        pass
"""


def read():
    line = sys.stdin.buffer.readline(2048)
    if not line.endswith(b"\n"):
        raise EOFError("host stopped")
    return line.decode("ascii").strip()


def run(root, scenario, *, lifecycle=None, launch=None):
    os.environ.update(AISC_DATA_ROOT=str(root / "data"), XDG_CONFIG_HOME=str(root / "cfg"),
                      APPDATA=str(root / "cfg"))
    engine = RealDockerExecutor()
    ws = root / "workspace"
    ws.mkdir()
    if lifecycle is None:
        registry = root / "registry"
    else:
        from aisc.application.data_root import workspace_state_dir
        registry = workspace_state_dir(ws)
    rid = str(uuid.uuid4())
    identities = []
    keys = []

    def authorize(identity):
        if identities:
            assert identities[0] == identity
        identities.append(identity)
        print(json.dumps(identity), flush=True)
        raw = read()
        grant = json.loads(raw)
        assert grant["key"] not in keys and grant["resolver"] == "192.0.2.53"
        keys.append(grant["key"])
        result = engine.run_captured(
            ["exec", "-i", identity["container_id"], "/usr/local/bin/aisc-workspace-forward", "authorize"],
            input_text=raw + "\n", timeout=30,
        )
        if result.exit_code:
            report("delivery_exec_failed=true")
            logs = engine.run_captured(["logs", identity["container_id"]], timeout=4)
            for stage in ("guard", "grant", "gateway", "core", "loopback", "resolver"):
                if "AISC workspace forwarding blocked at " + stage in logs.stderr:
                    report("blocked=" + stage)
            return False
        return True

    # The host explicitly revokes this exact identity before 'stop'. On driver
    # failure EOF drops the Rust grant and removal still cleans the fixture.
    authority = HostRuntimeAuthority(authorize, lambda identity: identity == identities[0])
    if launch is None:
        current = start_runtime(rid, str(ws), os.environ["AISC_TEST_IMAGE"], "host_proxy", "temporary",
                                "workbench", engine, registry, mount_docker_sock=False,
                                _host_authority=authority)
    else:
        current = launch(ws, rid, engine, authority)
    cid = current.container_id

    def audit():
        for argv in (["inspect", cid], ["logs", cid],
                     ["exec", "--user", "0", cid, "/usr/bin/python3", "-I", "-B", "-c", PROCESS_ARGUMENTS]):
            out = engine.run_captured(argv, timeout=8)
            assert not out.exit_code and all(key not in out.stdout + out.stderr for key in keys)
            if argv[0] == "inspect":
                data, = json.loads(out.stdout)
                assert data["Id"] == cid and data["State"]["Running"]
                assert all(m["Destination"] != "/var/run/docker.sock" for m in data["Mounts"])

    def business(mark, *args):
        out = engine.run_captured(["exec", cid, "/usr/bin/python3", "-I", "-c", BUSINESS, mark, *args],
                                  timeout=12)
        if out.exit_code:
            report("request_check_failed=" + mark)
            raise RuntimeError("business check failed")
        if mark != "lost":
            dual_stack(engine, cid)

    try:
        assert current.ready and current.config["network"] == "host_proxy"
        audit()
        with subprocess.Popen(["docker", "exec", "-i", cid, "/bin/sh"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as terminal:
            def ping():
                terminal.stdin.write(b'echo "$$:$marker"\n')
                terminal.stdin.flush()
                reply = terminal.stdout.readline()
                assert reply.strip().endswith(b":live")
                return reply

            terminal.stdin.write(b"marker=live\n")
            original = ping()
            if lifecycle is not None:
                lifecycle(engine, registry, authority, audit, business, ping, original, identities, keys)
                terminal.stdin.close()
                assert terminal.wait(timeout=8) == 0
                report("same_shell=true private_delivery=true")
                return
            business("test")
            print("ready", flush=True)
            op, port = read().split()
            assert op == "blocked" and port.isdigit()
            business("lost", port)
            assert ping() == original
            report("blocked_request=true direct_refused=true terminal_live=true")
            print("blocked", flush=True)
            for attempt in range(1, 7):
                assert read() == "renew"
                deny = scenario == "rotation" and attempt <= 5
                identity = dict(identities[0], workspace_key="c" * 64) if deny else identities[0]
                ok = reauthorize_host_runtime(identity, engine, registry, authority, mount_docker_sock=False)
                if deny:
                    assert not ok and len(keys) == 1
                    report("identity_refused=" + str(attempt))
                    print("denied", flush=True)
                    continue
                assert ok and len(keys) == 2
                report("same_container=true key_rotated=true")
                print("renewed", flush=True)
                break
            assert read() == "fresh"
            audit()
            assert ping() == original
            business("next")
            print("fresh", flush=True)
            assert read() == "stop"
            terminal.stdin.close()
            assert terminal.wait(timeout=8) == 0
            report("same_shell=true private_delivery=true")
    finally:
        removed = remove_runtime(rid, engine, registry, force=True, _host_authority=authority)
        assert removed.state == "not_found"
        check = engine.run_captured(["ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + rid], timeout=8)
        assert check.exit_code == 0 and not check.stdout.strip()
        report("container_removed=true")


if __name__ == "__main__":
    scenario = os.getenv("AISC_TEST_RECOVERY")
    if (os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001" or not sys.flags.isolated
            or scenario not in ("rotation", "port", "core")):
        raise SystemExit(2)
    with fixture_root("t12-") as root:
        run(root, scenario)
