from types import SimpleNamespace
from unittest.mock import patch

import pytest

from aisc.cli.commands.network import cmd_proxy_nodes
from aisc.domain.models import CliError, ProcessResult


@pytest.mark.parametrize("mode", ["direct", "host_proxy", "proxy"])
def test_nodes_require_a_matching_container_proxy_before_exec(tmp_path, mode):
    from aisc.adapters.container_registry import register
    from aisc.application.runtime import container_name_for
    from tests.test_runtime_lifecycle import RuntimeFakeExecutor, RID_A

    args = SimpleNamespace(workspace=tmp_path, runtime_id=RID_A, action="list", group="", node="", value="")
    name = container_name_for(RID_A)
    registry = tmp_path / "registry"
    register(registry, name, {
        "workspace": str(tmp_path.resolve()), "runtime_id": RID_A, "network": mode,
        "container_id": "cid-original", "workspace_key": "key", "owner": "workbench",
    }, set_default=False)
    ex = RuntimeFakeExecutor()
    ex.containers[name] = {
        "container_id": "cid-original", "state": "running", "runtime_id": RID_A,
        "owner": "workbench", "workspace_key": "key",
    }
    with patch("aisc.adapters.docker_.RealDockerExecutor", return_value=ex), \
         patch("aisc.application.data_root.workspace_state_dir", return_value=registry), \
         patch.object(ex, "run_captured", return_value=ProcessResult(exit_code=0, stdout='{"groups":{}}')) as run:
        if mode == "proxy":
            assert cmd_proxy_nodes(args) == {"groups": {}}
            assert run.call_args.args[0][:2] == ["exec", "cid-original"]
            run.reset_mock()
            args.action = "select"
            ex.containers[name]["workspace_key"] = "other"
            with pytest.raises(CliError):
                cmd_proxy_nodes(args)
            run.assert_not_called()
            ex.containers[name]["workspace_key"] = "key"
            ex.containers[name]["container_id"] = "cid-replacement"
        with pytest.raises(CliError):
            cmd_proxy_nodes(args)
        run.assert_not_called()


@pytest.mark.parametrize(("probe_exit", "expected"), [
    (10, "AISC_ERR_PROXY_IMAGE"),
    (11, "AISC_ERR_PROXY_CONFIG"),
    (12, "AISC_ERR_PROXY_SOCKET"),
    (0, "AISC_ERR_NETWORK_PROXY_CONTROL"),
])
def test_failed_node_query_reports_the_running_containers_state(tmp_path, probe_exit, expected):
    args = SimpleNamespace(workspace=tmp_path, runtime_id="test", action="list", group="", node="", value="")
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


# --- b22c: delay-all measures every node in one group ----------------------

_DELAY_SUFFIX = "/delay?timeout=5000&url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204"


def _group_proxies(nodes):
    return json.dumps({"proxies": {
        "Selector": {"type": "Selector", "now": nodes[0], "all": list(nodes)},
    }}).encode()


def test_container_delay_all_tests_every_node_and_returns_delays():
    responses = [
        _group_proxies(["HK-01", "JP-02", "US-03"]),
        _configs({"delay": 100}),
        _configs({"delay": 200}),
        _configs({"delay": 300}),
    ]
    with patch.object(helper.subprocess, "check_output", side_effect=responses) as run:
        assert helper.main("delay-all", "Selector") == {
            "group": "Selector",
            "delays": {"HK-01": 100, "JP-02": 200, "US-03": 300},
        }
    urls = [call.args[0][-1] for call in run.call_args_list[1:]]
    assert urls == [
        "http://localhost/proxies/HK-01" + _DELAY_SUFFIX,
        "http://localhost/proxies/JP-02" + _DELAY_SUFFIX,
        "http://localhost/proxies/US-03" + _DELAY_SUFFIX,
    ]


def test_container_delay_all_records_null_per_failed_node_without_aborting():
    def fake(argv):
        url = argv[-1]
        if url == "http://localhost/proxies":
            return _group_proxies(["HK-01", "JP-02", "US-03"])
        if "/JP-02/" in url:
            raise helper.subprocess.CalledProcessError(1, argv)
        if "/US-03/" in url:
            return _configs({"message": "timeout"})  # no delay field
        return _configs({"delay": 42})

    with patch.object(helper.subprocess, "check_output", side_effect=fake) as run:
        assert helper.main("delay-all", "Selector") == {
            "group": "Selector",
            "delays": {"HK-01": 42, "JP-02": None, "US-03": None},
        }
    # Every node is still attempted after the first failure.
    assert run.call_count == 4


