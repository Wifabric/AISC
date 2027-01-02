"""Acceptance contracts without a Windows installation or Docker daemon."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = Path(__file__).resolve().parents[1] / "scripts/acceptance"
spec = importlib.util.spec_from_file_location("preview_acceptance", HERE / "collect_evidence.py")
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE.parents[1] / "tests/integration/docker"))
    from native_sse import NativeReplay
    return NativeReplay("claude")


def post(replay, prompt="orange42", node="A", model="model-A", output=None, **kwargs):
    raw = json.dumps(dict(prompt=prompt, model=model)).encode()
    request = Mock(server=SimpleNamespace(node=node), path="/v1/messages",
                   headers={"Content-Length": len(raw), "Authorization": "Bearer fixture-" + node},
                   rfile=BytesIO(raw), wfile=output or BytesIO())
    with ThreadPoolExecutor(1) as pool:
        pool.submit(replay.handle, request, **kwargs).result()


def test_accepted_connection_must_finish_before_verification(replay):
    replay.accept()
    post(replay, accepted=True)
    assert replay.report()["active"] == 1
    with pytest.raises(AssertionError):
        replay.verify("42")
    replay.finish()
    replay.verify("42")
    replay.accept()
    replay.server_error()
    replay.finish()
    assert replay.report()["active"] == 0
    assert replay.report()["http"]["handler_errors"] == replay.report()["http"]["count"] == 1
    with pytest.raises(AssertionError):
        replay.verify("42")


def test_replay_surfaces_thread_timeout_without_another_request(replay):
    replay.release = Mock()
    replay.release.wait.return_value = False
    post(replay)
    replay.release.wait.assert_called_once_with(20)
    assert replay.first_event.is_set()
    with pytest.raises(AssertionError):
        replay.verify("42")
    assert replay.report()["42"] == dict(count=1, completed=0, timeouts=1, write_errors=0,
                                        handler_errors=0, upstream_match=True, model_match=True)


def test_unmarked_request_cannot_unlock_sse_or_hide_write_failure(replay):
    post(replay, prompt="hello")
    assert not replay.first_event.is_set()
    output = Mock()
    output.flush.side_effect = [None, BrokenPipeError("sensitive")]
    post(replay, output=output)
    assert replay.first_event.is_set()
    with pytest.raises(AssertionError) as error:
        replay.verify("42")
    assert "sensitive" not in str(error.value)
    assert replay.report()["42"]["write_errors"] == 1
    assert replay.report()["42"]["count"] == 1


def test_timeout_with_retry_retains_exact_attribution_during_write(replay):
    replay.release = Mock()
    replay.release.wait.side_effect = [False, True]
    post(replay)
    output = Mock()
    pending = []
    output.write.side_effect = lambda _: pending.append(replay.report())
    post(replay, node="B", model="sensitive", output=output)
    assert pending[-1]["42"]["count"] == 2 and pending[-1]["active"] == 1
    with pytest.raises(AssertionError):
        replay.verify("42")
    assert replay.report()["42"] == dict(count=2, completed=1, timeouts=1, write_errors=0,
                                        handler_errors=0, upstream_match=False, model_match=False)
    assert "sensitive" not in json.dumps(replay.report())


def native_receipts(replay):
    codex = replay.agent == "codex"
    default = "gpt-6.2-astra" if codex else "claude-opus-5"
    sequence = [["A", "model-A"], ["B", "model-B"], ["C", default]]
    http = [dict(requested=default, received=sequence[:1], status=200),
            dict(requested=default, received=sequence, status=503)]
    return dict(cli_turns=replay.turns, http=http, menus=dict(ABC="model-A", BAC="model-B"),
                selected="model-X (current)" if codex else "model-B ✔",
                after_reorder="model-X (current)" if codex else "model-A ✔", empty_queue_hits=0)


def native_case(tmp_path, monkeypatch, replay, *, status=None, extra="", rc=0, observed=None):
    observed = observed or native_receipts(replay)
    observed["unsafe"] = "sensitive"
    stdout = ("NATIVE_STATUS=" + json.dumps(status or replay.report()) + "\n" + extra
              + "EVIDENCE=" + json.dumps(observed) + f"\nnative route PASS {replay.agent}\n")
    monkeypatch.setattr(acceptance.subprocess, "run", lambda cmd, **kwargs:
                        subprocess.CompletedProcess(cmd, rc, stdout, "sensitive"))
    return acceptance.run_case("native/" + replay.agent, tmp_path, "img", tmp_path)


@pytest.mark.parametrize("issue", ["wrong_label", "missing_menu", "wrong_selection", "missing_after",
                                    "queue", "false_zero", "empty_http", "empty_leg", "count", "missing_http"])
def test_native_rejects_incomplete_menu_queue_or_http_proof(tmp_path, monkeypatch, replay, issue):
    post(replay)
    post(replay, "orange43", "C", "claude-haiku-4-5")
    for _ in range(3 if issue == "count" else 4):
        post(replay, "hello")
    observed = native_receipts(replay)
    if issue == "wrong_label":
        observed["menus"]["ABC"] = "sensitive"
    elif issue == "missing_menu":
        del observed["menus"]
    elif issue == "wrong_selection":
        observed["selected"] = "sensitive"
    elif issue == "missing_after":
        del observed["after_reorder"]
    elif issue in ("queue", "false_zero"):
        observed["empty_queue_hits"] = 1 if issue == "queue" else False
    elif issue == "empty_http":
        observed["http"].clear()
    elif issue == "empty_leg":
        observed["http"][0]["received"].clear()
    elif issue == "missing_http":
        del observed["http"]
    result = native_case(tmp_path, monkeypatch, replay, observed=observed)
    assert result["status"] == "FAIL"
    assert "sensitive" not in json.dumps(result)


@pytest.mark.parametrize("node,model,upstream_match,model_match", [
    ("sensitive", "model-A", False, True),
    ("A", "sensitive", True, False),
])
def test_native_mismatch_attribution(tmp_path, monkeypatch, replay, node, model, upstream_match, model_match):
    for _ in range(4):
        post(replay, "hello")
    post(replay, node=node, model=model)
    post(replay, "orange43", "C", "claude-haiku-4-5")
    result = native_case(tmp_path, monkeypatch, replay)
    assert result["status"] == "FAIL"
    assert "sensitive" not in json.dumps(result)
    assert result["native_status"]["42"]["upstream_match"] is upstream_match
    assert result["native_status"]["42"]["model_match"] is model_match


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
    monkeypatch.setattr(acceptance, "installer_info", lambda *a: {"sha256": "hash"})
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
    import runpy
    native = runpy.run_path(str(staged / "native_sse.py"))
    for agent in ("claude", "codex"):
        replay = native["NativeReplay"](agent)
        for _ in range(4):
            post(replay, "hello")
        post(replay)
        post(replay, "orange43", "C", "model-X" if agent == "codex" else "claude-haiku-4-5")
        replay.verify("42")
        replay.verify("43")

        def run(cmd, **kwargs):
            assert f"{tmp_path / 'bundle/container'}:/qa/container:ro" in cmd
            assert cmd[-2:] == ["tests/integration/docker/replay_native_route.py", agent]
            turns = "EVIDENCE=" + json.dumps(native_receipts(replay))
            status = "NATIVE_STATUS=" + json.dumps(replay.report())
            return subprocess.CompletedProcess(cmd, 0, f"{status}\n{turns}\nnative route PASS {agent}\n", "")
        monkeypatch.setattr(acceptance.subprocess, "run", run)
        result = acceptance.run_case("native/" + agent, tmp_path / "bundle", "img", tmp_path)
        assert result["status"] == "PASS"
        assert result["observed"]["http"][1]["status"] == 503


@pytest.mark.parametrize("fault", ["timeout", "retry", "duplicate", "write", "duplicate_status",
                                   "duplicate_key", "malformed", "unknown", "active", "wrong_turns"])
def test_native_rejects_incomplete_or_conflicting_receipts(tmp_path, monkeypatch, replay, fault):
    for _ in range(4):
        post(replay, "hello")
    if fault in ("timeout", "retry"):
        replay.release = Mock()
        replay.release.wait.side_effect = [False, True]
    output = Mock()
    if fault == "write":
        output.flush.side_effect = [None, BrokenPipeError("sensitive")]
    post(replay, output=output)
    if fault in ("retry", "duplicate"):
        post(replay)
    post(replay, "orange43", "C", "claude-haiku-4-5")
    status = replay.report()
    extra = ""
    if fault == "duplicate_status":
        extra = "NATIVE_STATUS=" + json.dumps(status) + "\n"
    elif fault == "duplicate_key":
        stdout = 'NATIVE_STATUS={"active":1,' + json.dumps(status)[1:] + '\n'
        stdout += "EVIDENCE=" + json.dumps(native_receipts(replay)) + "\nnative route PASS claude\n"
        monkeypatch.setattr(acceptance.subprocess, "run", lambda cmd, **kwargs:
                            subprocess.CompletedProcess(cmd, 0, stdout, "sensitive"))
        assert acceptance.run_case("native/claude", tmp_path, "img", tmp_path)["status"] == "FAIL"
        return
    elif fault == "malformed":
        status["42"]["count"] = True
    elif fault == "unknown":
        status["42"]["detail"] = "sensitive"
    elif fault == "active":
        status["active"] = 1
    elif fault == "wrong_turns":
        replay.turns[-1] = replay.turns[0]
    result = native_case(tmp_path, monkeypatch, replay, status=status, extra=extra)
    assert result["status"] == "FAIL"
    assert "sensitive" not in json.dumps(result)
    if fault in ("timeout", "retry", "duplicate", "write"):
        assert result["native_status"] == status
        assert status["42"]["count"] == (2 if fault in ("retry", "duplicate") else 1)
        assert status["42"]["timeouts"] == int(fault in ("timeout", "retry"))
        assert status["42"]["write_errors"] == int(fault == "write")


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


def test_verify_error_retains_only_relative_package_and_stage():
    exc = subprocess.CalledProcessError(
        1, ["python", "packaging/artifact.py", "verify"], output=(
            "sensitive absolute path\n  - npm preset stale or unexpected: codex-0.177.3.tgz\n"
            "  - npm preset stale or unexpected: codex-linux-x64-0.177.3-linux-x64.tgz\n"),
        stderr="sensitive")
    detail = acceptance.failure(exc, "install")
    assert detail["exit_code"] == 1 and detail["stage"] == "bundle"
    assert detail["files"] == ["container/downloads/codex-0.177.3.tgz",
                               "container/downloads/codex-linux-x64-0.177.3-linux-x64.tgz"]
    assert "sensitive" not in json.dumps(detail)


def test_retest_keeps_initial_failure(tmp_path, monkeypatch, capsys):
    previous = tmp_path / "first.json"
    previous.write_text('{"status":"FAIL","suite":"full"}')
    monkeypatch.setattr(sys, "argv", ["run", str(tmp_path), "setup.exe", "image", "--full",
                                      "--previous", str(previous), "--intervention", "files"])
    monkeypatch.setattr(acceptance, "installer_info", lambda *a: {"sha256": "hash"})
    monkeypatch.setattr(acceptance, "verify_install", lambda *a: {"sha256": "hash"})
    monkeypatch.setattr(acceptance, "verify_image", lambda *a: {"id": "image"})
    monkeypatch.setattr(acceptance, "stage", lambda *a: None)
    monkeypatch.setattr(acceptance, "run_case", lambda node, *a: {"case": node, "status": "PASS"})
    assert acceptance.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "PASS" and report["first_status"] == "FAIL"
    assert report["intervened"] and not report["unmodified_pass"]
    assert report["previous_sha256"] == hashlib.sha256(previous.read_bytes()).hexdigest()


def test_preview_summary_and_index(tmp_path):
    import runpy
    status = runpy.run_path(str(HERE / "status.py"))
    record = dict.fromkeys(("source", "release", "fresh", "upgrade", "automation", "desktop", "manual"), "PASS")
    record.update(preview=5, decision="PENDING", intervention="none", recovery="PASS")
    assert status["summarize"](record) == "PENDING"
    with pytest.raises(ValueError):
        status["summarize"](dict(record, decision="ACCEPTED"))
    with pytest.raises(ValueError, match="plan"):
        status["summarize"](dict(record, decision="ACCEPTED", decision_id="D-1"))
    assert status["summarize"](dict(record, intervention="files")) == "BLOCKED"
    record["desktop"] = "FAIL"
    (tmp_path / "preview5.md").write_text("<!-- acceptance\n" + json.dumps(record) + "\n-->", encoding="utf8")
    index = tmp_path / "README.md"
    index.write_text("**状态：阶段 4 · blocked**\n**最新验收** [preview.5 · BLOCKED](preview5.md)", encoding="utf8")
    status["check"](tmp_path)
    current = MARKER + index.read_text(encoding="utf8")
    for number in (2, 4, 5):
        index.write_text(current.replace("阶段 4", f"阶段 {number}"), encoding="utf8")
        with pytest.raises(ValueError, match="preview"):
            status["check"](tmp_path)
    index.write_text(current.replace("阶段 4", "阶段 3"), encoding="utf8")
    status["check"](tmp_path)
    index.write_text(index.read_text(encoding="utf8").replace("BLOCKED", "ACCEPTED"), encoding="utf8")
    with pytest.raises(ValueError, match="drift"):
        status["check"](tmp_path)


def test_installer_workflow_checks_installed_tree_and_cross_version():
    repo = HERE.parents[1]
    workflow = (repo / ".github/workflows/nsis-installer.yml").read_text(encoding="utf8")
    assert workflow.count("verify --bundle (Join-Path $appDir") >= 2
    assert "scripts/acceptance/upgrade/matrix.ps1" in workflow
    script = (repo / "scripts/test-windows-upgrade.ps1").read_text(encoding="utf8")
    assert script.index("Install-Package $candidate") < script.index("verify --bundle") < script.index("Check-Files $expected")

@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell 7 unavailable")
@pytest.mark.parametrize("candidate,expected", [
    ("2.2.2-preview.6", ["5"]),
    ("2.2.2-preview.7", ["6", "5"]),
    ("2.2.2", ["6", "5"]),
])
def test_upgrade_keeps_preview_five_even_when_no_longer_previous(candidate, expected):
    result = subprocess.run([
        "pwsh", "-NoProfile", "-Command",
        '$releases = 5,6 | ForEach-Object { @{tag_name="v2.2.2-preview.$_"} }; '
        f"(& ./baselines.ps1 -Version {candidate} -Stable @{{tag_name='v2.2.1'}} "
        "-Releases $releases -IncludeResidue).tag_name",
    ], cwd=HERE / "upgrade", capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ["v2.2.1", *(f"v2.2.2-preview.{n}" for n in expected)]


def full_checks():
    import runpy
    return [dict(case=name, status="PASS") for name in runpy.run_path(str(HERE / "collect_evidence.py"))["cases"](True)]


def test_desktop_is_a_separate_gate():
    import runpy
    status = runpy.run_path(str(HERE / "status.py"))
    record = dict(preview=5, intervention="files", upgrade="FAIL", version="2.2.2-preview.5", commit="c", sha256="A", image_id="img")
    full = dict(suite="full", status="PASS", install={"sha256":"A","version":record["version"]}, image={"id":"img"}, commit="c",
                checks=full_checks(), intervened=True, first_status="FAIL")
    desktop = dict(suite="desktop", status="FAIL", install=full["install"], image=full["image"], commit="c")
    outcome = status["from_reports"](record, full, desktop)
    assert outcome["automation"] == "PASS" and outcome["desktop"] == outcome["upgrade"] == "FAIL"
    with pytest.raises(ValueError, match="different installers"):
        status["from_reports"](record, full, dict(desktop, install={"sha256": "B"}))
    with pytest.raises(ValueError, match="intervention"):
        status["from_reports"](dict(record, intervention="none"), full, desktop)


def test_desktop_matrix_needs_two_visible_runs_and_actual_interaction():
    import runpy
    merge = runpy.run_path(str(HERE / "status.py"))["from_reports"]
    record = dict(preview=6, intervention="none", upgrade="PASS", version="2.2.2-preview.6", commit="c", sha256="A", image_id="img")
    install = {"sha256": "A", "version": "2.2.2-preview.6"}
    full = dict(suite="full", status="PASS", install=install, image={"id":"img"}, commit="c", checks=full_checks())

    def run(renderer):
        cases = ["bash-codex", "tab-codex", "bash-claude", "tab-claude", "bash"]
        checks = [dict(case=case, renderer=renderer, status="PASS", readyMs=50, launchMs=60,
                       firstScreenMs=30059, responseMs=30060, inputResponse=True) for case in cases]
        checks.append(dict(case="providers", status="PASS"))
        return dict(suite="desktop", status="PASS", install=install, image={"id":"img"}, commit="c", checks=checks,
                    renderer=renderer, requested_window="visible", visible_at_end=True)

    dom, gl = run("DOM"), run("WebGL")
    assert merge(record, full, dom)["desktop"] == "NOT RUN"
    assert merge(record, full, dom, gl)["desktop"] == "PASS"
    for checks in (full["checks"][:1], full["checks"] * 2, full["checks"] + [dict(case="other", status="PASS")]):
        with pytest.raises(ValueError):
            merge(record, dict(full, checks=checks), dom, gl)
    for change in (dict(install=dict(install, version="9.9.9-preview.6")), dict(commit="x"), dict(commit=None)):
        with pytest.raises(ValueError):
            merge(record, dict(full, **change), dom, gl)
    retry = dict(full, first_status="FAIL", intervened=False, unmodified_pass=False)
    assert merge(record, retry, dom, gl)["automation"] == "FAIL"
    assert merge(record, full, dom, dict(gl, requested_window="hidden"))["desktop"] == "NOT RUN"
    with pytest.raises(ValueError, match="different installers"):
        merge(record, full, dom, dict(gl, install={"sha256": "B"}))
    with pytest.raises(ValueError, match="image IDs"):
        merge(record, full, dom, dict(gl, image={"id": "old"}))
    for change in (dict(renderer="DOM"), dict(responseMs=30061), dict(inputResponse=False),
                   dict(case="bash"), dict(firstScreenMs=None)):
        gl = run("WebGL")
        gl["checks"][0].update(change)
        with pytest.raises(ValueError, match="terminal"):
            merge(record, full, dom, gl)


MARKER = "<!-- version-cycle:phases=1-5 -->\n"


@pytest.mark.parametrize("prefix, phases", [
    ("", "opening planning batch preview final archive"),
    (MARKER, "opening batch preview final archive"),
])
def test_plan_phase(prefix, phases):
    import runpy
    parse = runpy.run_path(str(HERE / "status.py"))["plan_phase"]
    for number, expected in enumerate(phases.split(), 1):
        assert parse(f"{prefix}**状态：阶段 {number}（说明）**") == expected


@pytest.mark.parametrize("index", [
    "", MARKER, MARKER + "**状态：阶段 6**", "**状态：阶段 40**",
    MARKER * 2 + "**状态：阶段 3**", MARKER.replace("1-5", "1-6") + "**状态：阶段 3**",
    MARKER + "\n**状态：阶段 3**", "**状态：阶段 3**\n**状态：阶段 4**",
    MARKER + "**状态：阶段 4**", "**状态：阶段 5**",
])
def test_invalid_plan_without_preview(tmp_path, index):
    import runpy
    (tmp_path / "README.md").write_text(index, encoding="utf8")
    with pytest.raises(ValueError, match="plan|missing preview"):
        runpy.run_path(str(HERE / "status.py"))["check"](tmp_path)


@pytest.mark.parametrize("marker, preview, final", [("", 4, 5), (MARKER, 3, 4)])
def test_signoff_requires_the_actual_matching_decision(tmp_path, marker, preview, final):
    import runpy
    status = runpy.run_path(str(HERE / "status.py"))
    plan = tmp_path / "2.2.2-dev-plans"
    plan.mkdir()
    version = "2.2.2-preview.6"
    digest = "a"*64
    record = dict.fromkeys(("source","release","fresh","upgrade","automation","desktop","manual","recovery"), "PASS")
    record.update(preview=6, version=version, release_decision="D-1", upgrade_decision="D-2", upgrade_target="X:/test", sha256=digest, image_id="sha256:"+"e"*64,
                  commit="f"*40, decision="ACCEPTED", decision_id="D-3", intervention="none")
    (plan/"preview6.md").write_text("<!-- acceptance\n"+json.dumps(record)+"\n-->", encoding="utf8")
    (plan/"README.md").write_text(f"{marker}**状态：阶段 {preview}**\n**最新验收** [preview.6 · ACCEPTED](preview6.md)",encoding="utf8")
    prefix = (f"### D-1 · 发布\n主开发「发布」\ndecision|D-1|publish|{version}|主开发|develop|发布\n"
              f"### D-2 · 升级\n主开发「升级」\ndecision|D-2|upgrade|{version}|主开发|X:/test|升级\n")
    ok = f"### D-3 · 确认\n主开发「签收」\ndecision|D-3|accept|{version}|主开发|{digest}|签收\n"
    for text in ("", ok*2, ok.replace("accept","publish"), ok.replace(version,"2.2.1-preview.6"),
                 ok.replace(digest,"b"*64),ok.replace("「签收」","「未决定」")):
        (plan/"DECISION.md").write_text(prefix+text,encoding="utf8")
        with pytest.raises(ValueError):
            status["check"](plan)
    (plan/"DECISION.md").write_text(prefix+ok,encoding="utf8")
    status["check"](plan)

    index = plan / "README.md"
    index.write_text(index.read_text(encoding="utf8").replace(f"阶段 {preview}", f"阶段 {final}"), encoding="utf8")
    with pytest.raises(ValueError, match="decision ID"):
        status["check"](plan)
    record.update(close_decision="D-4", fresh="NOT RUN", waivers={"fresh": "D-5"},
                  report_sha256=["a"*64,"b"*64])
    (plan/"preview6.md").write_text("<!-- acceptance\n"+json.dumps(record)+"\n-->", encoding="utf8")
    (plan/"DECISION.md").write_text(prefix + ok +
        f"### D-4 · 收尾\n主开发「收尾」\ndecision|D-4|close|2.2.2|主开发|{version}|收尾\n"
        f"### D-5 · 首装\n主开发「后补」\ndecision|D-5|waive|{version}|主开发|{digest}:fresh:NOT RUN|后补\n",
        encoding="utf8")
    status["check"](plan)
    with pytest.raises(ValueError, match="original reports"):
        status["check"](plan, [index, plan/"preview6.md"])
    with pytest.raises(ValueError, match="duplicate"):
        json.loads('{"fresh":"D-5","fresh":"D-6"}', object_pairs_hook=status["unique_fields"])


def test_recovery_requires_continuity_and_clipboard():
    import runpy
    verify = runpy.run_path(str(HERE/"status.py"))["verified_recovery"]
    points = [dict(name=n, keys=k, step=i, ansi=1, private=1, session="abcd1234", pid="1", sid="2",renderer="DOM")
              for i,(n,k) in enumerate(zip(["start","auto","repeatBefore","manual","end"],[1,1,2,3,3]))]
    evidence = dict(samples=points, scales=[1.2,1], closed=True, ended=True, scroll=True, bottom=True,clipboard="NOT RUN")
    report = dict(renderer="DOM",exercise=evidence)
    assert not verify(report)
    evidence["clipboard"]="PASS"
    assert verify(report)
    for bad in (dict(ansi=2),dict(keys=4),dict(pid="3"),dict(step=0),dict(renderer="WebGL")):
        with pytest.raises(ValueError):
            verify(dict(report,exercise=dict(evidence,samples=points[:3]+[dict(points[3],**bad),points[4]])))


def test_legacy_proof_is_bound_to_bytes_and_commit(tmp_path):
    import runpy
    load = runpy.run_path(str(HERE/"status.py"))["load_report"]
    path = tmp_path/"report.json"
    path.write_bytes(b"{}")
    record = dict(version="2.2.2-preview.6",commit="a",legacy_reports={hashlib.sha256(path.read_bytes()).hexdigest():"a"})
    assert load(path,record)["commit"] == "a"
    path.write_bytes(b"{ }")
    with pytest.raises(ValueError):
        load(path,record)


def test_waivers_are_individual_and_never_replace_signoff(tmp_path):
    import runpy
    summarize = runpy.run_path(str(HERE / "status.py"))["summarize"]
    version, digest = "2.2.2-preview.7", "a" * 64
    record = dict.fromkeys(("source", "release", "upgrade", "automation", "desktop", "manual"), "PASS")
    record.update(version=version, sha256=digest, intervention="none", fresh="NOT RUN",
                  recovery="FAIL", decision="ACCEPTED", decision_id="D-1")
    decisions = tmp_path / "DECISION.md"
    text = "".join(f"### D-{n} · 裁定\n主开发「{quote}」\ndecision|D-{n}|{kind}|{version}|主开发|{scope}|{quote}\n"
                   for n, kind, scope, quote in [
                       (1, "accept", digest, "签收"),
                       (2, "waive", digest + ":fresh:NOT RUN", "首装后补"),
                       (3, "waive", digest + ":recovery:FAIL", "保留滚动失败")])
    decisions.write_text(text, encoding="utf8")
    assert summarize(record, tmp_path) == "BLOCKED"
    record["waivers"] = {"fresh": "D-2"}
    assert summarize(record, tmp_path) == "BLOCKED"
    record["waivers"]["recovery"] = "D-3"
    assert summarize(record, tmp_path) == "ACCEPTED"
    assert (record["fresh"], record["recovery"]) == ("NOT RUN", "FAIL")
    for change in (dict(desktop="FAIL"), dict(manual="NOT RUN"), dict(intervention="files"),
                   dict(source="FAIL"), dict(release="NOT RUN"), dict(decision="REJECTED")):
        assert summarize(dict(record, **change), tmp_path) == "BLOCKED"
    assert summarize(dict(record, decision="PENDING"), tmp_path) == "PENDING"
    for change in (dict(fresh="FAIL"), dict(recovery="PASS"), dict(recovery="PENDING"),
                   dict(waivers={"fresh": "D-3"}), dict(waivers={"*": "D-2"}),
                   dict(waivers={"manual": "D-2"}, manual="FAIL"), dict(waivers=True)):
        with pytest.raises(ValueError):
            summarize(dict(record, **change), tmp_path)
    for bad in (text.replace("waive", "accept"), text.replace(":fresh:", ":upgrade:"),
                text.replace(digest + ":fresh", "b"*64 + ":fresh"),
                text.replace(version + "|主开发|" + digest + ":fresh", "2.2.2-preview.8|主开发|" + digest + ":fresh"),
                text.replace("「首装后补」", "「未决定」"), text + text):
        decisions.write_text(bad, encoding="utf8")
        with pytest.raises(ValueError):
            summarize(record, tmp_path)


@pytest.mark.parametrize("marker, archive", [("", 6), (MARKER, 5)])
def test_close_and_batch_index(tmp_path, marker, archive):
    import runpy
    check = runpy.run_path(str(HERE/"status.py"))["check"]
    plan = tmp_path/"1.2.3-dev-plans"
    plan.mkdir()
    sha = "c"*40
    digest = "b"*64
    candidate = "1.2.3-preview.1"
    record = dict.fromkeys(("source","release","upgrade","automation","desktop","manual","recovery"),"PASS")
    record.update(preview=1, version=candidate, commit=sha, sha256=digest, image_id="sha256:"+digest,
                  decision="ACCEPTED", intervention="none", fresh="NOT RUN", waivers={"fresh":"D-6"},
                  report_sha256=["a"*64,digest], release_decision="D-1", upgrade_decision="D-2",
                  upgrade_target="X:/test", decision_id="D-3", close_decision="D-4")
    items = [("publish",candidate,"develop"), ("upgrade",candidate,"X:/test"), ("accept",candidate,digest),
             ("close","1.2.3",candidate), ("publish","1.2.3","develop"), ("waive",candidate,digest+":fresh:NOT RUN")]
    decisions = "".join(f"### D-{n} · 裁定\n「确认」\ndecision|D-{n}|{kind}|{v}|主开发|{scope}|确认\n"
                        for n,(kind,v,scope) in enumerate(items,1))
    files = {
        "DECISION.md": decisions,
        "preview1.md": "<!-- acceptance\n"+json.dumps(record)+"\n-->",
        "README.md": f"{marker}**状态：阶段 {archive}**\n**最新验收** [preview.1 · ACCEPTED](preview1.md)\n| 1 | [图](batch-1-tickets.md) |",
        "batch-1-tickets.md": "# Batch",
        "final.md": f"[正式发布裁定](DECISION.md#D-5) [tag](https://github.com/Wifabric/AISC/releases/tag/v1.2.3) "
                    f"`v1.2.3` 指向 `{sha}` [sha](https://github.com/Wifabric/AISC/commit/{sha})",
    }
    for name,text in files.items():
        (plan/name).write_text(text, encoding="utf8")
    check(plan)
    for name, old, new in [
        ("DECISION.md","decision|D-4","removed"), ("DECISION.md","decision|D-5","removed"),
        ("DECISION.md","decision|D-6","removed"), ("README.md","[图](batch-1-tickets.md)",""),
        ("final.md","DECISION.md","decisions.md"),
        ("final.md","/commit/"+sha,"/commit/"+"d"*40), ("final.md","v1.2.3","v1.2.4"),
        ("preview1.md","a"*64,"bad"), ("preview1.md","a"*64,digest),
    ]:
        path = plan/name
        path.write_text(files[name].replace(old,new),encoding="utf8")
        with pytest.raises(ValueError):
            check(plan)
        path.write_text(files[name],encoding="utf8")


def test_legacy_decisions_are_archive_only(tmp_path):
    import runpy
    decision_file = runpy.run_path(str(HERE / "decision.py"))["decision_file"]
    for directory in ("plans", "archive"):
        plan = tmp_path / "docs" / directory / "1.2.3-dev-plans"
        plan.mkdir(parents=True)
        legacy = plan / "decisions.md"
        legacy.touch()
        if directory == "archive":
            assert decision_file(plan) == legacy
        else:
            with pytest.raises(ValueError, match="outside archive"):
                decision_file(plan)
        (plan / "DECISION.md").touch()
        with pytest.raises(ValueError, match="ambiguous"):
            decision_file(plan)
