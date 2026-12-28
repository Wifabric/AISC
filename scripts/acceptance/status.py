"""Derive a conservative preview status, and verify the single active plan pointer."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
plan_phase = runpy.run_path(str(HERE.parent / "plan-phase.py"))["plan_phase"]
cases = runpy.run_path(str(HERE / "collect_evidence.py"))["cases"]
decisions = runpy.run_path(str(HERE / "decision.py"))
require_decision = decisions["require_decision"]


baselines = runpy.run_path(str(HERE / "release_baselines.py"))
MIGRATION = ("build", "fresh", "reject_overwrite", "cancel_unchanged", "confirm_uninstall",
             "separate_install", "data_restore", "file_conflict", "rollback", "reject_downgrade", "alternate_directory")


def uses_migration(version):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-(?:preview|internal)\.[1-9]\d*)?", version)
    if not match:
        raise ValueError("invalid target version")
    return tuple(map(int, match.groups())) >= (2, 2, 3)


def migration_identity(record):
    return all(isinstance(record.get(k), str) and re.fullmatch(pattern, record[k])
               for k, pattern in (("run_id", r"[1-9][0-9]*"), ("run_attempt", r"[1-9][0-9]*"),
                                  ("cli_version", r"[0-9]+[.][0-9]+[.][0-9]+(?:[-.+a-zA-Z0-9]+)?")))


def migration_cases(previous):
    return MIGRATION + (("previous_preview",) if previous else ())


def downgrade_deferral(higher):
    reason = "deferred to Preview" if higher else "deferred to Preview without a verified higher release"
    return {"reject_downgrade": reason}


def migration_passed(results, previous, higher, not_run):
    expected = dict.fromkeys(migration_cases(previous), "PASS")
    if higher and results == expected:
        return not_run is None  # Retain an actual run against a verified baseline.
    expected["reject_downgrade"] = "NOT RUN"
    return results == expected and not_run == downgrade_deferral(higher)


def complete_evidence(record, plan=None):
    if not migration_identity(record):
        return False
    version = record["version"]
    previous, higher = baselines["select"](version, record.get("releases"))
    results = record.get("migration")
    if not migration_passed(results, previous, higher, record.get("not_run")):
        return False
    if results["reject_downgrade"] == "NOT RUN" and baselines["order"](version).channel != baselines["Channel"].INTERNAL:
        if not plan or not record.get("downgrade_decision"):
            return False
        if "pair_sha256" not in record and (higher or previous):
            raise ValueError("cannot waive a known Preview pair as unavailable")
        if "pair_sha256" in record and not re.fullmatch("[0-9a-f]{64}", record["pair_sha256"]):
            raise ValueError("invalid pair digest")
        scope = record["sha256"] + ":" + record.get("pair_sha256", "no-pair")
        require_decision(plan, record["downgrade_decision"], "downgrade", version, scope)
    return (all(record.get(k) == "PASS" for k in ("fresh", "automation", "desktop", "manual", "recovery", "first_status"))
            and record.get("intervention") == "none" and record.get("intervened") is False)


def summarize(record, plan=None):
    fields = ("source", "release", "fresh", "upgrade", "automation", "desktop", "manual")
    modern = uses_migration(record["version"]) if "version" in record else False
    if modern:
        fields = tuple(k for k in fields if k != "upgrade")
    if any(record.get(k) not in ("PASS", "FAIL", "NOT RUN") for k in fields):
        raise ValueError("missing or unknown acceptance result")
    if record.get("recovery", "NOT RUN") not in ("PASS", "PENDING", "FAIL", "NOT RUN"):
        raise ValueError("invalid recovery status")
    if record.get("decision") not in ("PENDING", "ACCEPTED", "REJECTED"):
        raise ValueError("invalid decision")
    if record["decision"] == "ACCEPTED" and not re.fullmatch(r"D-\d+", record.get("decision_id", "")):
        raise ValueError("acceptance needs a maintainer decision")
    if record.get("intervention") not in ("files", "config", "dependency", "none"):
        raise ValueError("missing intervention classification")
    if record["decision"] == "ACCEPTED":
        if plan is None:
            raise ValueError("signoff requires plan")
        require_decision(plan, record["decision_id"], "accept", record["version"], record["sha256"])
    # Preserve the observed results. A waiver only removes its exact blocker.
    blockers = {k for k in (*fields, "recovery") if record.get(k) != "PASS"}
    waivers = record.get("waivers", {})
    if not isinstance(waivers, dict):
        raise ValueError("expected individual waiver references")
    for item, ref in waivers.items():
        if plan is None or item not in blockers or item not in record or not isinstance(ref, str):
            raise ValueError("missing or stale waiver target")
        scope = f"{record['sha256']}:{item}:{record[item]}"
        require_decision(plan, ref, "waive", record["version"], scope)
    blocked = bool(blockers - waivers.keys()) or record["intervention"] != "none"
    if modern and (not complete_evidence(record, plan) or blockers):
        return "BLOCKED"
    if blocked or record["decision"] == "REJECTED":
        return "BLOCKED"
    return "ACCEPTED" if record["decision"] == "ACCEPTED" else "PENDING"


def terminal_evidence(report):
    expected = {"bash-codex", "tab-codex", "bash-claude", "tab-claude", "bash", "providers"}
    checks = report["checks"]
    if len(checks) != len(expected) or {c.get("case") for c in checks} != expected:
        raise ValueError("missing or duplicate terminal cases")
    for case in checks:
        if case["case"] == "providers":
            continue
        times = [case.get(k) for k in ("readyMs", "launchMs", "firstScreenMs", "responseMs")]
        if (case.get("renderer") != report["renderer"] or case.get("inputResponse") is not True
                or not all(type(ms) is int and ms >= 0 for ms in times)
                or times != sorted(times) or times[-1] - times[1] > 30000):
            raise ValueError("invalid terminal interaction evidence")


def verified_recovery(report):
    evidence = report.get("exercise", {})
    if not evidence:
        return False
    points = evidence.get("samples", [])
    expected = ["start", "auto", "repeatBefore", "manual", "end"]
    scales = evidence.get("scales", [])
    if ([s["name"] for s in points] != expected or [s["keys"] for s in points] != [1, 1, 2, 3, 3]
            or len({(s["sid"], s["pid"], s["session"]) for s in points}) != 1
            or not re.fullmatch("[a-f0-9]{8}", points[0]["session"])
            or any(s["ansi"] != 1 or s["private"] != 1 or s["renderer"] != report["renderer"] for s in points)
            or any(b["step"] <= a["step"] for a, b in zip(points, points[1:4]))
            or points[-1]["step"] < points[-2]["step"]
            or len(scales) != 2 or not all(abs(a-b) <= 0.02 for a, b in zip(scales, [1.2, 1]))
            or not all(evidence.get(k) is True for k in ("closed", "ended", "scroll", "bottom"))
            or evidence.get("clipboard") not in ("PASS", "NOT RUN")):
        raise ValueError("invalid task continuity or recovery evidence")
    return evidence["clipboard"] == "PASS"


def validate_manifest(record):
    for key, pattern in (("commit", "[a-f0-9]{40}"), ("sha256", "[a-f0-9]{64}"),
                         ("image_id", "sha256:[a-f0-9]{64}")):
        if not isinstance(record.get(key), str) or not re.fullmatch(pattern, record[key]):
            raise ValueError("invalid candidate manifest")


def suite_results(reports, suite, expected, record):
    if suite == "migration":
        previous, higher = baselines["select"](record["version"], record.get("releases"))
        expected = migration_cases(previous)
    matches = [r for r in reports if r.get("suite") == suite]
    if not matches:
        return dict.fromkeys(expected, "NOT RUN")
    if len(matches) != 1:
        raise ValueError(f"duplicate {suite} report")
    report = matches[0]
    install = report.get("install", {})
    if (install.get("sha256") != record["sha256"] or install.get("version") != record["version"]
            or report.get("commit") != record["commit"]):
        raise ValueError(f"{suite} candidate identity mismatch")
    checks = report.get("checks", [])
    results = unique_fields([(c.get("case"), c.get("status")) for c in checks])
    if results.keys() != set(expected) or set(results.values()) - {"PASS", "FAIL", "NOT RUN"}:
        raise ValueError(f"incomplete or unknown {suite} check")
    overall = next(value for value in ("FAIL", "NOT RUN", "PASS") if value in results.values())
    if report.get("status") != overall or (overall == "PASS" and (report.get("error") or report.get("errors") or report.get("not_run"))):
        raise ValueError(f"contradictory {suite} evidence")
    if suite == "migration":
        if not migration_identity(record) or any(report.get(k) != record[k] for k in (
                "cli_version", "run_id", "run_attempt")):
            raise ValueError("migration run or CLI identity mismatch")
        if (report.get("first_status") != overall or report.get("intervened") is not False
                or report.get("intervention") != "none" or "previous_sha256" in report):
            raise ValueError("expected original migration result")
        fixed = baselines["FIXED"]
        targets = [record["version"], *fixed]
        if previous:
            targets.append(previous)
        digests = {**fixed, **{v: record["releases"][v] for v in (higher, previous) if v}}
        if (report.get("higher_version") != higher or report.get("baseline_sha256") != digests
                or (not higher and results["reject_downgrade"] != "NOT RUN")
                or record["sha256"] in digests.values()):
            raise ValueError("migration baseline identity mismatch")
        if report.get("previous_preview") != (previous or "NOT RUN") or report.get("previous_reason") != (
                None if previous else "no applicable published preview"):
            raise ValueError("previous preview identity mismatch")
        if (overall == "NOT RUN" and (not higher or "not_run" in report)
                and report.get("not_run") != downgrade_deferral(higher)):
            raise ValueError("invalid downgrade deferral")
        passed = migration_passed(results, previous, higher, report.get("not_run"))
        if passed and ("error" in report or "errors" in report):
            raise ValueError("unexpected migration error")
        if ((passed or results.get("previous_preview") == "PASS")
                and report.get("completed_baselines") != targets):
            raise ValueError("incomplete migration baselines")
    return results


def from_reports(record, automated, *reports_in):
    """Never promote smoke runs, hidden windows or mixed installers to a clean pass."""
    modern = uses_migration(record["version"])
    if modern:
        validate_manifest(record)
        for report in reports_in:
            if (report.get("first_status", report.get("status")) != report.get("status")
                    or report.get("intervened") or report.get("intervention", "none") != "none"):
                raise ValueError("retain original supporting evidence, not an intervened retest")
        migration = suite_results(reports_in, "migration", None, record)
        manual = suite_results(reports_in, "manual", ("maintainer",), record)
        record = dict(record, migration=migration, fresh=migration["fresh"], manual=manual["maintainer"])
        record.pop("not_run", None)
        for report in reports_in:
            if report.get("suite") == "migration" and "not_run" in report:
                record["not_run"] = report["not_run"]
        reports_in = tuple(r for r in reports_in if r.get("suite") not in ("migration", "manual"))
    recovery = [r for r in reports_in if r.get("suite") == "recovery"]
    runs = tuple(r for r in reports_in if r.get("suite") != "recovery")
    if (not modern and not runs) or len(runs) > 2 or len(recovery) > 2:
        raise ValueError("expected desktop and optional recovery pairs")
    if automated.get("suite") != "full" or any(d.get("suite") != "desktop" for d in runs):
        raise ValueError("full and desktop reports required")
    reports = (automated, *runs, *recovery)
    identities = {r.get("install", {}).get("sha256") for r in reports}
    if len(identities - {None}) > 1:
        raise ValueError("different installers")
    if identities != {record["sha256"]} or any(
            r.get("install", {}).get("sha256") != record["sha256"]
            or r.get("install", {}).get("version") != record["version"]
            or r.get("image", {}).get("id") != record["image_id"]
            or r.get("commit") != record["commit"] for r in reports):
        raise ValueError("candidate identity mismatch (version, commit or image IDs)")
    if automated["status"] == "PASS":
        names = [item.get("case") for item in automated.get("checks", [])]
        if len(names) != len(set(names)) or set(names) != set(cases(True)):
            raise ValueError("missing, duplicate or unknown full case")
    for report in reports:
        version = report.get("install", {}).get("version", "")
        if version and (not modern or "-preview." in version) and not version.endswith(f"-preview.{record['preview']}"):
            raise ValueError("wrong preview number")
        if report["status"] == "PASS":
            checks = report.get("checks", [])
            if not report.get("install", {}).get("sha256") or not checks or report.get("not_run"):
                raise ValueError("incomplete evidence")
            if any(c.get("status") != "PASS" for c in checks) or report.get("errors"):
                raise ValueError("contradictory evidence")
    merged = dict(record, automation=automated["status"], desktop="NOT RUN")
    if any(d["status"] == "FAIL" for d in runs):
        merged["desktop"] = "FAIL"
    elif (len(runs) == 2 and {d.get("renderer") for d in runs} == {"DOM", "WebGL"}
          and all(d["status"] == "PASS" and d.get("requested_window") == "visible"
                  and d.get("visible_at_end") is True for d in runs)):
        if len({r.get("image", {}).get("id") for r in reports}) != 1 or not automated.get("image", {}).get("id"):
            raise ValueError("missing or different image IDs")
        for report in runs:
            terminal_evidence(report)
        merged["desktop"] = "PASS"
    if modern:
        first = automated.get("first_status")
        intervention = automated.get("intervention")
        previous = automated.get("previous_sha256")
        intervened = automated.get("intervened")
        if (first not in ("PASS", "FAIL", "NOT RUN") or automated["status"] not in ("PASS", "FAIL", "NOT RUN")
                or intervention not in ("none", "files", "config", "dependency")
                or type(intervened) is not bool or (intervention != "none" and not intervened)
                or automated.get("unmodified_pass") is not (first == automated["status"] == "PASS" and not intervened)):
            raise ValueError("invalid first result or intervention")
        if previous is not None or first != automated["status"] or intervened:
            if not isinstance(previous, str) or not re.fullmatch("[a-f0-9]{64}", previous):
                raise ValueError("missing or invalid previous report digest")
        merged.update(first_status=first, intervened=intervened, intervention=intervention)
        if previous is None:
            merged.pop("previous_sha256", None)
        else:
            merged["previous_sha256"] = previous
    else:
        if automated.get("intervened") and merged["intervention"] == "none":
            raise ValueError("missing intervention record")
        if merged["intervention"] == "none" and (
                automated.get("first_status") == "FAIL" or automated.get("unmodified_pass") is False):
            merged["automation"] = "FAIL"
        if automated.get("first_status") == "FAIL" and merged["upgrade"] == "PASS" and merged["intervention"] != "none":
            raise ValueError("retain original upgrade failure")
    merged["recovery"] = "NOT RUN"
    if any(r["status"] == "FAIL" for r in recovery):
        merged["recovery"] = "FAIL"
    elif {r["renderer"] for r in recovery} == {"DOM", "WebGL"}:
        for r in recovery:
            terminal_evidence(r)
            if (not r.get("visible_at_end") or r.get("requested_window") != "visible"
                    or r.get("errors") or any(c["status"] != "PASS" for c in r["checks"])
                    or r.get("faultHits") != {"once": 1, "repeat": 2, "close": 2}
                    or r["status"] != "PENDING"):
                raise ValueError("inconsistent recovery evidence")
        merged["recovery"] = "PENDING"
        if all([verified_recovery(r) for r in recovery]):
            merged["recovery"] = "PASS"
    return merged


def load_report(path, record):
    raw = path.read_bytes()
    hook = unique_fields if uses_migration(record["version"]) else None
    report = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=hook)
    # Original, pre-manifest reports may only be used byte-for-byte.
    if "commit" not in report:
        digest = hashlib.sha256(raw).hexdigest()
        if record.get("version") != "2.2.2-preview.6" or record.get("legacy_reports", {}).get(digest) != record.get("commit"):
            raise ValueError("unbound report")
        report["commit"] = record["commit"]
    return report


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate acceptance field")
    return fields


def check_index(plan, index):
    rows = re.findall(r"^\| (\d+) \| (.*)$", index, re.M)
    for chart in plan.glob("batch-*-tickets.md"):
        number = re.fullmatch(r"batch-([1-9]\d*)-tickets.md", chart.name)
        if number:
            matches = [line for n, line in rows if n == number[1]]
            if len(matches) != 1 or f"]({chart.name})" not in matches[0]:
                raise ValueError(f"missing batch index: {chart.name}")
    for name in re.findall(r"\]\((batch-\d+-tickets\.md)\)", index):
        if not (plan / name).is_file():
            raise ValueError(f"missing chart: {name}")


def check_final(plan, version):
    # Offline consistency only. release-final.py verifies the remote tag.
    doc = (plan / "final.md").read_text(encoding="utf8")
    name = decisions["decision_file"](plan).name
    refs = re.findall(r"\[正式发布裁定\]\(([^)#]+)#(D-\d+)\)", doc)
    if len(refs) != 1 or refs[0][0] != name:
        raise ValueError("expected one final publish decision")
    require_decision(plan, refs[0][1], "publish", version, "develop")
    target = re.findall(r"`(v[\d.]+)` 指向 `([a-f0-9]{40})`", doc)
    if len(target) != 1 or target[0][0] != "v"+version:
        raise ValueError("invalid final tag or commit")
    tag, sha = target[0]
    for path in ("releases/tag/"+tag, "commit/"+sha):
        if f"](https://github.com/Wifabric/AISC/{path})" not in doc:
            raise ValueError("final reference mismatch")


def verify_release_inventory(record, manifest, expected_sha256):
    if not manifest or not expected_sha256:
        raise ValueError("need original candidate manifest and Actions digest")
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("candidate manifest digest mismatch")
    data = json.loads(raw, object_pairs_hook=unique_fields)
    identity = {key: record[key] for key in ("commit", "run_id", "run_attempt", "cli_version", "releases")}
    identity.update(workbench_version=record["version"], installer_sha256=record["sha256"])
    if any(data.get(key) != value for key, value in identity.items()):
        raise ValueError("candidate manifest identity or release inventory mismatch")


def verify_pair(record, path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != record["pair_sha256"]:
        raise ValueError("unbound Preview pair report")
    report = json.loads(raw, object_pairs_hook=unique_fields)
    fields = {"suite", "repository", "commit", "run_id", "run_attempt", "lower_version", "higher_version",
              "baseline_sha256", "status", "first_status", "reject_downgrade"}
    if (report.keys() != fields or report["suite"] != "preview_pair" or report["repository"] != baselines["REPO"]
            or not re.fullmatch("[0-9a-f]{40}", report.get("commit", ""))
            or not re.fullmatch("[1-9][0-9]*", report["run_id"]) or report["run_attempt"] != "1"
            or any(report[k] != "PASS" for k in ("status", "first_status", "reject_downgrade"))):
        raise ValueError("incomplete Preview pair verification")
    low, high = report["lower_version"], report["higher_version"]
    digests = baselines["preview_pair"](low, high, report["baseline_sha256"])
    version = record["version"]
    if (digests != report["baseline_sha256"] or digests.get(version) != record["sha256"]
            or (low != version and record["releases"].get(low) != digests[low])
            or (high in record["releases"] and record["releases"][high] != digests[high])):
        raise ValueError("Preview pair does not match the verified candidate")
    print(f"Preview pair: tested installer {low}, installed baseline {high}. Candidate migration unchanged.")


def check(plan, reports=None, *, manifest=None, manifest_sha256=None):
    versions = [int(m[1]) for p in plan.glob("preview*.md")
                if (m := re.fullmatch(r"preview([1-9]\d*)\.md", p.name))]
    index = (plan / "README.md").read_text(encoding="utf8")
    phase = plan_phase(index)
    check_index(plan, index)
    if not versions:
        if reports or "**最新验收**" in index or phase in ("final", "archive"):
            raise ValueError("missing preview record")
        return
    latest = max(versions)
    name = f"preview{latest}.md"
    if phase not in ("preview", "final", "archive"):
        raise ValueError("preview record before preview phase")
    entries = re.findall(r"^\*\*最新验收.*", index, re.M)
    if len(entries) != 1:
        raise ValueError("one status and one preview pointer required")
    content = (plan / name).read_text(encoding="utf-8")
    blocks = re.findall(r"<!-- acceptance\n(.+?)\n-->", content, re.S)
    if len(blocks) != 1:
        raise ValueError("expected one acceptance block in " + name)
    record = json.loads(blocks[0], object_pairs_hook=unique_fields)
    base = plan.name.removesuffix("-dev-plans")
    modern = plan.name.endswith("-dev-plans") and uses_migration(base)
    if modern or "version" in record or reports or record.get("decision") == "ACCEPTED" or latest >= 6:
        validate_manifest(record)
        if record.get("version") != f"{base}-preview.{latest}":
            raise ValueError("invalid candidate manifest")
        if not modern and record.get("upgrade") == "PASS":
            require_decision(plan, record.get("upgrade_decision"), "upgrade", record["version"],
                             record.get("upgrade_target"))
        if record.get("release") == "PASS":
            require_decision(plan, record.get("release_decision"), "publish", record["version"], "develop")
    if modern and record.get("waivers"):
        raise ValueError("migration evidence cannot be waived")
    if record.get("waivers"):
        hashes = record.get("report_sha256")
        if (not isinstance(hashes, list) or not 2 <= len(hashes) <= 5
                or not all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h) for h in hashes)
                or hashes != sorted(set(hashes))):
            raise ValueError("invalid waiver report digests")
        print("Checking original reports" if reports else "Registry only: original reports not supplied")
    if reports:
        if modern:
            verify_release_inventory(record, manifest, manifest_sha256)
            if "pair_sha256" in record:
                if len(reports) != 8 or record.get("migration", {}).get("reject_downgrade") != "NOT RUN":
                    raise ValueError("expected seven original reports and independent downgrade evidence")
                *reports, pair = reports
                verify_pair(record, pair)
        if modern and not 1 <= len(reports) <= 7:
            raise ValueError("expected full and up to six supporting reports")
        if not modern and not 2 <= len(reports) <= 5:
            raise ValueError('expected full report, desktop and optional recovery reports')
        if record.get("waivers"):
            digests = sorted(hashlib.sha256(path.read_bytes()).hexdigest() for path in reports)
            if digests != record.get("report_sha256"):
                raise ValueError("waived evidence differs from original reports")
        merged = from_reports(record, *(load_report(p, record) for p in reports))
        print(json.dumps({k:v for k,v in merged.items() if k != "legacy_reports"}, ensure_ascii=False))
        if merged != record:
            raise ValueError("reports disagree with recorded results")
    status = summarize(record, plan)
    if record.get("preview") != latest or entries[0] != f"**最新验收** [preview.{latest} · {status}]({name})":
        raise ValueError("preview pointer or status drift")
    if status != "ACCEPTED" and phase != "preview":
        raise ValueError("pending preview requires preview phase")
    if phase in ("final", "archive"):
        require_decision(plan, record.get("close_decision"), "close",
                         plan.name.removesuffix("-dev-plans"), record["version"])
    if phase == "archive":
        check_final(plan, plan.name.removesuffix("-dev-plans"))
    for item, ref in record.get("waivers", {}).items():
        print(f"{item}: {record[item]} (waived by {ref})")
    print(name, status)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    parser.add_argument("--reports", nargs="+", type=Path, metavar="REPORT")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--manifest-sha256")
    args = parser.parse_args()
    check(args.plan, args.reports, manifest=args.manifest, manifest_sha256=args.manifest_sha256)
