"""D-22: exercise the checkout's CLI against an isolated Docker runtime."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

from aisc.adapters.docker_sdk_backed import default_executor
from aisc.application.data_root import DataRootResolver, workspace_state_dir
from aisc.application.runtime import restart_runtime
from aisc.domain.models import CliError


def test_restart_applies_socket_policy(monkeypatch):
    # Leave room for workspace hashes and lock names on Windows.
    base = tempfile.mkdtemp()
    try:
        _exercise_restart(Path(base), monkeypatch)
    finally:
        shutil.rmtree(("\\\\?\\" if os.name == "nt" else "") + base)


def _exercise_restart(tmp_path, monkeypatch, installed=None):
    def docker(*args, check=True):
        return subprocess.run(["docker", *args], check=check, timeout=45,
                              capture_output=True, text=True)

    if docker("image", "inspect", "super-claude:latest", check=False).returncode:
        pytest.skip("requires super-claude:latest")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[3] / "src"))
    monkeypatch.setenv("AISC_DATA_ROOT", str(tmp_path / "data"))
    for key in ("XDG_CONFIG_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path / "profile"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = DataRootResolver().resolve(workspace).workspace_dir
    state.mkdir(parents=True, exist_ok=True)
    rid = str(uuid.uuid4())

    command = [str(installed)] if installed else [sys.executable, "-m", "aisc"]

    def cli(*args):
        result = subprocess.run(
            [*command, *args, "--workspace", str(workspace),
             "--format", "json"], capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stdout + result.stderr
        if args[:2] == ("runtime", "restart"):
            assert ("writable layer" in result.stderr) == (enabled != last_enabled)
        return json.loads(result.stdout)["data"]

    previous = None
    rollback_checked = False
    try:
        for enabled in (True, False, False, True, True):
            (state / "config.json").write_text(json.dumps({
                "schema_version": 1, "defaults": {"mount_docker_sock": enabled},
            }), encoding="utf-8")
            cfg = cli("config", "effective")
            assert cfg["effective"]["defaults"]["mount_docker_sock"] is enabled
            assert cfg["provenance"]["defaults.mount_docker_sock"] == "workspace"
            if previous:
                cli("runtime", "stop", "--runtime-id", rid)
                report = cli("runtime", "preflight", "--runtime-id", rid, "--network", "direct")
                assert report["recommended_action"] == "restart"
                assert report["matching_runtime_id"] == rid
                stopped = cli("runtime", "inspect", "--runtime-id", rid)
                assert stopped.get("socket_rebuild_required", False) == (enabled != last_enabled)
                if installed is None and not rollback_checked:
                    # Force a readiness failure after real docker run, before registration.
                    with pytest.raises(CliError) as error:
                        restart_runtime(rid, default_executor(), workspace_state_dir(workspace),
                                        ready_timeout=0, workspace=str(workspace))
                    assert "did not become ready" in error.value.message
                    restored = json.loads(docker("inspect", stopped["container_name"]).stdout)[0]
                    assert restored["Id"] == previous
                    assert restored["State"]["Status"] == "exited"
                    assert cli("runtime", "inspect", "--runtime-id", rid)["container_id"] == previous
                    print("rollback", previous[:12], "exited")
                    rollback_checked = True
                snap = cli("runtime", "restart", "--runtime-id", rid)
            else:
                snap = cli("runtime", "start", "--runtime-id", rid, "--network", "direct",
                           "--max-cpus", "1.5", "--max-memory", "2g")
                (state / "claude" / "marker").write_text("persistent")
            cid = snap["container_id"]
            assert snap["state"] == "running"
            info = json.loads(docker("inspect", cid).stdout)[0]
            mounted = any(m["Destination"] == "/var/run/docker.sock" for m in info["Mounts"])
            socket = docker("exec", cid, "test", "-S", "/var/run/docker.sock", check=False)
            ps = docker("exec", cid, "docker", "ps", "-q", check=False)
            print(enabled, cid[:12], mounted, socket.returncode, ps.returncode)
            assert mounted is enabled
            assert socket.returncode == ps.returncode == (0 if enabled else 1)
            assert info["HostConfig"]["NanoCpus"] == 1500000000
            assert info["HostConfig"]["Memory"] == 2 * 1024**3
            assert docker("exec", cid, "cat", "/root/.claude/marker").stdout == "persistent"
            if previous:
                assert (cid == previous) == (enabled == last_enabled)
            previous, last_enabled = cid, enabled
    finally:
        for cid in docker("ps", "-aq", "--filter", f"label=io.aisc.runtime-id={rid}").stdout.split():
            docker("rm", "-f", cid)
