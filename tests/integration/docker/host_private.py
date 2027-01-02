"""Isolated guest launcher. Invoke the real CLI entry point or observe test traffic."""
import os
from pathlib import Path
import sys

if os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001" or not sys.flags.isolated:
    raise SystemExit(2)

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
if sys.argv[1] == "serve":
    from aisc.cli.main import main
    from aisc.application.runtime import resolve_mount_docker_sock
    assert resolve_mount_docker_sock(Path.cwd() / "workspace") is False
    main()
    raise SystemExit(2)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_recovery import BUSINESS, RealDockerExecutor, dual_stack
from aisc.cli.commands.runtime import cmd_runtime_inspect

mode, rid, cid, ws = sys.argv[1:]
engine = RealDockerExecutor()
if mode == "clean":
    result = engine.run_captured(["ps", "-aq", "--filter", "label=io.aisc.runtime-id=" + rid], timeout=8)
    assert not result.exit_code and not result.stdout.strip()
    raise SystemExit(0)

snapshot = cmd_runtime_inspect(rid, ws, executor=engine)
assert snapshot["container_id"] == cid and snapshot["state"] == "running" and not snapshot["stale"]
assert snapshot["config"]["network"] == "host_proxy" and Path(snapshot["config"]["workspace"]) == Path(ws)
if mode in ("write", "blocked", "reopen", "restart"):
    # Observe only this synthetic workspace. No token is printed, placed on
    # the command line or passed to the host test process by the container.
    check = """
from pathlib import Path
import http.client, json, socket, sys, urllib.parse
assert not Path("/var/run/docker.sock").exists()
stage, port, denied, rid = sys.argv[1:]
marker = Path("/var/tmp/aisc-layer-check")
if stage == "write":
    marker.write_text(rid)
assert marker.read_text() == rid
if port:
    doc = json.loads(Path("/root/app/.mcp.json").read_text())
    target = urllib.parse.urlsplit(doc["mcpServers"]["aisc-host"]["url"])
    assert target.scheme == "http"
    assert target.port == int(port) and target.path == "/mcp"
    assert target.geturl() in Path("/root/.codex/config.toml").read_text()
    host = next(cols[0] for line in Path("/etc/hosts").read_text().splitlines()
                if "host.docker.internal" in (cols := line.split())[1:] and ":" not in cols[0])
    assert target.hostname == host
    client = http.client.HTTPConnection(target.hostname, target.port, timeout=4)
    client.request("POST", "/mcp?" + target.query, json.dumps(dict(jsonrpc="2.0", id=1, method="ping")))
    res = client.getresponse()
    assert res.status == 200 and json.loads(res.read())["result"] == {}
    client.close()
    try:
        with socket.create_connection((host, int(denied)), timeout=2):
            raise AssertionError()
    except OSError:
        pass
"""
    control = os.getenv("AISC_TEST_CONTROL_PORT", "")
    denied = os.getenv("AISC_TEST_DENIED_PORT", "")
    if control:
        import json
        import urllib.parse
        import http.client
        local = http.client.HTTPConnection("127.0.0.1", int(control), timeout=4)
        local.request("POST", "/mcp", "{}")
        assert local.getresponse().status == 401
        local.close()
        print("loopback_auth_required=true", file=sys.stderr)
        url = json.loads((Path(ws) / ".mcp.json").read_text())["mcpServers"]["aisc-host"]["url"]
        token, = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["token"]
        assert len(token) == 32
        for command in ("inspect", "logs"):
            audit = engine.run_captured([command, cid], timeout=8)
            assert not audit.exit_code and token not in audit.stdout + audit.stderr
    result = engine.run_captured(["exec", cid, "/usr/bin/python3", "-I", "-c", check,
                                  mode, control, denied, rid], timeout=12)
    if result.exit_code:
        import re
        trace = result.stderr
        line = re.findall(r'File "<string>", line ([0-9]{1,3})\b', trace)
        kind = re.findall(r'^(AssertionError|ValueError|FileNotFoundError|KeyError|ConnectionRefusedError|PermissionError|TimeoutError|ConnectionResetError|OSError|socket.gaierror|json.decoder.JSONDecodeError|http.client.RemoteDisconnected)[:\s]', trace + "\n", re.MULTILINE)
        raise SystemExit(f"synthetic check line={line[-1] if line else 0} kind={kind[-1] if kind else 'other'}")
    raise SystemExit(0)
assert mode in ("test", "next", "boot", "same")
out = engine.run_captured(["exec", cid, "/usr/bin/python3", "-I", "-c", BUSINESS, mode], timeout=12)
assert not out.exit_code
dual_stack(engine, cid)
print("observed", flush=True)
assert sys.stdin.readline().strip() == "done"
