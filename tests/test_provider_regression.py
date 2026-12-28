"""D-43. Exercise the public scheduler without a live Docker engine."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/provider-regression.py"


def test_missing_bundle_blocks_every_selected_point_and_redacts_paths(tmp_path):
    secret = "fixture-private-bundle"
    result = subprocess.run(
        [sys.executable, str(CLI), "--engine", "codex", "--mode", "route", "--output", str(tmp_path)],
        env={**os.environ, "AISC_RESUME_BUNDLE": str(tmp_path / secret)},
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    report = (tmp_path / "report.json").read_text(encoding="utf-8")
    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert secret not in report + markdown + result.stdout + result.stderr
    rows = json.loads(report)["scenarios"]
    assert [(r["engine"], r["mode"], r["case"], r["status"]) for r in rows] == [
        ("codex", "route", case, "BLOCKED") for case in ("healthy", "timeout", "recovered")
    ]
    assert "BLOCKED" in markdown and "bundle" in markdown



@pytest.fixture
def schedule(tmp_path, monkeypatch):
    main = runpy.run_path(str(CLI))["main"]
    monkeypatch.setenv("AISC_RESUME_BUNDLE", str(tmp_path))
    for pattern in ("cc-switch-cli-{}-linux-x64-musl.tar.gz", "claude-code-linux-x64-{}.tgz",
                    "codex-linux-x64-{}-linux-x64.tgz"):
        key = {"cc": "CC_SWITCH", "claude": "CLAUDE_CODE", "codex": "CODEX"}[pattern.split("-")[0]]
        version = next(line.split("=")[1] for line in (ROOT / "config/versions.env").read_text().splitlines()
                       if line.startswith(key + "_VERSION="))
        (tmp_path / pattern.format(version)).touch()

    def invoke(runner, *options):
        monkeypatch.setattr(subprocess, "run", runner)
        code = main(["--output", str(tmp_path), *options])
        report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
        assert "private-secret" not in str(report) + (tmp_path / "report.md").read_text(encoding="utf-8")
        return code, report
    return invoke


def observations(engine, mode):
    for i, case in enumerate(("healthy", "timeout", "recovered"), start=1):
        requests = [[i, "main", "b", 200], [i, "aux", "b", 200]]
        if case == "recovered":
            requests.append([4, "main", "b", 200])
        yield dict(engine=engine, mode=mode, case=case, requests=requests, auth=True, session=True,
                   completed=True, official="none", control="timeout" if i == 2 else "ok", ms=34)


def result(cmd, points, code=0):
    log = "private-secret\n" + "".join("POINT " + json.dumps(p) + "\n" for p in points)
    return subprocess.CompletedProcess(cmd, code, stdout=log.encode(), stderr=b"private-secret")


def test_quick_runs_three_consecutive_probes_in_each_of_four_fresh_offline_containers(schedule):
    calls = []

    def docker(cmd, **kwargs):
        assert cmd[:3] == ["docker", "run", "--rm"]
        assert "--network=none" in cmd and "--pull=never" in cmd
        assert all(cmd[i + 1].endswith(":ro") for i, part in enumerate(cmd) if part == "-v")
        engine, mode, workspace = cmd[-3:]
        calls.append((engine, mode))
        return result(cmd, observations(engine, mode))

    code, report = schedule(docker)
    assert code == 0 and report["scope"] == "quick"
    assert calls == [("claude", "direct"), ("claude", "route"), ("codex", "direct"), ("codex", "route")]
    assert len(report["scenarios"]) == 12
    assert all(r["status"] == "PASS" and r["version"] for r in report["scenarios"])


@pytest.mark.parametrize(("change", "expected"), [
    (dict(requests=[[2, "main", "b", 200]] * 2), "FAIL"),
    (dict(requests=[[2, "main", "b", 200], [2, "aux", "official", 200]]), "FAIL"),
    (dict(requests=[[1, "main", "b", 200]]), "FAIL"),
    (dict(session=False), "FAIL"), (dict(completed=False), "FAIL"), (dict(auth=False), "FAIL"),
    (dict(official="timeout"), "FAIL"), (dict(control="ok"), "ERROR"),
    (dict(requests=[[2, "main", "private-secret", 200]]), "ERROR"),
])
def test_one_bad_observation_invalidates_result(schedule, change, expected):
    def replay(cmd, **kwargs):
        points = list(observations("codex", "direct"))
        points[1].update(change)
        return result(cmd, points)
    code, report = schedule(replay, "--engine", "codex", "--mode", "direct")
    assert code != 0 and report["status"] == expected
    assert report["scenarios"][1]["status"] == expected
    if change.get("official"):
        assert report["scenarios"][1]["official"] == "timeout"


def test_release_always_requires_fresh_unfiltered_full_run(monkeypatch):
    calls = []

    def probe(cmd, **kwargs):
        calls.append(cmd)
        if "provider-regression.py" in str(cmd):
            return subprocess.CompletedProcess(cmd, 0, b"provider regression targeted PASS")
        if "docker" == cmd[0]:
            return subprocess.CompletedProcess(cmd, 0, ("native route PASS " + cmd[-1].split()[-1]).encode())
        return subprocess.CompletedProcess(cmd, 0, b"1 passed")

    monkeypatch.setattr(subprocess, "run", probe)
    with pytest.raises(SystemExit):
        runpy.run_path(str(ROOT / "scripts/release-runtime.py"))["main"]()
    assert any(cmd[1:] == ["scripts/provider-regression.py", "--full"] for cmd in calls)


def test_full_plan_counts_overlapping_points_once_and_never_drops_missing_specials(tmp_path):
    result = subprocess.run([sys.executable, str(CLI), "--full", "--output", str(tmp_path)],
                            env={**os.environ, "AISC_RESUME_BUNDLE": str(tmp_path)}, capture_output=True)
    assert result.returncode
    rows = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["scenarios"]
    assert all(r["status"] == "BLOCKED" for r in rows)
    for engine in ("claude", "codex"):
        for mode in ("direct", "route"):
            group = [r for r in rows if r["engine"] == engine and r["mode"] == mode]
            assert [(r["case"], r["login"]) for r in group if r["base"]] == [
                ("healthy", "logged-in"), ("timeout", "unreachable"),
                ("logged-out", "logged-out"), ("expired", "expired")]
            assert {"recovered", "cold", "hot", "failure", "migration"} <= {r["case"] for r in group}
            if mode == "route":
                assert "exhaustion" in {r["case"] for r in group}
    assert {"official-retry", "native-switch", "native-resume", "legacy", "refresh", "same-name", "busy",
            "partial", "unknown", "cleanup", "continuity", "isolation", "exchange-keys"} <= {r["case"] for r in rows}


def test_full_probes_absent_and_expired_native_login_separately(schedule):
    def replay(cmd, **kwargs):
        if "/tests/replay_provider_isolation.py" in cmd and cmd[-1] in ("expired", "logged-out"):
            engine, mode, _, case = cmd[-4:]
            point = next(observations(engine, mode))
            point["case"] = case
            return result(cmd, [point])
        return result(cmd, [], 125)
    code, report = schedule(replay, "--full")
    assert code != 0
    assert len([r for r in report["scenarios"] if r["base"] and r["status"] == "PASS"]) == 8


def test_dispatch_retains_failed_turn_and_official_auxiliary_without_touching_control(schedule):
    def docker(cmd, **kwargs):
        if "/tests/replay_provider_dispatch.py" not in cmd:
            return result(cmd, [], 125)
        engine, mode = cmd[-2:]
        point = next(observations(engine, "direct"))
        if mode == "control":
            return result(cmd, [dict(point, case="official-retry", requests=[
                [9, "main", "official", 503], [9, "main", "official", 200]])])
        return result(cmd, [dict(point, mode=mode, case="cold", completed=False, requests=[
            [10, "main", "a", 200], [9, "aux", "official", 200]])], 1)
    code, report = schedule(docker, "--full")
    assert code != 0
    data = {row["case"]: row for row in report["scenarios"] if row["mode"] == "direct"}
    assert data["official-retry"]["status"] == "PASS"
    assert data["cold"]["status"] == "FAIL"
    assert data["cold"]["requests"] == [[10, "main", "a", 200], [9, "aux", "official", 200]]
    assert data["hot"]["status"] != "PASS"


def test_native_replays_require_next_turn_receiver_and_exact_count(schedule):
    def replay(cmd, **kwargs):
        if "/tests/replay_provider_migration.py" not in cmd:
            return result(cmd, [], 125)
        agent, mode = cmd[-2:]
        log = f"TURN {agent} b 1\nTURN {agent} b {1 if mode == 'direct' else 2}\n".encode()
        return subprocess.CompletedProcess(cmd, 0, log, b"")
    _, report = schedule(replay, "--full")
    assert [r["status"] for r in report["scenarios"] if r["case"] == "migration"] == [
        "PASS", "FAIL", "PASS", "FAIL"]


def test_missing_or_skipped_workbench_assertions_are_not_release_evidence(schedule):
    def run(cmd, **kwargs):
        if cmd[0] != "node":
            return result(cmd, [], 125)
        return subprocess.CompletedProcess(cmd, 0, b'{"success":true,"numPassedTests":0}', b"")
    code, report = schedule(run, "--full")
    assert code != 0
    for case in ("native-resume", "legacy", "refresh", "busy", "partial", "unknown"):
        row, = [r for r in report["scenarios"] if r["case"] == case]
        assert row["status"] == "ERROR"


def test_cleanup_restarts_the_same_isolated_container_and_rejects_an_unobserved_crash(schedule):
    starts = []
    container = "a" * 64

    def run(cmd, **kwargs):
        if cmd[:2] == ["docker", "create"]:
            assert "--network=none" in cmd and "--pull=never" in cmd
            return subprocess.CompletedProcess(cmd, 0, container.encode(), b"")
        if cmd[:2] == ["docker", "start"]:
            assert cmd[-1] == container
            starts.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, b"private-secret", b"")
        if cmd[:2] == ["docker", "rm"]:
            assert cmd[-1] == container
            return result(cmd, [])
        return result(cmd, [], 125)

    _, report = schedule(run, "--full")
    row, = [r for r in report["scenarios"] if r["case"] == "cleanup"]
    assert starts and row["status"] != "PASS"


def test_full_success_has_all_sixteen_base_cases_and_no_skipped_specials(schedule, monkeypatch):
    """Replay the public command outputs, including independently specified receiver order."""
    exists = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda p: p.name == "nativeContinuity.mjs" or exists(p))
    boots = iter((0, 1, 2))

    def run(cmd, **kwargs):
        if cmd[0] == sys.executable:
            return subprocess.CompletedProcess(cmd, 0, b"1 passed in 0.01s", b"")
        if cmd[:2] == ["docker", "create"]:
            return subprocess.CompletedProcess(cmd, 0, b"a" * 64, b"")
        if cmd[:2] == ["docker", "start"]:
            index = next(boots)
            return subprocess.CompletedProcess(cmd, [0, 77, 0][index], f"CLEAN {index}".encode(), b"")
        if cmd[:2] == ["docker", "rm"]:
            return result(cmd, [])
        if cmd[0] == "node":
            if cmd[-1] == "--exchange-keys":
                log = "".join(f"{ws} swapped identities detected [ 'claude', 'codex' ]\n" for ws in ("main", "other"))
                return subprocess.CompletedProcess(cmd, 0, (log + "exchange-keys PASS").encode(), b"")
            if cmd[-1] == "--isolation":
                log = "".join(f"{engine} paused: no PTY bytes or arrivals\n" for engine in ("claude", "codex"))
                turns = [[["claude", "a", 11], ["codex", "a", 21], ["claude", "a", 31], ["claude", "a", 41],
                         ["claude", "a", 73], ["claude", "b", 74], ["codex", "a", 83], ["codex", "b", 84]],
                        [["claude", "a", 51], ["codex", "a", 61], ["claude", "a", 52], ["codex", "a", 62]]]
                log += "isolation arrivals " + json.dumps(turns) + "\nisolation PASS"
                return subprocess.CompletedProcess(cmd, 0, log.encode(), b"")
            if cmd[-1].endswith("nativeContinuity.mjs"):
                arrivals = [[engine, node, n] for engine, turns in (
                    ("claude", [11, 19, 12, 13, 14, 15, 16, 31, 32, 33, 41, 51, 52]),
                    ("codex", [21, 29, 22, 23, 24, 25, 26, 61, 62])
                ) for n in turns for node in ["official" if n in (13, 23, 32) else "b" if n in (14, 24, 33) else "a"]]
                return subprocess.CompletedProcess(cmd, 0, f"arrivals {arrivals}\nnative continuity PASS".encode(), b"")
            events = []
            if cmd[-1].endswith("nativeProviderResume.test.ts"):
                events = [("claude", "a official b"), ("codex", "a official b a a")]
            elif cmd[-1].endswith("nativeLegacyCodex.test.ts"):
                events = [("codex", "official official a official"), ("codex", "a b a")]
            if events:
                passed = 2
            else:
                passed = next(n for keyword, n in (("guidance", 8), ("busy", 4), ("partial", 1),
                                                   ("transport", 3), ("confirms", 4)) if keyword in cmd[-2])
            stderr = "".join(f"PROVIDER {engine} {i} {node}\n" for engine, nodes in events
                             for i, node in enumerate(nodes.split(), 1))
            return subprocess.CompletedProcess(cmd, 0, json.dumps(dict(success=True, numPassedTests=passed)).encode(),
                                               stderr.encode())
        if "/tests/replay_provider_isolation.py" in cmd:
            agent, mode, _, *state = cmd[cmd.index("/tests/replay_provider_isolation.py") + 1:]
            points = list(observations(agent, mode))
            return result(cmd, [dict(points[0], case=state[0])] if state else points)
        if "/tests/replay_provider_dispatch.py" in cmd:
            agent, mode = cmd[-2:]
            sample = next(observations(agent, "direct" if mode == "control" else mode))
            routes = {"cold": [(10, "a", 200), (20, "a", 200)], "hot": [(11, "b", 200), (21, "b", 200)],
                      "failure": [(12, "b", 503)]}
            if mode == "control":
                routes = {"official-retry": [(9, "official", 503), (9, "official", 200)]}
            if mode == "route":
                routes["failure"].append((12, "a", 200))
                routes["exhaustion"] = [(22, "b", 503), (22, "a", 503)]
            return result(cmd, [dict(sample, case=case, requests=[[n, "main", node, status]
                                for n, node, status in turns]) for case, turns in routes.items()])
        if "/tests/replay_provider_migration.py" in cmd:
            log = f"TURN {cmd[-2]} b 1\n" * 2
        else:
            assert "/tests/replay_native_switch.py" in cmd
            log = "".join(f"TURN {agent} {node} 1\n" for agent, nodes in [
                ("claude", "b official b"), ("codex", "b official official official official b b b official official")
            ] for node in nodes.split())
        return subprocess.CompletedProcess(cmd, 0, log.encode(), b"")

    code, report = schedule(run, "--full")
    assert code == 0 and report["scope"] == "full"
    assert sum(row["base"] for row in report["scenarios"]) == 16
    assert all(row["status"] == "PASS" for row in report["scenarios"])


@pytest.mark.parametrize("failure", [
    b"Error: timeout: claude screen",
    b"locator.waitFor: Timeout 30000ms exceeded.\nwaiting for locator('.xterm-rows')",
])
def test_reconnect_screen_timeout_is_a_failed_continuity_probe(schedule, monkeypatch, failure):
    exists = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda p: p.name == "nativeContinuity.mjs" or exists(p))

    def run(cmd, **kwargs):
        if cmd[-1].endswith("nativeContinuity.mjs"):
            return subprocess.CompletedProcess(cmd, 1, b"private-secret", failure)
        return result(cmd, [], 125)

    _, report = schedule(run, "--full")
    row, = [r for r in report["scenarios"] if r["case"] == "continuity"]
    assert row["status"] == "FAIL"


@pytest.mark.parametrize("corruption", ["missing", "duplicate", "malformed", "exception"])
def test_partial_and_broken_executions_never_pass(schedule, corruption):
    def run(cmd, **kwargs):
        points = list(observations("claude", "direct"))
        if corruption == "exception":
            raise subprocess.TimeoutExpired("private-secret", 1)
        if corruption == "malformed":
            return subprocess.CompletedProcess(cmd, 0, b"POINT private-secret", b"")
        return result(cmd, points[:-1] if corruption == "missing" else points + points[-1:])

    code, report = schedule(run, "--engine", "claude", "--mode", "direct")
    assert code != 0 and report["status"] == "ERROR"


def test_a_continuity_pass_without_received_turns_cannot_substitute_for_the_two_workspaces(schedule, monkeypatch):
    exists = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda p: p.name == "nativeContinuity.mjs" or exists(p))

    def run(cmd, **kwargs):
        if cmd[-1].endswith("nativeContinuity.mjs"):
            return subprocess.CompletedProcess(cmd, 0, b"native continuity PASS", b"")
        return result(cmd, [], 125)

    _, report = schedule(run, "--full")
    row, = [r for r in report["scenarios"] if r["case"] == "continuity"]
    assert row["status"] == "ERROR"
