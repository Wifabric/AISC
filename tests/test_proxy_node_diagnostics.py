from types import SimpleNamespace
from unittest.mock import patch

import pytest

from aisc.cli.commands.network import cmd_proxy_nodes
from aisc.domain.models import CliError, ProcessResult


@pytest.mark.parametrize(("probe_exit", "expected"), [
    (10, "AISC_ERR_PROXY_IMAGE"),
    (11, "AISC_ERR_PROXY_CONFIG"),
    (12, "AISC_ERR_PROXY_SOCKET"),
    (0, "AISC_ERR_NETWORK_PROXY_CONTROL"),
])
def test_failed_node_query_reports_the_running_containers_state(tmp_path, probe_exit, expected):
    args = SimpleNamespace(workspace=tmp_path, runtime_id="test", action="list", group="", node="")
    with patch("aisc.adapters.docker_.RealDockerExecutor") as docker, \
         patch("aisc.application.runtime.resolve_running_container", return_value="test-runtime"), \
         patch("aisc.application.data_root.workspace_state_dir", return_value=tmp_path):
        executor = docker.return_value
        executor.run_captured.side_effect = [ProcessResult(exit_code=1), ProcessResult(exit_code=probe_exit)]
        with pytest.raises(CliError) as error:
            cmd_proxy_nodes(args)
        assert error.value.error_code == expected
        assert executor.run_captured.call_args.args[0][:2] == ["exec", "test-runtime"]


# --- b22a: outbound mode + TUN through mihomo /configs ---------------------

import importlib.util
import json
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_loader = SourceFileLoader("aisc_proxy_nodes_helper", str(ROOT / "container" / "aisc-proxy-nodes"))
_spec = importlib.util.spec_from_loader("aisc_proxy_nodes_helper", _loader)
assert _spec and _spec.loader
helper = importlib.util.module_from_spec(_spec)
_loader.exec_module(helper)


def _configs(payload):
    return json.dumps(payload).encode()


def test_container_mode_get_reads_configs_mode():
    with patch.object(helper.subprocess, "check_output",
                      return_value=_configs({"mode": "rule"})) as run:
        assert helper.main("mode") == {"mode": "rule"}
    argv = run.call_args.args[0]
    assert argv[-1] == "http://localhost/configs"
    assert "--request" not in argv  # GET


def test_container_mode_set_patches_configs_with_mode():
    with patch.object(helper.subprocess, "check_output", return_value=b"") as run:
        assert helper.main("mode", "", "", "global") == {"mode": "global"}
    argv = run.call_args.args[0]
    assert argv[-1] == "http://localhost/configs"
    assert argv[argv.index("--request") + 1] == "PATCH"
    assert json.loads(argv[argv.index("--data-binary") + 1]) == {"mode": "global"}


def test_container_mode_rejects_unknown_value():
    with patch.object(helper.subprocess, "check_output") as run:
        with pytest.raises(ValueError):
            helper.main("mode", "", "", "turbo")
    run.assert_not_called()


def test_container_tun_get_reads_configs_tun_enable():
    with patch.object(helper.subprocess, "check_output",
                      return_value=_configs({"tun": {"enable": True}})):
        assert helper.main("tun") == {"tun": True}


def test_container_tun_set_patches_configs_with_nested_enable():
    with patch.object(helper.subprocess, "check_output", return_value=b"") as run:
        assert helper.main("tun", "", "", "false") == {"tun": False}
    argv = run.call_args.args[0]
    assert argv[-1] == "http://localhost/configs"
    assert argv[argv.index("--request") + 1] == "PATCH"
    assert json.loads(argv[argv.index("--data-binary") + 1]) == {"tun": {"enable": False}}


def test_container_tun_rejects_unknown_value():
    with patch.object(helper.subprocess, "check_output") as run:
        with pytest.raises(ValueError):
            helper.main("tun", "", "", "maybe")
    run.assert_not_called()


def test_mode_and_tun_values_reach_the_container_helper(tmp_path):
    args = SimpleNamespace(workspace=tmp_path, runtime_id="test", action="tun",
                           group="", node="", value="false")
    with patch("aisc.adapters.docker_.RealDockerExecutor") as docker, \
         patch("aisc.application.runtime.resolve_running_container", return_value="test-runtime"), \
         patch("aisc.application.data_root.workspace_state_dir", return_value=tmp_path):
        executor = docker.return_value
        executor.run_captured.return_value = ProcessResult(exit_code=0, stdout='{"tun": false}')
        assert cmd_proxy_nodes(args) == {"tun": False}
        assert executor.run_captured.call_args.args[0] == [
            "exec", "test-runtime", "aisc-proxy-nodes", "tun", "", "", "false"]


def test_parser_accepts_mode_tun_and_value():
    from aisc.cli.main import _build_parser

    mode = _build_parser().parse_args(
        ["network", "nodes", "mode", "--workspace", "/ws", "--runtime-id", "r"])
    assert mode.action == "mode"
    assert mode.value == ""
    tun = _build_parser().parse_args(
        ["network", "nodes", "tun", "--workspace", "/ws", "--runtime-id", "r", "--value", "false"])
    assert tun.action == "tun"
    assert tun.value == "false"
