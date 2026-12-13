import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest


def script(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / f"scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gates = script("agent-gates")
preview = script("release-preview")


@pytest.mark.parametrize("code,text,expected", [
    (0, "", "UNKNOWN"), (1, "", "FAIL"), (1, "LOCAL GATES: PASS", "FAIL"),
    (0, "LOCAL GATES: PARTIAL (rust)", "PARTIAL"), (3, "LOCAL GATES: PARTIAL (rust)", "PARTIAL"),
    (0, "LOCAL GATES: PASS\ninterrupted", "UNKNOWN"), (0, "LOCAL GATES: PASS", "PASS"),
])
def test_verdict(code, text, expected):
    assert gates.verdict(code, text) == expected


@pytest.mark.parametrize("change", [dict(head_sha="other"), dict(head_branch="other"),
    dict(event="pull_request"), dict(status="queued"), dict(conclusion="skipped"), dict(conclusion="failure")])
def test_require_exact_push(monkeypatch, change):
    run = dict(head_sha="head", head_branch="develop", event="push", status="completed",
               conclusion="success", id=2, html_url="url")
    monkeypatch.setattr(preview, "api", lambda path: {"total_count": 1, "workflow_runs": [run]})
    preview.check_ci("head")
    run.update(change)
    with pytest.raises(SystemExit):
        preview.check_ci("head")


@pytest.mark.parametrize("marker", ["PASS", "PARTIAL", "FAIL"])
def test_changed_checkout_invalidates_gate(tmp_path, monkeypatch, marker):
    monkeypatch.setattr(gates, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["gates"])
    states = iter([dict(sha="before", dirty=[]), dict(sha="after", dirty=[])])
    monkeypatch.setattr(gates, "state", lambda: next(states))
    monkeypatch.setattr(gates, "version", lambda _: "fixture")

    def run(*args, stdout, **kwargs):
        stdout.write(f"LOCAL GATES: {marker}\n".encode())
        return 0

    monkeypatch.setattr(gates.subprocess, "call", run)
    assert gates.main() == 1
    report = next(tmp_path.rglob("gate-result.json"))
    assert json.loads(report.read_text())["status"] == "UNKNOWN"


def test_clean_evidence(tmp_path):
    path = tmp_path / "gate-result.json"
    log = tmp_path / "gate.log"
    log.write_bytes(b"test")
    data = dict(scope="release", sha="head", dirty=[], after=dict(sha="head", dirty=[]),
                status="PASS", exit_code=0, log_sha256=hashlib.sha256(b"test").hexdigest())
    path.write_text(json.dumps(data))
    preview.check_evidence(path, "head")
    with pytest.raises(SystemExit):
        preview.check_evidence(path, "other")
    log.write_bytes(b"changed")
    with pytest.raises(SystemExit):
        preview.check_evidence(path, "head")


def test_checksum(monkeypatch, tmp_path):
    from io import BytesIO
    version = "2.2.2-preview.4"
    name = f"AISC-Workbench-{version}-setup.exe"
    assets = {name: b"exe", name + ".sha256": (hashlib.sha256(b"exe").hexdigest() + "  " + name).encode()}
    monkeypatch.setattr(preview, "api", lambda path: dict(prerelease=True, draft=False, tag_name="v" + version,
        assets=[dict(name=k, size=len(v), browser_download_url=f"https://github.com/Wifabric/AISC/releases/download/v{version}/{k}") for k, v in assets.items()]))
    monkeypatch.setattr(preview, "ROOT", tmp_path)
    monkeypatch.setattr(preview, "urlopen", lambda url, timeout: BytesIO(assets[url.split("/")[-1]]))
    preview.verify_assets(version)
    assets[name] = b"bad"
    with pytest.raises(SystemExit):
        preview.verify_assets(version)


def test_default_never_pushes(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["preview", "2.2.2-preview.5", "a" * 40])
    def fake_git(*cmd):
        assert cmd[0] != "push"
        return "https://github.com/Wifabric/AISC.git"
    monkeypatch.setattr(preview, "git", fake_git)
    monkeypatch.setattr(preview, "preflight", lambda *args: None)
    monkeypatch.setattr(preview, "check_ci", lambda sha: None)
    preview.main()


def test_preview_limit_and_reuse(monkeypatch):
    from types import SimpleNamespace
    args = SimpleNamespace(commit="a" * 40, decision=None)
    refs = {"refs/heads/develop": args.commit}
    refs.update({f"refs/tags/v2.2.2-preview.{n}": "b" * 40 for n in (1, 2, 4)})
    monkeypatch.setattr(preview, "refs", lambda base: refs)
    monkeypatch.setattr(preview, "git", lambda *cmd: args.commit if cmd[0] == "rev-parse" else "")
    monkeypatch.setattr(preview, "product_version", lambda: "2.2.2")
    with pytest.raises(SystemExit, match="limit"):
        preview.preflight(args, "2.2.2", 5)
    args.decision = "lead record"
    for number in (3, 4):
        with pytest.raises(SystemExit, match="already used"):
            preview.preflight(args, "2.2.2", number)
    preview.preflight(args, "2.2.2", 5)
    refs["refs/heads/develop"] = "b" * 40
    with pytest.raises(SystemExit, match="changed"):
        preview.preflight(args, "2.2.2", 5)


def test_latest_push_failure_wins(monkeypatch):
    run = dict(head_sha="head", head_branch="develop", event="push", status="completed",
               conclusion="success", id=2, html_url="url")
    monkeypatch.setattr(preview, "api", lambda path: {"total_count": 2, "workflow_runs": [
        run, dict(run, id=3, conclusion="failure")]})
    with pytest.raises(SystemExit):
        preview.check_ci("head")
