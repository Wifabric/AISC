"""Acceptance contracts without a Windows installation or Docker daemon."""
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest

HERE = Path(__file__).resolve().parents[1] / "scripts/acceptance"
spec = importlib.util.spec_from_file_location("preview_acceptance", HERE / "collect_evidence.py")
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)


def test_checksum_binds_installer_name_and_bytes(tmp_path):
    path = tmp_path / "AISC-Workbench-2.2.2-preview.4-setup.exe"
    path.write_bytes(b"fixture")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    checksum = Path(f"{path}.sha256")
    checksum.write_text(f"{digest}  other.exe\n")
    with pytest.raises(ValueError, match="SHA256"):
        acceptance.installer_info(path)
    checksum.write_text(f"{digest}  {path.name}\n")
    assert acceptance.installer_info(path) == {"version": "2.2.2-preview.4", "sha256": digest}
    path.write_bytes(b"altered")
    with pytest.raises(ValueError, match="SHA256"):
        acceptance.installer_info(path)


def test_mismatch_blocks_execution_and_reports_not_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["collect", str(tmp_path), "bad-installer.exe", "image", "--full"])
    monkeypatch.setattr(acceptance, "output", lambda *args: pytest.fail("ran after invalid installer"))
    assert acceptance.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "FAIL" and report["checks"] == []
    assert report["not_run"] == sorted(acceptance.cases(True))


@pytest.mark.parametrize("summary,rc,expected", [
    ("1 passed in 1.00s", 0, "PASS"), ("1 skipped", 0, "FAIL"),
    ("1 passed in 1.00s", 137, "FAIL"), ("11 passed in 1.00s", 0, "FAIL"),
])
def test_container_isolation_and_result(tmp_path, monkeypatch, summary, rc, expected):
    def run(command, **kwargs):
        assert command[:6] == ["docker", "run", "--rm", "--network", "none", "--pull=never"]
        assert "docker.sock" not in str(command)
        volumes = [command[i + 1] for i, flag in enumerate(command) if flag == "-v"]
        assert all(path.endswith(":ro") for path in volumes)
        assert f"{tmp_path / 'bundle/container'}:/qa/container:ro" in volumes
        return subprocess.CompletedProcess(command, rc, 'EVIDENCE={"http":200}\n' + summary, "")

    monkeypatch.setattr(acceptance.subprocess, "run", run)
    item = acceptance.run_case("case", tmp_path / "bundle", "image", tmp_path)
    assert item["status"] == expected
    assert item["observed"] == {"http": 200}


def test_timeout_only_cleans_up_its_own_container(tmp_path, monkeypatch):
    calls = []

    def timeout(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd, 690)

    monkeypatch.setattr(acceptance.subprocess, "run", timeout)
    assert acceptance.run_case("case", tmp_path, "image", tmp_path)["status"] == "FAIL"
    name = calls[0][calls[0].index("--name") + 1]
    assert name.startswith("preview-qa-")
    assert calls[1:] == [["docker", "rm", "-f", name]]


@pytest.mark.parametrize("full", [True, False])
def test_report_includes_each_requested_case_once(tmp_path, monkeypatch, capsys, full):
    args = ["collect", str(tmp_path), "installer", "tag"] + (["--full"] if full else [])
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(acceptance, "verify_install", lambda *args: {})
    monkeypatch.setattr(acceptance, "verify_image", lambda *args: {"id": "pinned"})
    monkeypatch.setattr(acceptance, "stage", lambda *_: None)

    def run_case(node, bundle, image, directory):
        assert image == "pinned"
        if "fallback[copy]" in node:
            raise OSError("sensitive")
        return {"case": node, "status": "PASS"}

    monkeypatch.setattr(acceptance, "run_case", run_case)
    assert acceptance.main() == int(full)
    result = json.loads(capsys.readouterr().out)
    checks = [item["case"] for item in result["checks"]]
    assert len(checks) == len(set(checks)) == (14 if full else 12)
    if full:
        assert [item.get("error") for item in result["checks"] if item["status"] == "FAIL"] == ["OSError"]
        assert "sensitive" not in json.dumps(result)
    assert len(result["not_run"]) == (0 if full else 2)
    assert result["status"] == ("FAIL" if full else "PASS")


def test_replay_uses_only_installed_bundle_and_sibling_fixtures(tmp_path, monkeypatch):
    acceptance.stage(tmp_path)
    staged = tmp_path / "tests/integration/docker"
    assert {p.name for p in staged.iterdir()} == {"replay_native_route.py", "native_sse.py"}
    assert not (tmp_path / "container").exists()
    assert not (tmp_path / "tests/fixtures").exists()
    for agent in ("claude", "codex"):
        def run(cmd, **kwargs):
            assert f"{tmp_path / 'bundle/container'}:/qa/container:ro" in cmd
            assert cmd[-2:] == ["tests/integration/docker/replay_native_route.py", agent]
            turns = 'EVIDENCE={"cli_turns":[["42","A","model-A"],["43","C","model-X"]]}'
            return subprocess.CompletedProcess(cmd, 0, f"{turns}\nnative route PASS {agent}\n", "")
        monkeypatch.setattr(acceptance.subprocess, "run", run)
        assert acceptance.run_case("native/" + agent, tmp_path / "bundle", "img", tmp_path)["status"] == "PASS"


def test_cold_boot_reuses_only_private_volume_with_default_entrypoint(tmp_path, monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, 'EVIDENCE={"mode":"routing"}\n', "")

    monkeypatch.setattr(acceptance.subprocess, "run", run)
    result = acceptance.run_case("cold/implicit", tmp_path, "pinned", tmp_path)
    assert result["status"] == "PASS"
    create, seed, first, second, cleanup = calls
    assert create[:3] == ["docker", "volume", "create"]
    assert cleanup == ["docker", "volume", "rm", create[-1]]
    for cmd in (seed, first, second):
        assert f"{create[-1]}:/root/app" in cmd
        assert "pinned" in cmd and "--pull=never" in cmd and "none" in cmd
        assert "docker.sock" not in str(cmd)
    assert "--entrypoint" not in first + second
    assert result["observed"] == [{"mode": "routing"}, {"mode": "routing"}]


def test_native_requires_receipts_and_redacts_failure(tmp_path, monkeypatch):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, "native route PASS claude\n", "sensitive")

    monkeypatch.setattr(acceptance.subprocess, "run", run)
    result = acceptance.run_case("native/claude", tmp_path, "img", tmp_path)
    assert result["status"] == "FAIL"
    assert "sensitive" not in json.dumps(result)
