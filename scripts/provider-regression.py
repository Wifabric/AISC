"""D-43 provider regression. AISC_RESUME_BUNDLE points at Linux x64 downloads."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
ENGINES = ("claude", "codex")
MODES = ("direct", "route")
QUICK = ("healthy", "timeout", "recovered")
BASE = {"healthy": "logged-in", "timeout": "unreachable", "logged-out": "logged-out", "expired": "expired"}
DISPATCH = {
    "official-retry": [(9, "official", 503), (9, "official", 200)],
    "cold": [(10, "a", 200), (20, "a", 200)],
    "hot": [(11, "b", 200), (21, "b", 200)],
    "failure": [(12, "b", 503)],
    "exhaustion": [(22, "b", 503), (22, "a", 503)],
}


def scenario(engine, version, mode, case, expected):
    return dict(engine=engine, version=version, mode=mode, case=case, base=case in BASE,
                login=BASE.get(case, "logged-in"), expected=expected, actual="-", requests=[], count=0,
                turn="not-run", control="-", official="-", auth="-", session="-",
                ms=0, status="BLOCKED", error="bundle")


def docker(bundle, script, *args):
    cmd = ["docker", "run", "--rm", "--network=none", "--pull=never", "--platform=linux/amd64"]
    for host in ("chatgpt.com", "api.openai.com", "api.anthropic.com"):
        cmd.extend(["--add-host", f"{host}:127.0.0.1"])
    for src, target in (
        (bundle, "/bundle"), ("container", "/product"),
        ("container/aisc-cc-provider", "/usr/local/bin/aisc-cc-provider"),
        ("container/lib", "/usr/local/bin/lib"), ("tests/integration/docker", "/tests"),
        ("config/versions.env", "/versions.env"),
        ("src/aisc/application/topic_conversation.py", "/topic_conversation.py"),
    ):
        cmd.extend(["-v", f"{ROOT / src}:{target}:ro"])
    return cmd + ["--entrypoint", "python3", "super-claude:latest", "-u", f"/tests/{script}.py", *args]


def record(row, point):
    requests = point["requests"]
    if (not isinstance(requests, list) or any(
            not isinstance(event, list) or len(event) != 4
            or type(event[0]) is not int or event[1] not in ("main", "aux")
            or event[2] not in ("a", "b", "x", "official") or event[3] not in (200, 503)
            for event in requests)
            or type(point["ms"]) is not int or point["ms"] < 0
            or point["official"] not in ("none", "visited", "timeout")
            or point["control"] not in ("ok", "timeout", "invalid")
            or any(type(point[k]) is not bool for k in ("completed", "session", "auth"))):
        raise ValueError("invalid observation")
    row.update(turn="complete" if point["completed"] else "incomplete", ms=point["ms"],
               auth=point["auth"], session=point["session"],
               requests=requests, count=len(requests), official=point["official"], control=point["control"])
    row["actual"] = ",".join(f"{e[2]}:{e[3]}" for e in requests if e[1] == "main")
    case = row["case"]
    turns = {"timeout": [2], "recovered": [3, 4]}.get(case, [1])
    expected = DISPATCH.get(case, [(n, "b", 200) for n in turns])
    if case == "failure" and row["mode"] == "route":
        expected = expected + [(12, "a", 200)]
    allowed = {node for _, node, _ in expected}
    main = [event for event in requests if event[1] == "main"]
    if case not in DISPATCH and point["control"] != ("timeout" if case == "timeout" else "ok"):
        row.update(status="ERROR", error="control")
    elif not point["auth"]:
        row.update(status="FAIL", error="credential")
    elif (case != "official-retry" and point["official"] != "none") or any(e[2] not in allowed for e in requests):
        row.update(status="FAIL", error="receiver")
    elif main != [[n, "main", node, status] for n, node, status in expected]:
        row.update(status="FAIL", error="main-request")
    elif not point["completed"] or not point["session"]:
        row.update(status="FAIL", error="session")
    else:
        row.update(status="PASS", error="-")


def observe(cmd, rows):
    start = time.monotonic()
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=420)
        points = [json.loads(line[6:]) for line in result.stdout.splitlines() if line.startswith(b"POINT ")]
        if result.returncode == 125:
            status, error = "BLOCKED", "docker"
        elif [(o["engine"], o["mode"], o["case"]) for o in points] != [
                (r["engine"], r["mode"], r["case"]) for r in rows[:len(points)]]:
            status, error = "ERROR", "incomplete"
        else:
            for row, point in zip(rows, points):
                try:
                    record(row, point)
                except (ValueError, KeyError, TypeError):
                    row.update(status="ERROR", error="fixture")
            failed = any(r["status"] in ("FAIL", "ERROR") for r in rows)
            if result.returncode and not failed and len(points) == len(rows):
                rows[-1].update(status="ERROR", error="execution")
            for row in rows[len(points):]:
                if failed:
                    row.update(status="BLOCKED", error="prior-failure")
                elif result.returncode and b"AssertionError" in result.stderr:
                    row.update(status="FAIL", error="assertion", turn="incomplete")
                    failed = True
                else:
                    row.update(status="ERROR", error="incomplete")
            return
    except FileNotFoundError:
        status, error = "BLOCKED", "docker"
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        status, error = "ERROR", "execution"
    for row in rows:
        row.update(status=status, error=error, ms=round(1000 * (time.monotonic() - start)))


def suite(row, cmd, check, cwd=ROOT, **env):
    """Only a validated completion record counts. Never publish subprocess logs."""
    start = time.monotonic()
    try:
        environment = {**os.environ, **env}
        environment.pop("PYTEST_ADDOPTS", None)
        result = subprocess.run(cmd, cwd=cwd, env=environment, capture_output=True, timeout=600)
        if result.returncode == 125 or any(message in result.stderr for message in (
                b"No module named pytest", b"MODULE_NOT_FOUND", b"Executable doesn't exist")):
            row.update(status="BLOCKED", error="dependency")
        elif result.returncode:
            screen_timeout = (row["case"] == "continuity" and (
                b"Error: timeout:" in result.stderr or
                (b"locator.waitFor: Timeout" in result.stderr and b".xterm-rows" in result.stderr)))
            assertion = (b"AssertionError" in result.stderr + result.stdout or screen_timeout
                         or re.search(rb'"numFailedTests":\s*[1-9]', result.stdout))
            row.update(status="FAIL" if assertion else "ERROR", error="assertion" if assertion else "execution",
                       turn="incomplete")
            if screen_timeout:
                row["error"] = "continuity-timeout"
        else:
            check(row, result.stdout.decode("utf-8"), result.stderr.decode("utf-8", "replace"))
    except FileNotFoundError:
        row.update(status="BLOCKED", error="dependency")
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        row.update(status="ERROR", error="execution")
    row["ms"] = round(1000 * (time.monotonic() - start))


def native(row, log, _stderr):
    turns = re.findall(r"(?m)^TURN (claude|codex) (a|b|official) (\d+)\s*$", log)
    if not turns:
        raise ValueError("missing turns")
    expected = row["expected"].split(",")
    engines = ["claude"] * 3 + ["codex"] * 10 if row["case"] == "native-switch" else [row["engine"]] * 2
    row.update(actual=",".join(node for _, node, _ in turns), count=sum(int(n) for _, _, n in turns),
               requests=turns, turn="complete")
    if turns == [(agent, node, "1") for agent, node in zip(engines, expected, strict=True)]:
        row.update(status="PASS", error="-")
    else:
        row.update(status="FAIL", error="main-request")


UI = {
    "refresh": ("reaches login guidance on first confirmation", 8),
    "busy": (r"protects a split in the background \((busy|unknown|stale|cancel)\)", 4),
    "partial": (r"protects a split in the background \(partial\)", 1),
    "unknown": ("checks the actual provider after a transport failure", 3),
    "resume-confirm": ("confirms and resumes", 4),
}
NATIVE_UI = {
    "native-resume": ("nativeProviderResume", "a,official,b,a,official,b,a,a"),
    "legacy": ("nativeLegacyCodex", "official,official,a,official,a,b,a"),
}


def vitest(row, log, stderr):
    data = json.loads(log)
    case = row["case"]
    required = UI[case][1] if case in UI else 2
    if data["success"] is not True or data["numPassedTests"] != required:
        raise ValueError("required Workbench tests missing")
    if case in NATIVE_UI:
        turns = re.findall(r"(?m)^PROVIDER (claude|codex) (\d+) (official|a|b)\s*$", stderr)
        row.update(requests=turns, count=len(turns), actual=",".join(t[2] for t in turns))
        ids = ([("claude", 3), ("codex", 5)] if case == "native-resume" else [("codex", 4), ("codex", 3)])
        if row["actual"] != row["expected"] or [(a, n) for a, n, _ in turns] != [
                (agent, str(i)) for agent, count in ids for i in range(1, count + 1)]:
            row.update(status="FAIL", error="main-request")
            return
    else:
        row.update(actual=f"{required} checks")
    row.update(status="PASS", error="-", turn="complete")


def workbench(rows, bundle):
    root = ROOT / "workbench"
    for case in (*UI, *NATIVE_UI):
        row = rows[case]
        cmd = ["node", "node_modules/vitest/vitest.mjs", "run", "--reporter=json"]
        if case in UI:
            cmd.extend(["-t", UI[case][0]])
            test = "ccSwitchUiTab"
            row["expected"] = f"{UI[case][1]} checks"
        else:
            test, row["expected"] = NATIVE_UI[case]
        cmd.append(f"src/features/ccswitch/__tests__/{test}.test.ts")
        suite(row, cmd, vitest, root, AISC_RESUME_BUNDLE=str(bundle), AISC_PROVIDER_REPORT="1")
    script = "src/features/terminal/__tests__/nativeContinuity.mjs"
    for case, expected in (("exchange-keys", "4 rejected identities"), ("isolation", "8+4 turns"),
                           ("continuity", "18+4 turns")):
        row = rows[case]
        row["expected"] = expected
        cmd = ["node", script] + ([] if case == "continuity" else ["--" + case])
        if (root / script).is_file():
            suite(row, cmd, continuity, root, AISC_RESUME_BUNDLE=str(bundle))
        else:
            row.update(error="continuity-script")


def continuity(row, log, _stderr):
    if row["case"] == "exchange-keys":
        if (not log.rstrip().endswith("exchange-keys PASS")
                or any(f"{workspace} swapped identities detected [ 'claude', 'codex' ]" not in log
                       for workspace in ("main", "other"))):
            raise ValueError("missing identity controls")
        row.update(actual="4 rejected identities", status="PASS", turn="complete", error="-")
        return
    if row["case"] == "isolation":
        if (not log.rstrip().endswith("isolation PASS")
                or any(f"{agent} paused: no PTY bytes or arrivals" not in log for agent in ENGINES)):
            raise ValueError("missing input pause evidence")
        main, peer = json.loads(log.rsplit("isolation arrivals ", 1)[1].splitlines()[0])
        expected = [[["claude", "a", 11], ["codex", "a", 21], ["claude", "a", 31], ["claude", "a", 41],
                     ["claude", "a", 73], ["claude", "b", 74], ["codex", "a", 83], ["codex", "b", 84]],
                    [["claude", "a", 51], ["codex", "a", 61], ["claude", "a", 52], ["codex", "a", 62]]]
        if [main, peer] != expected:
            raise ValueError("missing isolation turns")
        row.update(actual="8+4 turns", count=12, requests=main + peer, status="PASS", turn="complete", error="-")
        return
    # T16 prints the two received arrays only after comparing the live
    # workspace reports with the exact ordered requests, including Ctrl+C.
    if not log.rstrip().endswith("\nnative continuity PASS") or "arrivals " not in log:
        raise ValueError("incomplete continuity probe")
    arrivals = log.rsplit("arrivals ", 1)[1]
    turns = re.findall(r"\[\s*'(claude|codex)',\s*'(official|a|b)',\s*(\d+)\s*\]", arrivals)
    main = sum(int(n) < 50 for _, _, n in turns)
    row.update(actual=f"{main}+{len(turns)-main} turns", count=len(turns), requests=turns, turn="complete")
    if row["actual"] != row["expected"] or len({n for _, _, n in turns}) != 22:
        row.update(status="FAIL", error="main-request")
        return
    row.update(status="PASS", error="-")


def same_name(row, log, _stderr):
    if not re.search(r"(?m)^1 passed in ", log):
        raise ValueError("same-name switch missing")
    row.update(status="PASS", actual="both logins retained", turn="complete", error="-")


def cleanup(row):
    start = time.monotonic()
    row.update(expected="0,77,0", error="docker")
    container = None
    try:
        cmd = ["docker", "create", "--pull=never", "--network=none", "--platform=linux/amd64",
               "-v", f"{ROOT / 'container'}:/product:ro",
               "-v", f"{ROOT / 'tests/integration/docker'}:/tests:ro",
               "--entrypoint", "python3", "super-claude:latest", "/tests/replay_provider_cleanup.py"]
        result = subprocess.run(cmd, capture_output=True, timeout=60)
        if result.returncode:
            return
        cid = result.stdout.strip().decode("ascii")
        if not re.fullmatch("[0-9a-f]{64}", cid):
            raise ValueError("invalid container ID")
        container = cid
        exits = []
        for i, expected in enumerate((0, 77, 0)):
            run = subprocess.run(["docker", "start", "-a", container], capture_output=True, timeout=60)
            exits.append(str(run.returncode))
            row.update(actual=",".join(exits))
            if run.returncode != expected or run.stdout.strip() != f"CLEAN {i}".encode():
                row.update(status="FAIL" if b"AssertionError" in run.stderr else "ERROR", error="cleanup")
                return
        row.update(status="PASS", turn="complete", error="-")
    except FileNotFoundError:
        row.update(status="BLOCKED", error="docker")
    except (OSError, subprocess.SubprocessError, ValueError):
        row.update(status="ERROR", error="execution")
    finally:
        if container:
            try:
                subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60, check=True)
            except (OSError, subprocess.SubprocessError):
                row.update(status="ERROR", error="container-cleanup")
        row["ms"] = round(1000 * (time.monotonic() - start))


def write_report(folder, scope, rows):
    folder.mkdir(exist_ok=True, parents=True)
    status = next(s for s in ("ERROR", "FAIL", "BLOCKED", "PASS") if any(r["status"] == s for r in rows))
    report = dict(scope=scope, status=status, scenarios=rows)
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    columns = list(rows[0])
    lines = [f"# Provider regression · {scope} · {status}", "", " | ".join(columns),
             " | ".join(["---"] * len(columns))]
    lines += [" | ".join(str(row[key]) for key in columns) for row in rows]
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"provider regression {scope} {status}")
    return 0 if status == "PASS" else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=ENGINES)
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--full", action="store_true")
    options = parser.parse_args(argv)
    if options.full and (options.engine or options.mode):
        parser.error("--full requires both engines and modes")
    scope = "full" if options.full else "targeted" if options.engine or options.mode else "quick"
    folder = options.output or ROOT / ".tools/provider-regression" / scope
    pins = dict(line.split("=", 1) for line in (ROOT / "config/versions.env").read_text(
        encoding="utf-8").splitlines() if line.startswith(("CLAUDE_CODE_VERSION=", "CODEX_VERSION=", "CC_SWITCH_VERSION=")))
    versions = {"codex": pins["CODEX_VERSION"], "claude": pins["CLAUDE_CODE_VERSION"]}
    bundle = Path(os.environ.get("AISC_RESUME_BUNDLE") or ROOT / "container/downloads").resolve()
    available = all((bundle / f).is_file() for f in (
        "cc-switch-cli-{CC_SWITCH_VERSION}-linux-x64-musl.tar.gz".format(**pins),
        "claude-code-linux-x64-{CLAUDE_CODE_VERSION}.tgz".format(**pins),
        "codex-linux-x64-{CODEX_VERSION}-linux-x64.tgz".format(**pins),
    ))
    rows = []
    for engine in ENGINES:
        for mode in MODES:
            if options.engine not in (None, engine) or options.mode not in (None, mode):
                continue
            group = [scenario(engine, versions[engine], mode, case, "b") for case in QUICK]
            if available:
                workspace = "w1" if mode == "direct" else "w2"
                observe(docker(bundle, "replay_provider_isolation", engine, mode, workspace), group)
            rows.extend(group)
            if options.full:
                cases = {"logged-out": "b", "expired": "b", "cold": "a,a", "hot": "b,b",
                         "failure": "b:503" if mode == "direct" else "b:503,a:200", "migration": "b,b"}
                if mode == "direct":
                    cases["official-retry"] = "official:503,official:200"
                else:
                    cases["exhaustion"] = "b:503,a:503"
                special = {case: scenario(engine, versions[engine], mode, case, expected)
                           for case, expected in cases.items()}
                rows.extend(special.values())
                if available:
                    for case in ("logged-out", "expired"):
                        observe(docker(bundle, "replay_provider_isolation", engine, mode, workspace, case),
                                [special[case]])
                    if mode == "direct":
                        observe(docker(bundle, "replay_provider_dispatch", engine, "control"),
                                [special["official-retry"]])
                    observe(docker(bundle, "replay_provider_dispatch", engine, mode),
                            [special[k] for k in ("cold", "hot", "failure", "exhaustion") if k in special])
                    suite(special["migration"], docker(bundle, "replay_provider_migration", engine,
                          "routing" if mode == "route" else "direct"), native)
    if options.full:
        extra = {case: scenario("both", f"claude {versions['claude']}, codex {versions['codex']}", "direct", case, "contract")
                 for case in ("native-switch", *NATIVE_UI, *UI, "same-name", "cleanup", "continuity", "isolation", "exchange-keys")}
        for case, agent in (("legacy", "codex"), ("cleanup", "codex"), ("busy", "claude"),
                            ("partial", "claude"), ("unknown", "claude")):
            extra[case].update(engine=agent, version=versions[agent])
        rows.extend(extra.values())
        if available:
            switch = extra["native-switch"]
            switch["expected"] = "b,official,b,b,official,official,official,official,b,b,b,official,official"
            suite(switch, docker(bundle, "replay_native_switch"), native)
            extra["same-name"]["expected"] = "both logins retained"
            suite(extra["same-name"], [sys.executable, "-m", "pytest", "-q", "--disable-warnings",
                  "tests/test_cc_switch_provider_adapter.py::SwitchTests::test_switch_to_official_keeps_a_real_login"],
                  same_name)
            cleanup(extra["cleanup"])
            workbench(extra, bundle)
    return write_report(folder, scope, rows)


if __name__ == "__main__":
    sys.exit(main())
