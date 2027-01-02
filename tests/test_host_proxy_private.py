"""D-223. Exercise the single-use child with synthetic pipes, no daemon."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest

from tests.test_runtime_lifecycle import HostEngine, RID_A


def opening():
    return {"type": "bind", "id": str(uuid.uuid4()), "serve_protocol": 4}


def lines(*items):
    return "".join(json.dumps(item) + "\n" for item in items).encode()


def test_only_the_bound_private_child_offers_the_capability_and_rejects_interactive_input(tmp_path):
    env = {**os.environ, "AISC_DATA_ROOT": str(tmp_path / "data"),
           "APPDATA": str(tmp_path / "cfg"), "XDG_CONFIG_HOME": str(tmp_path / "cfg")}

    def child(*frames):
        return subprocess.run(
            [sys.executable, "-m", "aisc", "serve", "--stdio", "--workspace-owner"],
            input=lines(*frames), capture_output=True, env=env, timeout=20,
        )

    bind = opening()
    for bad in ({"type": "pty.input"}, dict(bind, serve_protocol=3)):
        refused = child(bad)
        assert refused.returncode != 0 and not refused.stdout
    for request in ({"op": "session.open"}, {"op": "cli", "args": {"stdin": "synthetic",
                     "argv": ["runtime", "start", "--network", "host_proxy"]}},
                     {"op": "cli", "args": {"argv": ["runtime", "start", "--machine", "other"]}}):
        rejected = child(bind, dict(request, id=bind["id"]))
        assert rejected.returncode != 0 and b"synthetic" not in rejected.stdout + rejected.stderr
        ready, = map(json.loads, rejected.stdout.splitlines())
        assert ready["type"] == "ready" and ready["id"] == bind["id"]
        assert ready["serve_protocol"] == 4
        assert ready["capabilities"]["hostProxyForwarding"] == "aisc.host-proxy-forwarding/v1"


@pytest.fixture
def owner_workspace(tmp_path, monkeypatch):
    from tempfile import TemporaryDirectory
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    workspace = tmp_path / "ws"
    workspace.mkdir()
    config = workspace / ".aisc"
    config.mkdir()
    (config / "config.json").write_text('{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
    with TemporaryDirectory() as data:
        monkeypatch.setenv("AISC_DATA_ROOT", data)
        yield workspace


def operation(bind, workspace, action):
    argv = ["runtime", action, "--runtime-id", RID_A, "--workspace", str(workspace),
            "--network", "host_proxy", "--image", "test:local", "--scope", "temporary", "--format", "json"]
    return {"id": bind["id"], "op": "cli", "args": {"argv": argv}}


def test_private_launch_rejects_endpoint_in_argv(owner_workspace):
    from aisc.cli.commands.workspace_owner import serve_owner

    engine = HostEngine()
    bind = opening()
    request = operation(bind, owner_workspace, "start")
    request["args"]["argv"].extend(["--host-mcp-url", "http://untrusted.invalid:1234/mcp?token=marker"])
    out = io.BytesIO()
    assert serve_owner(io.BytesIO(lines(bind, request)), out, executor=engine) != 0
    assert not hasattr(engine, "create_args") and b"marker" not in out.getvalue()


def test_forwarder_limits_control_to_a_validated_local_tcp_port():
    from unittest.mock import patch
    import runpy

    forwarder = runpy.run_path(str(Path(__file__).resolve().parents[1] / "container/aisc-workspace-forward"))
    token = "a" * 32
    valid = {"port": 50927, "token": token}
    host = "192.0.2.42"
    both = f"2001:db8::1 host.docker.internal\n{host} host.docker.internal"
    assert forwarder["docker_gateway"](both) == host
    for invalid in ("::1 host.docker.internal", both + "\n192.0.2.43 host.docker.internal"):
        with pytest.raises(ValueError):
            forwarder["docker_gateway"](invalid)
    with patch("subprocess.run") as run:
        for invalid in (dict(valid, address="untrusted.invalid"), dict(valid, port=True),
                        dict(valid, port=0), dict(valid, port=65536), dict(valid, token=token + "&other")):
            with pytest.raises(ValueError):
                forwarder["host_control"](host, invalid)
        run.assert_not_called()
        assert forwarder["host_control"](host, valid) == f"http://{host}:50927/mcp?token={token}"
        assert len(run.call_args_list) == 2
        assert run.call_args.args[0][3:] == [
            "-A", "AISC_CONTROL", "-d", host, "-p", "tcp", "--dport", "50927", "-j", "ACCEPT"]
        assert forwarder["host_control"](host, None) is None
        assert run.call_args.args[0][3:] == ["-F", "AISC_CONTROL"]


def test_eof_during_grant_rolls_back_and_keeps_command_stdin_empty(owner_workspace):
    from aisc.cli.commands.workspace_owner import serve_owner

    class Isolated(HostEngine):
        def run_captured(self, argv, **kwargs):
            assert sys.stdin.read() == ""
            return super().run_captured(argv, **kwargs)

    engine = Isolated()
    bind = opening()
    output = io.BytesIO()
    request = operation(bind, owner_workspace, "start")
    code = serve_owner(io.BytesIO(lines(bind, request)), output, executor=engine)
    frames = list(map(json.loads, output.getvalue().splitlines()))
    assert frames[1]["type"] == "authorize" and frames[1]["identity"]["runtime_id"] == RID_A
    assert engine.removed and not engine.containers
    assert code or frames[-1]["envelope"]["meta"]["exit_code"] != 0


def test_cancel_after_private_delivery_still_removes_uncommitted_container(owner_workspace):
    from aisc.application.runtime import workspace_key_for
    from aisc.cli.commands.workspace_owner import serve_owner
    from aisc.domain.models import ProcessResult

    class Delivered(HostEngine):
        def run_captured(self, argv, **kwargs):
            if argv[:2] == ["exec", "-i"]:
                assert "synthetic" not in " ".join(argv)
                self.authorized = [json.loads(kwargs["input_text"])]
                return ProcessResult(exit_code=0)
            return super().run_captured(argv, **kwargs)

    engine = Delivered()
    bind = opening()
    output = io.BytesIO()
    request = operation(bind, owner_workspace, "start")
    grant = {"runtime_id": RID_A, "workspace_key": workspace_key_for(str(owner_workspace)), "key": "synthetic"}
    code = serve_owner(io.BytesIO(lines(bind, request, grant)), output, executor=engine)
    assert engine.authorized == [grant] and b"synthetic" not in output.getvalue()
    assert engine.removed and not engine.containers
    assert code or b'"exit_code": 0' not in output.getvalue()


@pytest.mark.parametrize("supported", [True, False])
def test_private_control_requires_forwarder_support_and_stays_on_stdin(owner_workspace, supported):
    from aisc.application.runtime import workspace_key_for
    from aisc.cli.commands.workspace_owner import serve_owner
    from aisc.domain.models import ProcessResult

    token = "a" * 32
    class Peer(HostEngine):
        def run_captured(self, argv, **kwargs):
            assert token not in " ".join(argv)
            if argv[-1] == "supports-control":
                return ProcessResult(stdout="aisc.host-tools/v1" if supported else "", exit_code=0)
            if argv[:2] == ["exec", "-i"]:
                self.authorized = [json.loads(kwargs["input_text"])]
                return ProcessResult(exit_code=0)
            return super().run_captured(argv, **kwargs)

    engine = Peer()
    engine.authorized = []
    bind = opening()
    request = operation(bind, owner_workspace, "start")
    grant = dict(runtime_id=RID_A, workspace_key=workspace_key_for(str(owner_workspace)), key="synthetic",
                 host_tools={"port": 50123, "token": token})
    out = io.BytesIO()
    serve_owner(io.BytesIO(lines(bind, request, grant, dict(type="commit", id=bind["id"]))), out, executor=engine)
    auth = json.loads(out.getvalue().splitlines()[1])
    assert (auth.get("control") == "aisc.host-tools/v1") == supported
    assert engine.authorized == ([grant] if supported else [])
    assert token.encode() not in out.getvalue()


def test_discovery_and_renewal_are_bound_to_exact_local_container(owner_workspace):
    from aisc.cli.commands.workspace_owner import serve_owner
    from aisc.application import runtime
    from aisc.application.data_root import workspace_state_dir

    engine = HostEngine()
    engine.authorized = []
    authority = runtime.HostRuntimeAuthority(lambda i: engine.authorized.append(i) is None, lambda _: True)
    config = owner_workspace / ".aisc"
    (config / "config.json").write_text('{"schema_version":1,"defaults":{"mount_docker_sock":false}}')
    runtime.start_runtime(RID_A, str(owner_workspace), "test:local", "host_proxy", "temporary",
                          "workbench", engine, workspace_state_dir(owner_workspace), mount_docker_sock=False,
                          _host_authority=authority)
    bind = opening()
    out = io.BytesIO()
    discover = {"id": bind["id"], "op": "discover", "args": {}}
    assert serve_owner(io.BytesIO(lines(bind, discover)), out, executor=engine) == 0
    result = json.loads(out.getvalue().splitlines()[-1])
    identity, = engine.authorized
    assert result["envelope"]["data"] == [{"identity": identity, "workspace": str(owner_workspace)}]
    for candidate in (dict(identity, container_id="f" * 64), identity):
        out = io.BytesIO()
        renew = {"id": bind["id"], "op": "renew",
                 "args": {"identity": candidate, "workspace": str(owner_workspace)}}
        serve_owner(io.BytesIO(lines(bind, renew)), out, executor=engine)
        assert (b'"authorize"' in out.getvalue()) == (candidate == identity)

@pytest.mark.parametrize("action", ["stop", "remove", "restart"])
def test_private_lifecycle_rechecks_registry_on_this_connection(owner_workspace, action):
    from aisc.application import runtime
    from aisc.application.data_root import workspace_state_dir
    from aisc.cli.commands.workspace_owner import serve_owner

    engine = HostEngine()
    engine.authorized = [True]
    runtime.start_runtime(RID_A, str(owner_workspace), "test:local", "direct", "temporary",
                          "workbench", engine, workspace_state_dir(owner_workspace), mount_docker_sock=False)
    bind = opening()
    out = io.BytesIO()
    argv = ["runtime", action, "--runtime-id", RID_A, "--workspace", str(owner_workspace)]
    request = {"id": bind["id"], "op": "cli", "args": {"argv": argv}}
    assert serve_owner(io.BytesIO(lines(bind, request)), out, executor=engine) != 0
    assert len(out.getvalue().splitlines()) == 1
    assert not engine.removed
