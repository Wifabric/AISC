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
        return {"case": node, "status": "FAIL" if "fallback[copy]" in node else "PASS"}

    monkeypatch.setattr(acceptance, "run_case", run_case)
    assert acceptance.main() == int(full)
    result = json.loads(capsys.readouterr().out)
    checks = [item["case"] for item in result["checks"]]
    assert len(checks) == len(set(checks)) == (14 if full else 6)
    assert len(result["not_run"]) == (0 if full else 8)
    assert result["status"] == ("FAIL" if full else "PASS")
