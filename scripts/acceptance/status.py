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


def summarize(record, plan=None):
    fields = ("source", "release", "fresh", "upgrade", "automation", "desktop", "manual")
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


def from_reports(record, automated, desktop, *additional):
    """Never promote smoke runs, hidden windows or mixed installers to a clean pass."""
    reports_in = (desktop, *additional)
    recovery = [r for r in reports_in if r.get("suite") == "recovery"]
    runs = tuple(r for r in reports_in if r.get("suite") != "recovery")
    if not 1 <= len(runs) <= 2 or len(recovery) > 2:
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
        if version and not version.endswith(f"-preview.{record['preview']}"):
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
    report = json.loads(raw.decode("utf-8-sig"))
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


def check(plan, reports=None):
    versions = [int(m[1]) for p in plan.glob("preview*.md")
                if (m := re.fullmatch(r"preview([1-9]\d*)\.md", p.name))]
    index = (plan / "README.md").read_text(encoding="utf8")
    phase = plan_phase(index)
    check_index(plan, index)
    if not versions:
        if "**最新验收**" in index or phase in ("final", "archive"):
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
    if "version" in record or reports or record.get("decision") == "ACCEPTED" or latest >= 6:
        base = plan.name.removesuffix("-dev-plans")
        if (record.get("version") != f"{base}-preview.{latest}"
                or not re.fullmatch(r"[a-f0-9]{40}", record.get("commit", ""))
                or not re.fullmatch(r"[a-f0-9]{64}", record.get("sha256", ""))
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", record.get("image_id", ""))):
            raise ValueError("invalid candidate manifest")
        if record.get("upgrade") == "PASS":
            require_decision(plan, record.get("upgrade_decision"), "upgrade", record["version"],
                             record.get("upgrade_target"))
        if record.get("release") == "PASS":
            require_decision(plan, record.get("release_decision"), "publish", record["version"], "develop")
    if record.get("waivers"):
        hashes = record.get("report_sha256")
        if (not isinstance(hashes, list) or not 2 <= len(hashes) <= 5
                or not all(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h) for h in hashes)
                or hashes != sorted(set(hashes))):
            raise ValueError("invalid waiver report digests")
        print("Checking original reports" if reports else "Registry only: original reports not supplied")
    if reports:
        if not 2 <= len(reports) <= 5:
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
    args = parser.parse_args()
    check(args.plan, args.reports)
