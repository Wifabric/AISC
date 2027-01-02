"""D-213. A Workbench owner label is not a forwarding authorization."""

import json
import os
import subprocess
import sys


def runtime(tmp_path, operation, *args):
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    result = subprocess.run(
        [sys.executable, "-m", "aisc", "runtime", operation,
         "--runtime-id", "550e8400-e29b-41d4-a716-446655440000",
         "--workspace", str(workspace), "--format", "json", *args],
        capture_output=True, encoding="utf-8", timeout=30,
        env={**os.environ, "AISC_DATA_ROOT": str(tmp_path.resolve() / "data"),
             "XDG_CONFIG_HOME": str(tmp_path / "config")},
    )
    return json.loads(result.stdout)


def test_host_proxy_preflight_preserves_selection_and_blocks_without_grant(tmp_path):
    envelope = runtime(tmp_path, "preflight", "--network=host_proxy")
    assert envelope["meta"]["exit_code"] == 0, envelope["errors"]
    report = envelope["data"]
    assert report["spec"]["network"] == "host_proxy"
    assert report["can_start"] is False
    network = next(c for c in report["checks"] if c["id"] == "network")
    assert network["status"] == "fail"
    assert network["error_code"] == "AISC_ERR_NETWORK_INVALID"
    assert "authorization" in network["detail"]


def test_start_requires_local_authorization_even_with_workbench_owner(tmp_path):
    for flags, reason in [([], "authorization"), (["--machine", "test-remote"], "local workspace")]:
        envelope = runtime(tmp_path, "start", "--network", "host_proxy",
                           "--owner", "workbench", *flags)
        assert envelope["meta"]["exit_code"] != 0
        assert envelope["errors"][0]["code"] == "AISC_ERR_NETWORK_INVALID"
        assert reason in envelope["errors"][0]["message"]
