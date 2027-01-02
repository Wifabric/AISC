"""Replay anonymized reports at the same boundary used by release-final."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

status = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/acceptance/status.py"))
STEPS = ("build", "fresh", "reject_overwrite", "cancel_unchanged", "confirm_uninstall",
         "separate_install", "data_restore", "file_conflict", "rollback", "reject_downgrade", "alternate_directory")


def candidate(version):
    return dict(preview=1, version=version, commit="a"*40, sha256="b"*64, image_id="sha256:"+"c"*64,
                decision="PENDING", intervention="none", **dict.fromkeys(
                    ("source", "release", "fresh", "upgrade", "automation", "desktop", "manual", "recovery"), "PASS"))


@pytest.mark.parametrize("version,expected", [
    ("2.2.2-preview.1", "PENDING"), ("2.2.2", "PENDING"),
    ("2.2.3-preview.1", "BLOCKED"), ("2.2.3", "BLOCKED"), ("2.10.0-preview.1", "BLOCKED"),
])
def test_overwrite_only_counts_for_old_target(version, expected):
    assert status["summarize"](candidate(version)) == expected


@pytest.fixture
def replay():
    record = candidate("2.2.3-preview.1")
    del record["upgrade"]
    record.update(cli_version="0.4.0", run_id="123", run_attempt="1",
                  releases={"2.2.4": "d"*64})
    identity = dict(commit=record["commit"], install=dict(version=record["version"], sha256=record["sha256"]))
    full = dict(identity, suite="full", status="PASS", intervention="none", first_status="PASS",
                intervened=False, unmodified_pass=True, image={"id": record["image_id"]},
                checks=[dict(case=c, status="PASS") for c in status["cases"](True)])
    migration = dict(identity, suite="migration", status="PASS",
                     first_status="PASS", intervention="none", intervened=False,
                     previous_preview="NOT RUN", previous_reason="no applicable published preview",
                     higher_version="2.2.4", baseline_sha256={
                         "2.1.19": "c790ed32e2360964813500382f578952617cd76b7dd4a9344f39427fc82be60d",
                         "2.2.2": "2bfaff5e5f06076a1f72bbb30294fd490d29d95ddde7f519e7d85fe068cf45ca",
                         "2.2.4": "d"*64},
                     completed_baselines=[record["version"], "2.1.19", "2.2.2"],
                     cli_version="0.4.0", run_id="123", run_attempt="1",
                     checks=[dict(case=c, status="PASS") for c in STEPS])
    manual = dict(identity, suite="manual", status="PASS", checks=[dict(case="maintainer", status="PASS")])
    return record, full, migration, manual


def test_partial_reports_do_not_inherit_manual_or_desktop_pass(replay):
    record, full, migration, manual = replay
    result = status["from_reports"](record, full, migration)
    assert result["migration"] == dict.fromkeys(STEPS, "PASS")
    assert result["desktop"] == result["manual"] == "NOT RUN"
    assert status["summarize"](result) == "BLOCKED"
    assert status["from_reports"](*replay)["manual"] == "PASS"
    assert status["from_reports"](record, full)["migration"] == dict.fromkeys(STEPS, "NOT RUN")


@pytest.mark.parametrize("case", STEPS)
def test_missing_step_cannot_be_replaced_by_overwrite(replay, case):
    record, full, migration, manual = replay
    record["upgrade"] = "PASS"
    migration["checks"] = [c for c in migration["checks"] if c["case"] != case]
    with pytest.raises(ValueError):
        status["from_reports"](*replay)



@pytest.mark.parametrize("suite_index", [1, 2, 3])
def test_mixed_installer(replay, suite_index):
    report = replay[suite_index]
    report["install"] = dict(report["install"], sha256="d"*64)
    with pytest.raises(ValueError, match="identity"):
        status["from_reports"](*replay)


@pytest.mark.parametrize("outcome", ["FAIL", "NOT RUN"])
@pytest.mark.parametrize("case", STEPS)
def test_required_result_survives_replay(replay, outcome, case):
    migration = replay[2]
    migration["first_status"] = migration["status"] = outcome
    next(c for c in migration["checks"] if c["case"] == case)["status"] = outcome
    merged = status["from_reports"](*replay)
    assert merged["migration"][case] == outcome
    assert status["summarize"](dict(merged, desktop="PASS", recovery="PASS")) == "BLOCKED"


@pytest.mark.parametrize("intervention", ["none", "files"])
def test_retest_preserves_first_failure(replay, intervention):
    record, full, migration, manual = replay
    full.update(first_status="FAIL", previous_sha256="e"*64, intervention=intervention,
                intervened=intervention != "none", unmodified_pass=False)
    merged = status["from_reports"](*replay)
    assert merged["first_status"] == "FAIL" and merged["automation"] == "PASS"
    assert merged["intervention"] == intervention and merged["previous_sha256"] == "e"*64
    assert status["summarize"](dict(merged, desktop="PASS", recovery="PASS")) == "BLOCKED"
    del full["previous_sha256"]
    with pytest.raises(ValueError):
        status["from_reports"](*replay)



def desktop(record, renderer, recovery=False):
    checks = [dict(case=name, renderer=renderer, status="PASS", readyMs=1, launchMs=2,
                   firstScreenMs=3, responseMs=4, inputResponse=True)
              for name in ("bash-codex", "tab-codex", "bash-claude", "tab-claude", "bash", "providers")]
    report = dict(suite="desktop", renderer=renderer, status="PASS", checks=checks,
                  install=dict(version=record["version"], sha256=record["sha256"]),
                  commit=record["commit"], image={"id": record["image_id"]},
                  requested_window="visible", visible_at_end=True)
    if recovery:
        points = [dict(name=name, keys=keys, step=i, ansi=1, private=1, session="abcd1234",
                       pid="1", sid="2", renderer=renderer)
                  for i, (name, keys) in enumerate(zip(
                      ("start", "auto", "repeatBefore", "manual", "end"), (1, 1, 2, 3, 3)))]
        report.update(suite="recovery", status="PENDING", faultHits=dict(once=1, repeat=2, close=2),
                      exercise=dict(samples=points, scales=[1.2, 1], closed=True, ended=True,
                                    scroll=True, bottom=True, clipboard="PASS"))
    return report


def test_release_replays_all_seven_reports_and_requires_signoff(tmp_path, replay):
    record, *reports = replay
    version = record["version"]
    record.update(release_decision="D-1", migration=dict.fromkeys(STEPS, "PASS"),
                  first_status="PASS", intervened=False)
    reports.extend(desktop(record, r, recovery) for r in ("DOM", "WebGL") for recovery in (False, True))
    paths = []
    for i, report in enumerate(reports):
        path = tmp_path / f"report{i}.json"
        path.write_text(json.dumps(report), encoding="utf8")
        paths.append(path)
    plan = tmp_path / "2.2.3-dev-plans"
    plan.mkdir()
    (plan / "DECISION.md").write_text(
        f"### D-1\n「发布」\ndecision|D-1|publish|{version}|主开发|develop|发布\n"
        f"### D-2\n「签收」\ndecision|D-2|accept|{version}|主开发|{record['sha256']}|签收\n",
        encoding="utf8")

    def register(expected):
        (plan / "README.md").write_text(
            f"**状态：阶段 4**\n**最新验收** [preview.1 · {expected}](preview1.md)", encoding="utf8")
        (plan / "preview1.md").write_text(f"<!-- acceptance\n{json.dumps(record)}\n-->", encoding="utf8")

    manifest = tmp_path / "candidate.json"
    inventory = {k: record[k] for k in ("run_id", "run_attempt", "cli_version", "commit", "releases")}
    inventory.update(workbench_version=version, installer_sha256=record["sha256"])
    manifest.write_text(json.dumps(inventory))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()

    def check(files):
        return status["check"](plan, files, manifest=manifest, manifest_sha256=digest)

    register("PENDING")
    with pytest.raises(ValueError, match="manifest"):
        status["check"](plan, paths)
    assert check(paths) == "PENDING"
    with pytest.raises(ValueError, match="manifest"):
        status["check"](plan, paths, manifest=manifest, manifest_sha256="0"*64)
    record["releases"]["2.2.5"] = "f"*64
    register("PENDING")
    with pytest.raises(ValueError, match="manifest"):
        check(paths)
    del record["releases"]["2.2.5"]
    record.update(decision="ACCEPTED", decision_id="D-2")
    register("ACCEPTED")
    assert check(paths) == "ACCEPTED"
    for key, wrong in (("completed_baselines", [version]), ("run_id", "999"),
                       ("run_attempt", "2"), ("cli_version", "0.3.2"),
                       ("first_status", "FAIL"), ("intervention", "files"), ("intervened", True)):
        for bad in (dict(reports[1], **{key: wrong}), {k:v for k,v in reports[1].items() if k != key}):
            paths[1].write_text(json.dumps(bad))
            with pytest.raises(ValueError):
                check(paths)
    paths[1].write_text(json.dumps(reports[1]))
    for i in range(len(paths)):
        with pytest.raises(ValueError):
            check(paths[:i] + paths[i+1:])
    record.pop("version")
    record["decision"] = "PENDING"
    register("PENDING")
    with pytest.raises(ValueError, match="manifest"):
        status["check"](plan)



def test_deferred_preview_needs_an_independent_pair_or_specific_no_pair_decision(tmp_path, replay):
    record, full, report, manual = replay
    version = record["version"]
    report.update(status="NOT RUN", first_status="NOT RUN", not_run={"reject_downgrade": "deferred to Preview"})
    next(c for c in report["checks"] if c["case"] == "reject_downgrade")["status"] = "NOT RUN"
    record.update(release_decision="D-1", decision="ACCEPTED", decision_id="D-2",
                  migration={**dict.fromkeys(STEPS, "PASS"), "reject_downgrade": "NOT RUN"},
                  first_status="PASS", intervened=False, not_run=report["not_run"])
    plan = tmp_path / "2.2.3-dev-plans"
    plan.mkdir()
    manifest = tmp_path / "candidate.json"
    inventory = {k: record[k] for k in ("run_id", "run_attempt", "cli_version", "commit", "releases")}
    inventory.update(workbench_version=version, installer_sha256=record["sha256"])
    manifest.write_text(json.dumps(inventory))
    (plan / "README.md").write_text("**状态：阶段 4**\n**最新验收** [preview.1 · ACCEPTED](preview1.md)", encoding="utf8")
    paths = []
    for i, item in enumerate([full, report, manual, *(desktop(record, r, recovery) for r in ("DOM", "WebGL")
                                                     for recovery in (False, True))]):
        paths.append(tmp_path / f"report{i}.json")
        paths[-1].write_text(json.dumps(item))

    def check(pair=None):
        if pair:
            record["pair_sha256"] = hashlib.sha256(pair.read_bytes()).hexdigest()
        (plan / "DECISION.md").write_text(
            f"### D-1\n「发布」\ndecision|D-1|publish|{version}|主开发|develop|发布\n"
            f"### D-2\n「签收」\ndecision|D-2|accept|{version}|主开发|{record['sha256']}|签收\n"
            f"### D-3\n「核对」\ndecision|D-3|downgrade|{version}|主开发|{record['sha256']}:"
            f"{record.get('pair_sha256', 'no-pair')}|核对\n", encoding="utf8")
        (plan / "preview1.md").write_text(f"<!-- acceptance\n{json.dumps(record)}\n-->", encoding="utf8")
        return status["check"](plan, paths + ([pair] if pair else []), manifest=manifest,
                               manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())

    with pytest.raises(ValueError):
        check()
    record["downgrade_decision"] = "D-3"
    with pytest.raises(ValueError, match="known"):
        check()
    pair = tmp_path / "preview-pair.json"
    result = dict(suite="preview_pair", repository="Wifabric/AISC", run_id="456", run_attempt="1",
                  commit="d"*40, lower_version=version, higher_version="2.2.4",
                  baseline_sha256={version: record["sha256"], "2.2.4": "d"*64},
                  reject_downgrade="PASS", first_status="PASS", status="PASS")
    pair.write_text(json.dumps(result))
    assert check(pair) == "ACCEPTED"
    with pytest.raises(ValueError):
        check()
    for change in (dict(first_status="FAIL"), dict(status="NOT RUN"), dict(reject_downgrade="FAIL"),
                   dict(run_id=""), dict(error="error"), dict(commit=""), dict(repository="unknown"),
                   dict(intervened=True), dict(failed_stage="seed"), dict(run_attempt="2"),
                   dict(baseline_sha256={version: "0"*64, "2.2.4": "d"*64})):
        pair.write_text(json.dumps(dict(result, **change)))
        with pytest.raises(ValueError):
            check(pair)

    del record["pair_sha256"]
    record["releases"] = inventory["releases"] = {"2.2.2": report["baseline_sha256"]["2.2.2"]}
    manifest.write_text(json.dumps(inventory))
    del report["baseline_sha256"]["2.2.4"]
    report["higher_version"] = None
    report["not_run"]["reject_downgrade"] = "deferred to Preview without a verified higher release"
    paths[1].write_text(json.dumps(report))
    assert check() == "ACCEPTED"


def test_latest_preview_as_installed_baseline_must_match_both_digests(tmp_path):
    low, high = "2.2.3-preview.1", "2.2.3-preview.2"
    report = dict(suite="preview_pair", repository="Wifabric/AISC", run_id="456", run_attempt="1",
                  commit="d"*40, lower_version=low, higher_version=high,
                  baseline_sha256={low: "c"*64, high: "d"*64},
                  reject_downgrade="PASS", first_status="PASS", status="PASS")
    path = tmp_path / "preview-pair.json"
    path.write_text(json.dumps(report))
    record = dict(version=high, sha256="d"*64, releases={low: "c"*64},
                  pair_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    status["verify_pair"](record, path)
    record.update(migration={**dict.fromkeys(STEPS, "PASS"), "reject_downgrade": "NOT RUN",
                             "previous_preview": "PASS"}, run_id="123", run_attempt="1", cli_version="0.4.0",
                  not_run={"reject_downgrade": "deferred to Preview without a verified higher release"},
                  downgrade_decision="D-3")
    del record["pair_sha256"]
    with pytest.raises(ValueError, match="known"):
        status["complete_evidence"](record, tmp_path)
    with pytest.raises(ValueError, match="digest"):
        status["complete_evidence"](dict(record, pair_sha256="no-pair"), tmp_path)
    record["pair_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    for change in (dict(releases={}), dict(releases={low: "a"*64}), dict(sha256="e"*64),
                   dict(pair_sha256="f"*64), dict(version="2.2.3-preview.3")):
        with pytest.raises(ValueError):
            status["verify_pair"](dict(record, **change), path)


@pytest.mark.parametrize("key", ["sha256", "commit"])
def test_blank_identity_cannot_bind_reports(replay, key):
    record, *reports = replay
    record[key] = ""
    for report in reports:
        target = report["install"] if key == "sha256" else report
        target[key] = ""
    with pytest.raises(ValueError):
        status["from_reports"](*replay)


@pytest.mark.parametrize("duplicate", ["migration", "manual"])
def test_duplicate_reports_and_steps(replay, duplicate):
    report = next(r for r in replay[1:] if r["suite"] == duplicate)
    with pytest.raises(ValueError):
        status["from_reports"](*replay, report)
    report["checks"].append(report["checks"][0])
    with pytest.raises(ValueError):
        status["from_reports"](*replay)


def test_first_failure_cannot_be_hidden_by_supporting_retest(replay):
    replay[2].update(first_status="FAIL", intervention="files", intervened=True, previous_sha256="e"*64)
    with pytest.raises(ValueError):
        status["from_reports"](*replay)


def test_internal_gate_without_preview_cannot_skip_or_promote_checks(tmp_path, replay):
    _, _, report, _ = replay
    exe = tmp_path / "sample-setup.exe"
    exe.write_bytes(b"sample")
    report["install"].update(version="2.2.3-internal.9", sha256=hashlib.sha256(exe.read_bytes()).hexdigest())
    manifest = dict(workbench_version=report["install"]["version"], installer=exe.name,
                    installer_sha256=report["install"]["sha256"], commit=report["commit"], releases={"2.2.4": "d"*64},
                    cli_version="0.3.2", run_id="123", run_attempt="1")
    (tmp_path / "candidate.json").write_text(json.dumps(manifest))
    path = tmp_path / "migration.json"
    report.update(cli_version="0.3.2", completed_baselines=[report["install"]["version"], "2.1.19", "2.2.2"],
                  run_id="123", run_attempt="1", first_status="PASS", intervention="none", intervened=False)
    def check(ok):
        path.write_text(json.dumps(report))
        result = subprocess.run([sys.executable, "scripts/acceptance/candidate.py", str(tmp_path), str(path)],
                                capture_output=True, text=True)
        assert (result.returncode == 0) == ok, result.stderr
        return result.stdout
    summary = json.loads(check(True))
    assert summary["ci"] == "PASS" and summary["decision"] == "PENDING"
    assert summary["manual"] == summary["desktop"] == summary["recovery"] == "NOT RUN"
    collector = runpy.run_path("scripts/acceptance/collect_evidence.py")
    assert collector["installer_info"](exe) == report["install"]
    assert collector["candidate_commit"](exe, report["install"]) == manifest["commit"]
    record, full, _, manual = replay
    record.update(version=report["install"]["version"], sha256=report["install"]["sha256"])
    rest = [full, manual, *(desktop(record, r, recovery) for r in ("DOM", "WebGL") for recovery in (False, True))]
    paths = []
    for item in rest:
        item["install"] = report["install"]
        paths.append(tmp_path / f"{len(paths)}.json")
        paths[-1].write_text(json.dumps(item))
    command = [sys.executable, "scripts/acceptance/candidate.py", tmp_path, path, "--reports", *paths]
    result = json.loads(subprocess.check_output(command))
    assert result["evidence"] == "PASS" and result["decision"] == "PENDING"
    assert subprocess.run(command[:-1]).returncode != 0
    report.update(first_status="NOT RUN", status="NOT RUN", not_run={"reject_downgrade": "deferred to Preview"})
    next(c for c in report["checks"] if c["case"] == "reject_downgrade")["status"] = "NOT RUN"
    summary = json.loads(check(True))
    assert summary["migration"]["reject_downgrade"] == "NOT RUN"
    assert summary["not_run"] == report["not_run"]
    assert json.loads(subprocess.check_output(command))["evidence"] == "PASS"
    report["completed_baselines"].pop()
    check(False)
    report["completed_baselines"].append("2.2.2")
    report["cli_version"] = "0.4.0"
    check(False)
    report["cli_version"] = "0.3.2"
    report["first_status"] = "FAIL"
    check(False)
    report["first_status"] = "NOT RUN"
    report["run_attempt"] = "2"
    check(False)
    report["run_attempt"] = "1"
    report["install"]["sha256"] = "0" * 64
    check(False)
    report["install"]["sha256"] = manifest["installer_sha256"]
    report["checks"].pop()
    check(False)

def test_first_preview_ci_retains_unpaired_downgrade_without_claiming_full_acceptance(tmp_path, replay):
    record, _, report, _ = replay
    exe = tmp_path / "sample-setup.exe"
    exe.write_bytes(b"sample")
    record["sha256"] = report["install"]["sha256"] = hashlib.sha256(exe.read_bytes()).hexdigest()
    record["releases"] = {"2.2.2": report["baseline_sha256"]["2.2.2"]}
    manifest = {key: record[key] for key in ("commit", "cli_version", "run_id", "run_attempt", "releases")}
    manifest.update(workbench_version=record["version"], installer=exe.name, installer_sha256=record["sha256"])
    (tmp_path / "candidate.json").write_text(json.dumps(manifest))
    del report["baseline_sha256"]["2.2.4"]
    report.update(higher_version=None, first_status="NOT RUN", status="NOT RUN",
                  not_run={"reject_downgrade": "deferred to Preview without a verified higher release"})
    next(c for c in report["checks"] if c["case"] == "reject_downgrade")["status"] = "NOT RUN"
    path = tmp_path / "migration.json"
    path.write_text(json.dumps(report))
    summary = json.loads(subprocess.check_output([sys.executable, "scripts/acceptance/candidate.py", tmp_path, path]))
    assert summary["ci"] == "PASS"
    assert summary["migration"]["reject_downgrade"] == "NOT RUN"
    assert summary["not_run"] == report["not_run"]
    evidence = dict(record, migration=summary["migration"], first_status="PASS", intervened=False)
    assert status["summarize"](evidence) == "BLOCKED"
    assert status["summarize"](dict(evidence, not_run=summary["not_run"])) == "BLOCKED"


@pytest.mark.parametrize("version", ["2.2.3-preview.1", "2.2.3"])
def test_defer_even_with_a_higher_release_without_faking_preview_signoff(replay, version):
    record, full, report, manual = replay
    record["version"] = version
    for item in (full, report, manual):
        item["install"]["version"] = version
    report["completed_baselines"][0] = version
    report.update(status="NOT RUN", first_status="NOT RUN", not_run={"reject_downgrade": "deferred to Preview"})
    next(c for c in report["checks"] if c["case"] == "reject_downgrade")["status"] = "NOT RUN"
    result = status["from_reports"](*replay)
    assert result["migration"]["reject_downgrade"] == "NOT RUN"
    assert status["summarize"](dict(result, desktop="PASS", recovery="PASS")) == "BLOCKED"


def test_verified_higher_release_required_even_when_other_checks_pass(replay):
    record, _, report, _ = replay
    del report["baseline_sha256"]["2.2.4"]
    record["releases"] = {"2.2.2": "c"*64}
    report["higher_version"] = None
    with pytest.raises(ValueError):
        status["from_reports"](*replay)
    report["first_status"] = report["status"] = "NOT RUN"
    next(c for c in report["checks"] if c["case"] == "reject_downgrade")["status"] = "NOT RUN"
    with pytest.raises(ValueError, match="deferral"):
        status["from_reports"](*replay)
    report["not_run"] = {"reject_downgrade": "no verified higher release"}
    with pytest.raises(ValueError, match="deferral"):  # Earlier D-181 CI failure stays blocked.
        status["from_reports"](*replay)
    report["not_run"] = {"reject_downgrade": "deferred to Preview without a verified higher release"}
    result = status["from_reports"](*replay)
    assert result["migration"]["reject_downgrade"] == "NOT RUN"
    assert result["not_run"] == report["not_run"]
    assert status["summarize"](result) == "BLOCKED"
    for change in (dict(completed_baselines=[]), dict(error="RuntimeError"), dict(errors=["error"]),
                   dict(not_run={"reject_downgrade": "deferred to Preview"}), dict(not_run={}),
                   dict(not_run={**report["not_run"], "alternate_directory": "unavailable"})):
        with pytest.raises(ValueError):
            status["from_reports"](record, replay[1], dict(report, **change), replay[3])


@pytest.mark.parametrize("version", ["2.2.3-preview.3", "2.2.3"])
def test_previous_must_be_latest_verified_and_exercised(replay, version):
    record, full, report, manual = replay
    record["version"] = version
    if "-preview." in version:
        record["preview"] = 3
    for item in (full, report, manual):
        item["install"]["version"] = version
    previous = "2.2.3-preview.2"
    record["releases"].update({"2.2.3-preview.1": "e"*64, previous: "f"*64})
    report["completed_baselines"][0] = version
    with pytest.raises(ValueError):
        status["from_reports"](*replay)
    report["checks"].append({"case": "previous_preview", "status": "PASS"})
    report.update(previous_preview=previous, previous_reason=None)
    report["baseline_sha256"][previous] = "f"*64
    with pytest.raises(ValueError):
        status["from_reports"](*replay)
    report["completed_baselines"].append(previous)
    assert status["from_reports"](*replay)["migration"]["previous_preview"] == "PASS"
    for change in (dict(previous_preview="2.2.3-preview.1"), dict(higher_version="2.2.3"),
                   dict(previous_preview="NOT RUN"), dict(baseline_sha256={}),
                   dict(baseline_sha256={**report["baseline_sha256"], previous: "0"*64})):
        with pytest.raises(ValueError):
            status["from_reports"](record, full, dict(report, **change), manual)
    report["checks"][-1]["status"] = report["first_status"] = report["status"] = "FAIL"
    assert status["summarize"](status["from_reports"](*replay)) == "BLOCKED"

def test_reported_errors_cannot_pass(replay):
    replay[2]["error"] = "RuntimeError"
    with pytest.raises(ValueError):
        status["from_reports"](*replay)


def test_missing_higher_cannot_mask_missing_previous(replay):
    record, full, report, manual = replay
    record.update(version="2.2.3", releases={"2.2.3-preview.1": "d"*64})
    for item in (full, report, manual):
        item["install"]["version"] = "2.2.3"
    report.update(previous_preview="2.2.3-preview.1", previous_reason=None, higher_version=None,
                  status="NOT RUN", first_status="NOT RUN",
                  not_run={"reject_downgrade": "deferred to Preview without a verified higher release"})
    report["completed_baselines"][0] = "2.2.3"
    report["baseline_sha256"]["2.2.3-preview.1"] = report["baseline_sha256"].pop("2.2.4")
    report["checks"].append(dict(case="previous_preview", status="PASS"))
    next(c for c in report["checks"] if c["case"] == "reject_downgrade")["status"] = "NOT RUN"
    with pytest.raises(ValueError):
        status["from_reports"](*replay)
