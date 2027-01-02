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
assert mode in ("test", "next", "boot")
out = engine.run_captured(["exec", cid, "/usr/bin/python3", "-I", "-c", BUSINESS, mode], timeout=12)
assert not out.exit_code
dual_stack(engine, cid)
print("observed", flush=True)
assert sys.stdin.readline().strip() == "done"
