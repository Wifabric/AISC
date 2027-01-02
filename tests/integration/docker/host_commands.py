"""T14 offline D-218. Exercise the CLI command layer with a private T13 test owner."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from host_restart import fixture_root, lifecycle, report, run
from aisc.application.runtime import RuntimeStartResult, resolve_mount_docker_sock
from aisc.cli.commands.runtime import cmd_runtime_preflight, cmd_runtime_start, cmd_runtime_inspect


def launch(ws, rid, engine, authority):
    config = ws / ".aisc"
    config.mkdir()
    (config / "config.json").write_text('{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
    assert resolve_mount_docker_sock(ws) is False
    args = dict(runtime_id=rid, workspace=str(ws), executor=engine)
    choice = dict(**args, image=os.environ["AISC_TEST_IMAGE"], network="host_proxy", scope="temporary")
    unmanaged = cmd_runtime_preflight(**choice)
    assert not unmanaged["can_start"]
    assert any(c["id"] == "network" and c["status"] == "fail" for c in unmanaged["checks"])
    preflight = cmd_runtime_preflight(**choice, _host_authority=authority)
    assert preflight["spec"]["network"] == "host_proxy" and preflight["can_start"]
    report("unmanaged_denied=true managed_preflight=true")
    return RuntimeStartResult(**cmd_runtime_start(**choice, _host_authority=authority))


def commands(engine, registry, authority, audit, business, ping, original, identities, keys):
    def readback():
        audit()
        identity = identities[0]
        ws = Path(os.environ["AISC_DATA_ROOT"]).parent / "workspace"
        snapshot = cmd_runtime_inspect(identity["runtime_id"], str(ws), executor=engine)
        assert snapshot["state"] == "running" and not snapshot["stale"]
        assert snapshot["container_id"] == identity["container_id"]
        assert snapshot["config"]["network"] == "host_proxy"
        assert Path(snapshot["config"]["workspace"]) == ws
        report("host_readback=true")
    lifecycle(engine, registry, authority, readback, business, ping, original, identities, keys)


if __name__ == "__main__":
    if os.getenv("AISC_TEST_OFFLINE_GUEST") != "b3-proxy-001" or not sys.flags.isolated:
        raise SystemExit(2)
    with fixture_root("t14-") as root:
        run(root, None, lifecycle=commands, launch=launch)
