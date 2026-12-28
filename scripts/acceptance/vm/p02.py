"""Installed CLI protocol-4 compatibility for the 0.3.2 baseline. No engine or SSH."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading

VERSION = "0.3.2"
CAPABILITIES = {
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
FIELDS = sorted(("cli_version", "bundle_version", "contract_version", "image_version",
                 "python_version", "claude_version", "capabilities"))
META = sorted(("protocol", "command", "exit_code", "timestamp", "version", "run_id"))
CASES = (("v1", "version", 0), ("bad", "no-such-command", 2), ("v2", "version", 0))


REASONS = ("unexpected EOF", "trailing frame", "serve exit", "frame count", "ready", "response ID",
           "envelope", "metadata", "usage error", "version fields", "recovery", "artifact digests",
           "original Fresh", "installation", "installer name", "timeout", "malformed frame")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def capture(command, work):
    env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT")}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "AISC_DATA_ROOT"):
        env[key] = str(work)
    env["PYTHONUTF8"] = "1"
    replies = queue.Queue()

    def read_lines(stdout):
        try:
            for line in stdout:
                replies.put(line)
        except OSError:
            replies.put(b"")
        finally:
            replies.put(None)

    def next_frame():
        line = replies.get(timeout=30)
        require(line, "unexpected EOF")
        return json.loads(line)

    with subprocess.Popen([*command, "serve", "--stdio"], cwd=work, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        reader = threading.Thread(target=read_lines, args=(proc.stdout,), daemon=True)
        reader.start()
        try:
            stream = [next_frame()]
            # The final version request must be sent after receiving the usage error.
            for key, name, _ in CASES:
                frame = dict(id=key, op="cli", args={"argv": [name]})
                proc.stdin.write((json.dumps(frame) + "\n").encode())
                proc.stdin.flush()
                stream.append(next_frame())
            proc.stdin.close()
            require(replies.get(timeout=25) is None, "trailing frame")
            require(proc.wait(timeout=10) == 0, "serve exit")
            return stream
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
            reader.join(timeout=5)


def validate(stream, version, bundle=None):
    require(len(stream) == 4, "frame count")
    ready = stream[0]
    require(ready["type"] == "ready" and ready["cli_version"] == version
            and type(ready["serve_protocol"]) is int and ready["serve_protocol"] == 4
            and isinstance(ready["home"], str) and ready["home"]
            and ready["capabilities"] == CAPABILITIES, "ready")
    versions, ids, codes = [], [], []
    for result, (key, command, code) in zip(stream[1:], CASES, strict=True):
        require(result["type"] == "result" and result["ok"] is True and result["id"] == key, "response ID")
        env = result["envelope"]
        require(sorted(env) == ["data", "errors", "meta"], "envelope")
        meta = env["meta"]
        require(sorted(meta) == META and meta["protocol"] == "aisc.cli/v1" and meta["command"] == command
                and type(meta["exit_code"]) is int and meta["exit_code"] == code and meta["version"] == version
                and all(isinstance(meta[k], str) and meta[k] for k in ("run_id", "timestamp")), "metadata")
        ids.append(result["id"])
        codes.append(meta["exit_code"])
        data, errors = env["data"], env["errors"]
        if code:
            require(data is None and isinstance(errors, list) and len(errors) == 1
                    and sorted(errors[0]) == ["code", "hint", "message"]
                    and errors[0]["code"] == "AISC_ERR_USAGE" and isinstance(errors[0]["message"], str)
                    and errors[0]["message"] and errors[0]["hint"] is None, "usage error")
            error = errors[0]["code"]
        else:
            require(errors == [] and sorted(data) == FIELDS and data["cli_version"] == version
                    and data["capabilities"] == ready["capabilities"], "version fields")
            nullable = ("bundle_version", "image_version", "contract_version", "claude_version")
            require(isinstance(data["python_version"], str) and data["python_version"].strip()
                    and all(data[k] is None or isinstance(data[k], str) for k in nullable)
                    and (bundle is None or data["bundle_version"] == bundle), "version fields")
            versions.append(data)
    require(versions[0] == versions[1], "recovery")
    return dict(protocol=ready["serve_protocol"], version=version, capabilities=ready["capabilities"],
                fields=sorted(versions[0]), meta=sorted(meta), ids=ids, codes=codes, error=error)


def collect_p02(dest, expected, report, host_failed):
    stage = report["stage"]
    require(stage in ("console", "postcheck", "probe", "identity", "protocol", "done"), "invalid stage")
    clean = dict(request=expected, stage=stage, status="FAIL")
    if not host_failed and report["status"] == "PASS":
        require(stage == "done", "unfinished")
        for field in ("commit", "installer", "cli"):
            require(report[field] == expected[field], "digest")
            clean[field] = expected[field]
        proof = dict(protocol=4, version=VERSION, capabilities=CAPABILITIES, fields=FIELDS, meta=META,
                     ids=["v1", "bad", "v2"], codes=[0, 2, 0], error="AISC_ERR_USAGE")
        require(json.dumps(proof, sort_keys=True) == json.dumps(report["checks"], sort_keys=True), "proof")
        clean.update(status="PASS", checks=proof)
    else:
        reason = report.get("reason")
        clean["reason"] = reason if reason in REASONS else "guest or host failure"
    with (dest / "audit.txt").open("x", encoding="utf8") as log:
        print("P02", clean["status"], stage, file=log)
        if "reason" in clean:
            print(clean["reason"], file=log)
        for key, value in clean.get("checks", {}).items():
            print(key, value, file=log)
    with (dest / "result.json").open("x", encoding="utf8") as output:
        json.dump(clean, output, indent=2)
    print("P02", clean["status"], stage)
    return clean["status"] == "PASS"


def main():
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    from p01 import EXE, sha, verify_installation

    request = json.loads((root / "request.json").read_bytes())
    report = dict(request=request, status="FAIL", stage="identity")
    try:
        require(request["scenario"] == "P02" and root == Path.cwd(), "identity")
        _, info = verify_installation(request, report)
        require(info["cli"] == VERSION and info["bundle"], "installation")
        report["stage"] = "protocol"
        with tempfile.TemporaryDirectory(dir=root) as work:
            stream = capture([EXE], work)
            report["checks"] = validate(stream, info["cli"], info["bundle"])
        require(sha(EXE) == request["cli"], "artifact digests")
        report.update(cli=request["cli"], status="PASS", stage="done")
    except (subprocess.TimeoutExpired, queue.Empty):
        report["reason"] = "timeout"
    except (json.JSONDecodeError, KeyError, TypeError):
        report["reason"] = "malformed frame"
    except ValueError as exc:
        report["reason"] = str(exc) if str(exc) in REASONS else "invalid"
    except Exception:
        report["reason"] = "failure"
    with (root / "result.json").open("x", encoding="utf8") as output:
        json.dump(report, output)
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
