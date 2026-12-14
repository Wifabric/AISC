import hashlib
import importlib.util
import shutil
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


def test_agent_preserves_child_exit_even_if_log_says_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(gates, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["gates"])
    monkeypatch.setattr(gates, "state", lambda: dict(sha="head", dirty=[]))
    monkeypatch.setattr(gates, "version", lambda _: "fixture")

    def run(*args, stdout, **kwargs):
        stdout.write(b"LOCAL GATES: PASS\\n")
        return 7

    monkeypatch.setattr(gates.subprocess, "call", run)
    assert gates.main() == 1
    report = next(tmp_path.rglob("gate-result.json"))
    data = json.loads(report.read_text(encoding="utf8"))
    assert (data["status"], data["exit_code"]) == ("FAIL", 7)
    assert "exit 7" in report.with_name("evidence.md").read_text(encoding="utf8")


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
    with pytest.raises(SystemExit, match="DECISION.md"):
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


def test_read_retries_do_not_retry_auth_or_tls(monkeypatch):
    delays = []
    monkeypatch.setattr(preview.time, "sleep", delays.append)
    steps = iter([TimeoutError(), preview.URLError(preview.ssl.SSLEOFError()), "ok"])
    def read():
        value = next(steps)
        if isinstance(value, Exception):
            raise value
        return value
    assert preview.retry_read(read) == "ok"
    assert delays == [1, 2]
    for error in (preview.HTTPError("url", 403, "denied", None, None),
                  preview.URLError(preview.ssl.SSLCertVerificationError())):
        with pytest.raises(preview.URLError):
            preview.retry_read(lambda: (_ for _ in ()).throw(error))
    assert delays == [1, 2]


def test_resume_verifies_without_push(monkeypatch):
    sha = "a" * 40
    monkeypatch.setattr(sys, "argv", ["cmd", "2.2.2-preview.6", sha, "--publish", "--evidence", "unused"])
    def git(*cmd):
        assert cmd[0] == "remote"
        return "https://github.com/Wifabric/AISC.git"
    monkeypatch.setattr(preview, "git", git)
    monkeypatch.setattr(preview, "check_ci", lambda s: None)
    monkeypatch.setattr(preview, "verify", lambda *a: a)
    refs = {"refs/tags/v2.2.2-preview.6": sha}
    monkeypatch.setattr(preview, "refs", lambda base: refs)
    assert preview.main() == ("2.2.2-preview.6", "2.2.2", sha, True)
    refs["refs/tags/v2.2.2-preview.6"] = "b" * 40
    with pytest.raises(SystemExit, match="mismatch"):
        preview.main()


def test_only_matching_published_decision_authorizes(monkeypatch,tmp_path):
    from types import SimpleNamespace
    monkeypatch.setattr(preview,"ROOT",tmp_path)
    from shutil import copyfile
    (tmp_path/"scripts/acceptance").mkdir(parents=True)
    copyfile(Path(__file__).parents[1]/"scripts/acceptance/decision.py",tmp_path/"scripts/acceptance/decision.py")
    path="docs/plans/2.2.2-dev-plans/DECISION.md"
    (tmp_path/path).parent.mkdir(parents=True)
    args=SimpleNamespace(commit="c"*40,publish=True,decision=path+"#D-8")
    monkeypatch.setattr(preview,"product_version",lambda:"2.2.2")
    monkeypatch.setattr(preview,"refs",lambda _:{"refs/heads/develop":args.commit})
    monkeypatch.setattr(preview,"git",lambda *a:args.commit if a[0]=="rev-parse" else "")
    good="### D-8 · release\n主开发「确认发布」\ndecision|D-8|publish|2.2.2-preview.7|主开发|develop|确认发布"
    for text in [good.replace("publish","upgrade"), good.replace("preview.7","preview.6"),""]:
        (tmp_path/path).write_text(text,encoding="utf8")
        with pytest.raises(SystemExit):
            preview.preflight(args,"2.2.2",7)
    (tmp_path/path).write_text(good,encoding="utf8")
    preview.preflight(args,"2.2.2",7)
    (tmp_path/path).with_name("decisions.md").write_text(good, encoding="utf8")
    with pytest.raises(SystemExit, match="ambiguous"):
        preview.preflight(args,"2.2.2",7)


final = script("release-final")
SHA = "a"*40


def run_record(**changes):
    repo = {"full_name": "Wifabric/AISC"}
    record = dict(id=1, head_sha=SHA, head_branch="develop", event="push",
                  path=".github/workflows/workbench-ci.yml", repository=repo, head_repository=repo,
                  status="completed", conclusion="success", run_attempt=1, html_url="test")
    return dict(record, **changes)