def test_container_delay_all_rejects_unknown_group():
    with patch.object(helper.subprocess, "check_output",
                      return_value=_group_proxies(["HK-01"])) as run:
        with pytest.raises(ValueError):
            helper.main("delay-all", "Missing")
    assert run.call_count == 1


def test_delay_all_action_reaches_the_container_helper(tmp_path):
    args = SimpleNamespace(workspace=tmp_path, runtime_id="test", action="delay-all",
                           group="Selector", node="", value="")
    with patch("aisc.adapters.docker_.RealDockerExecutor") as docker, \
         patch("aisc.application.runtime.resolve_running_container", return_value="test-runtime"), \
         patch("aisc.application.data_root.workspace_state_dir", return_value=tmp_path):
        executor = docker.return_value
        executor.run_captured.return_value = ProcessResult(
            exit_code=0, stdout='{"group": "Selector", "delays": {"HK-01": 100}}')
        assert cmd_proxy_nodes(args) == {
            "group": "Selector", "delays": {"HK-01": 100}}
        assert executor.run_captured.call_args.args[0] == [
            "exec", "test-runtime", "aisc-proxy-nodes", "delay-all", "Selector", "", ""]


def test_parser_accepts_delay_all():
    from aisc.cli.main import _build_parser

    parsed = _build_parser().parse_args([
        "network", "nodes", "delay-all", "--workspace", "/ws", "--runtime-id", "r",
        "--group", "Selector"])
    assert parsed.action == "delay-all"
    assert parsed.group == "Selector"


# --- b22b: system proxy (container http_proxy toggle) ----------------------
# The toggle is container state only (Q1=A): a small state file read by the
# session wrapper when it builds env for NEW claude/codex sessions. It must not
# call mihomo's control API — the mixed-port listener is a config concern.

def test_container_system_proxy_defaults_off_when_state_is_missing(tmp_path):
    state = tmp_path / "system-proxy"
    with patch.object(helper, "SYSTEM_PROXY_STATE", str(state)), \
         patch.object(helper.subprocess, "check_output") as run:
        assert helper.main("system-proxy") == {"system_proxy": False}
    run.assert_not_called()
    assert not state.exists()


@pytest.mark.parametrize(("content", "expected"), [
    ("on\n", True),
    ("off\n", False),
    ("garbage\n", False),
])
def test_container_system_proxy_get_reads_state_file(tmp_path, content, expected):
    state = tmp_path / "system-proxy"
    state.write_text(content)
    with patch.object(helper, "SYSTEM_PROXY_STATE", str(state)), \
         patch.object(helper.subprocess, "check_output") as run:
        assert helper.main("system-proxy") == {"system_proxy": expected}
    run.assert_not_called()


def test_container_system_proxy_set_writes_state_without_touching_mihomo(tmp_path):
    state = tmp_path / "nested" / "system-proxy"
    with patch.object(helper, "SYSTEM_PROXY_STATE", str(state)), \
         patch.object(helper.subprocess, "check_output") as run:
        assert helper.main("system-proxy", "", "", "true") == {"system_proxy": True}
        assert state.read_text() == "on\n"
        assert helper.main("system-proxy", "", "", "off") == {"system_proxy": False}
        assert state.read_text() == "off\n"
    run.assert_not_called()


def test_container_system_proxy_rejects_unknown_value(tmp_path):
    state = tmp_path / "system-proxy"
    with patch.object(helper, "SYSTEM_PROXY_STATE", str(state)), \
         patch.object(helper.subprocess, "check_output") as run:
        with pytest.raises(ValueError):
            helper.main("system-proxy", "", "", "maybe")
    run.assert_not_called()
    assert not state.exists()


