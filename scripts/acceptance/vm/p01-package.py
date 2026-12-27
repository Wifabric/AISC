"""Assemble a fixed acceptance payload. Never include credentials or local settings."""

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def pack(dest, version, decision, scope, run_id):
    scenario, vm, bios, fresh, first, manifest, cli, acl, commit, installer, image = scope.split(":")
    if scenario not in ("P01", "P02"):
        raise ValueError("unknown scenario")
    request = dict(
        version=version,
        decision=decision,
        vm=vm,
        bios=bios,
        fresh=fresh,
        first=first,
        manifest=manifest,
        cli=cli,
        run=run_id,
        acl=acl,
        commit=commit,
        installer=installer,
        image=image,
    )
    if scenario == "P02":
        request["scenario"] = scenario
    (dest / "request.json").write_text(json.dumps(request, indent=2), encoding="utf8")
    payload = dest / "payload.zip"
    subprocess.run(
        [
            "git",
            "archive",
            "--format=zip",
            "--output",
            payload,
            "HEAD",
            "--",
            "src/aisc",
            "packaging/artifact.py",
            "scripts/acceptance/collect_evidence.py",
            "scripts/acceptance/verify-install.ps1",
        ],
        cwd=ROOT,
        check=True,
    )
    with zipfile.ZipFile(payload, "a", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(dest / "request.json", "request.json")
        bundle.write(HERE / "p01-run.ps1", "run.ps1")
        bundle.write(HERE / "p01.py", "p01.py")
        if scenario == "P02":
            bundle.write(HERE / "p02.py", "p02.py")


def guest_events(report):
    # Only accept the fixed probe vocabulary and bounded numeric measurements.
    formats = (
        r"id [1-9] (?:usage|network|conversation|version|session\.open) ok (?:True|False)",
        r"(?:serve|standalone) expected (?:0|7|130) actual -?[0-9]{1,10} "
        r"typed [0-9]{1,6} paste [0-9]{1,6} complete [0-9]{1,6} bytes [0-9]{1,9}",
        r"exec_start -> sent\(us\) [0-9]{1,9} sent -> first reply\(us\) -?[0-9]{1,9}",
        r"usage workspaces [0-9]{1,6} live (?:True|False) direct (?:True|False) "
        r"empty (?:True|False) version match (?:True|False)",
        r"usage=live mode=direct history=empty version= [0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}",
        r"explicit UTF8 LF readback exact 39 bytes",
        r"EOF unique result IDs 1-9, 3 PTY exits, serve=0",
    )
    for line in report.get("events", []):
        if isinstance(line, str) and any(re.fullmatch(pattern, line) for pattern in formats):
            yield line


def verify_events(events, proof):
    # Concurrent CLI replies can arrive in any order. Every expected event must occur once.
    commands = ["usage", "network", "conversation", "version", "conversation", "conversation"]
    commands.extend(["session.open"] * 3)
    required = {f"id {i} {cmd} ok True" for i, cmd in enumerate(commands, 1)}
    required.update({
        f"exec_start -> sent(us) {proof['dispatch_us']} sent -> first reply(us) {proof['overlap_us']}",
        "usage workspaces 1 live True direct True empty True version match True",
        "explicit UTF8 LF readback exact 39 bytes",
        "EOF unique result IDs 1-9, 3 PTY exits, serve=0",
    })
    for channel in ("serve", "standalone"):
        for code in proof[channel]:
            prefix = f"{channel} expected {code} actual {code} typed 1 paste 1 complete 1 bytes "
            matches = [e for e in events if e.startswith(prefix) and int(e[len(prefix):]) > 0]
            if len(matches) != 1:
                raise ValueError("missing or duplicate PTY event")
            required.add(matches[0])
    versions = [e for e in events if e.startswith("usage=live mode=direct history=empty version= ")]
    if len(versions) != 1 or len(events) != len(required) + 1 or set(events) != required.union(versions):
        raise ValueError("incomplete guest log")


def collect(dest, report, host_failed=False):
    expected = json.loads((dest / "request.json").read_bytes())
    if report["request"] != expected:
        raise ValueError("different request")
    if expected.get("scenario") == "P02":
        from p02 import collect_p02

        return collect_p02(dest, expected, report, host_failed)
    stage = report["stage"]
    if stage not in (
        "console",
        "probe",
        "postcheck",
        "identity",
        "fixture",
        "fanout",
        "input",
        "serve",
        "standalone",
        "cleanup",
        "done",
    ):
        raise ValueError("invalid stage")
    clean = dict(request=expected, stage=stage, status="FAIL")
    events = list(guest_events(report))
    if report["status"] == "PASS" and not host_failed:
        for field, length in (("commit", 40), ("installer", 64), ("image", 64)):
            if report[field] != expected[field] or not re.fullmatch("[0-9a-f]{%d}" % length, report[field]):
                raise ValueError("invalid digest")
            clean[field] = report[field]
        proof = report["checks"]
        required = dict(
            ids=list(range(1, 10)),
            live=True,
            direct=True,
            empty=True,
            utf8_bytes=39,
            serve=[0, 7, 130],
            standalone=[0, 7, 130],
            input_count=6,
            paste_count=6,
            tails=4,
            cleanup=True,
        )
        for key in ("dispatch_us", "overlap_us"):
            value = proof[key]
            if type(value) is not int or not 0 <= value < 60000000:
                raise ValueError("invalid timing")
            required[key] = value
        if (
            stage != "done"
            or not proof["overlap_us"]
            or json.dumps(proof, sort_keys=True) != json.dumps(required, sort_keys=True)
        ):
            raise ValueError("incomplete proof")
        verify_events(events, required)
        clean.update(status="PASS", checks=required)
    else:
        reason = report.get("reason")
        if reason in (
            "usage",
            "typed",
            "paste",
            "no measurable overlap",
            "unexpected ID",
            "unexpected frame",
            "unexpected or late PTY",
            "docker events EOF",
            "EOF timeout",
            "incomplete drain",
            "ReadFile",
            "cleanup",
            "installation",
            "original Fresh",
            "original image",
            "installer name",
            "fanout data",
            "UTF8 readback",
            "malformed response",
            "serve EOF",
            "PTY content/status",
            "early EOF",
            "timeout",
            "Empty",
            "TimeoutExpired",
            "runtime isolation",
            "scope dirs",
            "serve banner",
            "session identity",
            "container id",
            "artifact digests",
            "CalledProcessError",
        ):
            clean["reason"] = reason
        elif isinstance(reason, str) and reason.startswith(("duplicate ID ", "command/status ID ")):
            clean["reason"] = "duplicate" if reason.startswith("duplicate") else "mismatched response"
        else:
            clean["reason"] = "host or task failed" if host_failed else "probe failed"
    with (dest / "audit.txt").open("x", encoding="utf8") as log:
        print("P01", clean["status"], stage, clean.get("reason", ""), file=log)
        for event in events:
            print("guest", event, file=log)
        for key, value in clean.get("checks", {}).items():
            print(key, value, file=log)
    with (dest / "result.json").open("x", encoding="utf8") as output:
        json.dump(clean, output, indent=2)
    print("P01", clean["status"], stage)
    return clean["status"] == "PASS"


if __name__ == "__main__":
    action, directory, *args = sys.argv[1:]
    if action == "pack":
        pack(Path(directory), *args)
    elif action in ("collect", "failed"):
        try:
            sys.exit(0 if collect(Path(directory), json.load(sys.stdin), action == "failed") else 1)
        except (ValueError, KeyError, TypeError, OSError):
            sys.exit("Invalid or missing guest evidence")
    else:
        sys.exit("Unknown action")