@pytest.mark.parametrize("delta", [
    {"head_sha": "b"*40}, {"head_branch": "main"}, {"event": "pull_request"},
    {"head_repository": {"full_name": "fork/AISC"}}, {"path": "unexpected"},
    {"conclusion": "failure", "id": 2}, {"status": "in_progress", "id": 2},
])
def test_final_only_latest_matching_ci(monkeypatch, delta):
    runs = [run_record(**delta)]
    if "id" in delta:
        runs.append(run_record())
    monkeypatch.setattr(final.release, "WORKFLOWS", ("workbench-ci.yml",))
    monkeypatch.setattr(final.release, "api", lambda _: dict(total_count=len(runs), workflow_runs=runs))
    with pytest.raises(SystemExit, match="non-green"):
        final.check_ci(SHA)
    runs[:] = [run_record(event="workflow_dispatch")]
    assert final.check_ci(SHA)["workbench-ci.yml"]["event"] == "workflow_dispatch"


def test_final_replay_never_pushes(monkeypatch, tmp_path):
    plan = tmp_path/"docs/plans/1.2.3-dev-plans"
    plan.mkdir(parents=True)
    decision = plan/"DECISION.md"
    valid = "### D-9 · 发布\n主开发「正式发布」\ndecision|D-9|publish|1.2.3|主开发|develop|正式发布"
    decision.write_text(valid, encoding="utf8")
    monkeypatch.setattr(final.release, "ROOT", tmp_path)
    calls = []

    def git(*args):
        assert args[0] == "remote"
        return "https://github.com/Wifabric/AISC.git"

    monkeypatch.setattr(final.release, "git", git)
    monkeypatch.setattr(final, "remote", lambda tag: ("newer", SHA))
    monkeypatch.setattr(final, "check_ci", lambda _: {})
    monkeypatch.setattr(final, "verify", lambda *args: calls.append(args))
    args = ["1.2.3", SHA, "--decision", "D-9"]
    final.main(args)
    final.main(args+["--publish"])
    assert len(calls) == 2
    monkeypatch.setattr(final, "remote", lambda tag: (SHA, None))
    monkeypatch.setattr(final, "preflight", lambda *args: None)
    final.main(args)
    monkeypatch.setattr(final, "remote", lambda tag: (SHA, "b"*40))
    with pytest.raises(SystemExit, match="Tag target"):
        final.main(args+["--publish"])
    for bad in ("", valid.replace("1.2.3", "1.2.3-preview.7"), valid.replace("publish","close")):
        decision.write_text(bad, encoding="utf8")
        with pytest.raises(ValueError):
            final.main(args)


def test_final_asset_type_and_digest(monkeypatch, tmp_path):
    from io import BytesIO
    name = "AISC-Workbench-1.2.3-setup.exe"
    files = {name: b"installer", name+".sha256": (hashlib.sha256(b"installer").hexdigest()+"  "+name).encode()}
    assets = [dict(name=k, state="uploaded", digest="sha256:"+hashlib.sha256(v).hexdigest(),
                   size=len(v), browser_download_url=f"https://github.com/Wifabric/AISC/releases/download/v1.2.3/{k}")
              for k,v in files.items()]
    meta = dict(tag_name="v1.2.3", draft=False, prerelease=True, assets=assets)
    monkeypatch.setattr(final.release,"ROOT",tmp_path)
    monkeypatch.setattr(final.release,"api",lambda _:meta)
    monkeypatch.setattr(final.release,"urlopen",lambda url,timeout:BytesIO(files[url.split("/")[-1]]))
    with pytest.raises(SystemExit):
        final.release.verify_assets("1.2.3",final=True)
    meta["prerelease"]=False
    assert final.release.verify_assets("1.2.3",final=True) == hashlib.sha256(b"installer").hexdigest()
    assets[0]["digest"] = "sha256:"+"b"*64
    with pytest.raises(SystemExit,match="digest"):
        final.release.verify_assets("1.2.3",final=True)


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell required")
def test_vm_readiness_without_guest_never_authorizes(tmp_path):
    import subprocess
    script_path = Path(__file__).parents[1]/"scripts/acceptance/vm/readiness.ps1"
    version = "2.2.2-preview.7"
    path = tmp_path/"plan.json"
    for extra in ([], ["-GuestUUID", "invalid", "-IsolatedClipboard"]):
        output = subprocess.check_output(["pwsh","-NoProfile","-File",script_path,"-Version",version,*extra])
        path.write_bytes(output)
        assert set(json.loads(output)["scenarios"].values()) == {"MISSING_ENV"}
        preview.check_readiness(version,path)
        with pytest.raises(SystemExit):
            preview.check_readiness("2.2.2-preview.8",path)


@pytest.mark.parametrize("code,expected", [(0, "PASS"), (1, "FAIL")])
def test_capture_bash_exit_independent_of_wrapper(code, expected):
    actual, output = gates.gate_output(0, f"LOCAL GATES: PASS\r\nAISC_GATE_EXIT={code}\r\n")
    assert actual == code
    assert gates.verdict(actual, output) == expected