def test_system_proxy_action_reaches_the_container_helper(tmp_path):
    args = SimpleNamespace(workspace=tmp_path, runtime_id="test", action="system-proxy",
                           group="", node="", value="true")
    with patch("aisc.adapters.docker_.RealDockerExecutor") as docker, \
         patch("aisc.application.runtime.resolve_running_container", return_value="test-runtime"), \
         patch("aisc.application.data_root.workspace_state_dir", return_value=tmp_path):
        executor = docker.return_value
        executor.run_captured.return_value = ProcessResult(
            exit_code=0, stdout='{"system_proxy": true}')
        assert cmd_proxy_nodes(args) == {"system_proxy": True}
        assert executor.run_captured.call_args.args[0] == [
            "exec", "test-runtime", "aisc-proxy-nodes", "system-proxy", "", "", "true"]


def test_parser_accepts_system_proxy():
    from aisc.cli.main import _build_parser

    parsed = _build_parser().parse_args([
        "network", "nodes", "system-proxy", "--workspace", "/ws",
        "--runtime-id", "r", "--value", "true"])
    assert parsed.action == "system-proxy"
    assert parsed.value == "true"


def test_mihomo_config_forces_http_mixed_port(tmp_path):
    """mihomo must listen on an HTTP proxy port for the injected http_proxy."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is required to build the mihomo config")

    src = tmp_path / "in.yaml"
    # A user-supplied mixed-port must be replaced by the canonical one the
    # container env points at; no duplicate top-level key may remain.
    src.write_text(
        "mixed-port: 9999\n"
        "proxies:\n"
        "  - name: node-a\n"
        "    type: ss\n"
        "    server: 192.0.2.1\n"
        "    port: 443\n"
        "    cipher: aes-128-gcm\n"
        "    password: secret\n"
    )
    dst = tmp_path / "out.yaml"
    subprocess.run(
        [node, str(ROOT / "container" / "mihomo-build-config.js"), str(src), str(dst)],
        check=True, capture_output=True, text=True,
    )
    text = dst.read_text()
    assert text.count("mixed-port:") == 1
    assert "mixed-port: 7890" in text
    # D-25 (b35): opening the proxy defaults TUN on — the build config forces
    # enable: true even when the user's subscription supplied another value.
    assert "tun:\n  enable: true" in text


# --- b35 (D-25): mixed-port connectivity probe -----------------------------

def test_container_probe_hits_the_mixed_port_through_the_proxy():
    with patch.object(helper.subprocess, "check_output", return_value="204") as run:
        assert helper.main("probe") == {
            "connected": True, "status": 204, "target": helper.PROBE_URL}
    argv = run.call_args.args[0]
    assert "http://127.0.0.1:7890" in argv
    assert argv[argv.index("--proxy") + 1] == "http://127.0.0.1:7890"
    assert argv[-1] == helper.PROBE_URL


def test_container_probe_reports_disconnected_when_the_mixed_port_is_dead():
    with patch.object(
        helper.subprocess, "check_output",
        side_effect=helper.subprocess.CalledProcessError(28, ["curl"]),
    ):
        assert helper.main("probe") == {
            "connected": False, "target": helper.PROBE_URL}


def test_container_probe_reports_disconnected_when_curl_is_missing():
    with patch.object(helper.subprocess, "check_output", side_effect=FileNotFoundError):
        assert helper.main("probe")["connected"] is False


def test_probe_action_reaches_the_container_helper(tmp_path):
    args = SimpleNamespace(workspace=tmp_path, runtime_id="test", action="probe",
                           group="", node="", value="")
    with patch("aisc.adapters.docker_.RealDockerExecutor") as docker, \
         patch("aisc.application.runtime.resolve_running_container", return_value="test-runtime"), \
         patch("aisc.application.data_root.workspace_state_dir", return_value=tmp_path):
        executor = docker.return_value
        executor.run_captured.return_value = ProcessResult(
            exit_code=0, stdout='{"connected": false, "target": "x"}')
        assert cmd_proxy_nodes(args) == {"connected": False, "target": "x"}
        assert executor.run_captured.call_args.args[0] == [
            "exec", "test-runtime", "aisc-proxy-nodes", "probe", "", "", ""]


def test_parser_accepts_probe():
    from aisc.cli.main import _build_parser

    parsed = _build_parser().parse_args(
        ["network", "nodes", "probe", "--workspace", "/ws", "--runtime-id", "r"])
    assert parsed.action == "probe"
