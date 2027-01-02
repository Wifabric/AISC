"""Host-side replay plus real stdio with the checkout's CLI, never the installed VM."""
import copy
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VM = ROOT / "scripts/acceptance/vm"
CAPS = {
    "runtime": "aisc.runtime/v1",
    "session": "aisc.session/v1",
    "providerStatus": "aisc.provider-status/v1",
    "buildEvents": "aisc.build-events/v2",
    "runtimeServices": "aisc.runtime-services/v1",
    "providerConfig": "aisc.provider-config/v1",
    "providerIsolation": "aisc.provider-isolation/v1",
    "providerSwitch": "aisc.provider-switch/v1",
    "networkConfig": "aisc.network-config/v1",
    "sessionResume": "aisc.session-resume/v1",
    "workspaceMachine": "aisc.workspace-machine/v1",
    "conversationInput": "aisc.conversation-input/v1",
    "conversationPaging": "aisc.conversation-paging/v1",
}
VERSION = "0.3.2"


def frames():
    output = [dict(type="ready", cli_version=VERSION, serve_protocol=4, capabilities=dict(CAPS), home="PRIVATE")]
    for i, cmd, code in (("v1", "version", 0), ("bad", "no-such-command", 2), ("v2", "version", 0)):
        meta = dict(command=cmd, exit_code=code, protocol="aisc.cli/v1", run_id="PRIVATE",
                    timestamp="TIME", version=VERSION)
        data = dict(cli_version=VERSION, bundle_version="test", contract_version=None, image_version=None,
                    python_version="3", claude_version=None, capabilities=dict(CAPS))
        errors = [dict(code="AISC_ERR_USAGE", message="PRIVATE", hint=None)] if code else []
        env = dict(meta=meta, data=None if code else data, errors=errors)
        output.append(dict(type="result", id=i, ok=True, envelope=env))
    return output


@pytest.fixture
def probe():
    return runpy.run_path(str(VM / "p02.py"))


def test_capture_real_process_and_preserve_compatibility(probe, tmp_path):
    # Simulate only installation location. Use the actual CLI and separate pipes.
    command = [sys.executable, "-B", "-c", f"import sys; sys.path.insert(0, {str(ROOT/'src')!r});"
               "from aisc.cli.main import main; main()"]
    stream = probe["capture"](command, tmp_path)
    current = (ROOT / "src/aisc/VERSION").read_text().strip()
    proof = probe["validate"](stream, current)
    assert proof["ids"] == ["v1", "bad", "v2"]
    assert proof["capabilities"] == CAPS and proof["codes"] == [0, 2, 0]
    assert proof["error"] == "AISC_ERR_USAGE"
    assert str(tmp_path) not in json.dumps(proof)


@pytest.mark.parametrize("case", ["duplicate", "missing", "protocol", "capability", "name", "id", "wrong_code",
                                  "missing_meta", "missing_field", "version", "response", "bad_error", "change"])
def test_bad_stream_is_never_success(probe, case):
    stream = frames()
    if case == "duplicate":
        stream.append(copy.deepcopy(stream[-1]))
    if case == "missing":
        stream.pop()
    if case == "protocol":
        stream[0]["serve_protocol"] = 3
    if case == "capability":
        del stream[0]["capabilities"]["runtime"]
    if case == "name":
        stream[2]["envelope"]["meta"]["command"] = "version"
    if case == "id":
        stream[3]["id"] = "v1"
    if case == "wrong_code":
        stream[1]["envelope"]["meta"]["exit_code"] = False
    if case == "missing_meta":
        del stream[1]["envelope"]["meta"]["run_id"]
    if case == "missing_field":
        del stream[3]["envelope"]["data"]["image_version"]
    if case == "version":
        stream[3]["envelope"]["data"]["cli_version"] = "0.4.0"
    if case == "response":
        stream[2]["ok"] = False
    if case == "bad_error":
        stream[2]["envelope"]["errors"][0]["code"] = "wrong"
    if case == "change":
        stream[3]["envelope"]["data"]["bundle_version"] = "different"
    with pytest.raises(ValueError):
        probe["validate"](stream, VERSION)


@pytest.mark.parametrize("case", ["clean", "host_failure", "missing", "swapped", "partial", "failure"])
def test_collect_only_complete_clean_evidence(tmp_path, probe, case):
    request = dict(scenario="P02", run="id", commit="a"*40, installer="b"*64, cli="c"*64)
    (tmp_path / "request.json").write_text(json.dumps(request))
    report = dict(request=request.copy(), status="PASS", stage="done", secret="PRIVATE",
                  checks=probe["validate"](frames(), VERSION), commit=request["commit"],
                  installer=request["installer"], cli=request["cli"])
    if case == "missing":
        del report["checks"]["capabilities"]["runtime"]
    if case == "swapped":
        report["request"]["scenario"] = "P01"
    if case == "partial":
        report["checks"]["ids"].pop()
    if case == "failure":
        report.update(status="FAIL", stage="protocol", reason="PRIVATE")
    action = "failed" if case == "host_failure" else "collect"
    p = subprocess.run([sys.executable, "-B", VM / "p01-package.py", action, tmp_path],
                       input=json.dumps(report), text=True, capture_output=True, timeout=10)
    assert (p.returncode == 0) == (case == "clean")
    result = tmp_path / "result.json"
    output = p.stdout + p.stderr
    if result.exists():
        data = json.loads(result.read_bytes())
        assert data["status"] == ("PASS" if case == "clean" else "FAIL")
        output += result.read_text() + (tmp_path / "audit.txt").read_text()
    if case == "clean":
        assert result.exists() and "P02 PASS" in output and "AISC_ERR_USAGE" in output
    assert "PRIVATE" not in output


@pytest.mark.parametrize("extra", ["null", "broken", "{}"])
def test_capture_rejects_trailing_data_after_three_replies(probe, tmp_path, extra):
    peer = tmp_path / "peer.py"
    peer.write_text(
        "import json,sys\n"
        "print('{}', flush=True)\n"
        "for line in sys.stdin: print('{}', flush=True)\n"
        f"print({extra!r}, flush=True)\n"
    )
    with pytest.raises(ValueError, match="trailing frame"):
        probe["capture"]([sys.executable, "-B", peer], tmp_path)


def test_actual_guest_launcher_refuses_wrong_digest(tmp_path):
    import shutil
    for name in ("p01.py", "p02.py"):
        shutil.copyfile(VM / name, tmp_path / name)
    request = dict(scenario="P02", fresh="install1-20250101000000", first="1"*64)
    (tmp_path / "request.json").write_text(json.dumps(request))
    result = subprocess.run([sys.executable, "-I", "-B", tmp_path / "p02.py"], cwd=tmp_path,
                            capture_output=True, timeout=10)
    assert result.returncode == 1
    data = json.loads((tmp_path / "result.json").read_bytes())
    assert data["stage"] == "identity" and data["status"] == "FAIL"
    assert str(tmp_path) not in json.dumps(data)


@pytest.mark.parametrize(("field", "bad"), [("python_version", None), ("bundle_version", {}),
                                            ("image_version", 0), ("contract_version", False),
                                            ("claude_version", ["PRIVATE"])])
def test_repeated_bad_field_types_fail(probe, field, bad):
    stream = frames()
    for pos in (1, 3):
        stream[pos]["envelope"]["data"][field] = bad
    with pytest.raises(ValueError):
        probe["validate"](stream, VERSION)


def test_require_verified_bundle_on_installed_path(probe):
    with pytest.raises(ValueError):
        probe["validate"](frames(), VERSION, "some-other-bundle")
