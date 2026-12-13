"""Derive a conservative preview status, and verify the single active plan pointer."""
import argparse
import json
from pathlib import Path
import re


def summarize(record):
    fields = ("source", "release", "fresh", "upgrade", "automation", "desktop", "manual")
    if any(record.get(k) not in ("PASS", "FAIL", "NOT RUN") for k in fields):
        raise ValueError("missing or unknown acceptance result")
    if record.get("decision") not in ("PENDING", "ACCEPTED", "REJECTED"):
        raise ValueError("invalid decision")
    if record["decision"] == "ACCEPTED" and not re.fullmatch(r"D-\d+", record.get("decision_id", "")):
        raise ValueError("acceptance needs a maintainer decision")
    if record.get("intervention") not in ("files", "config", "dependency", "none"):
        raise ValueError("missing intervention classification")
    blocked = any(record[k] != "PASS" for k in fields) or record["intervention"] != "none"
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


def from_reports(record, automated, desktop, *additional):
    """Never promote smoke runs, hidden windows or mixed installers to a clean pass."""
    runs = (desktop, *additional)
    if automated.get("suite") != "full" or any(d.get("suite") != "desktop" for d in runs):
        raise ValueError("full and desktop reports required")
    reports = (automated, *runs)
    identities = {r.get("install", {}).get("sha256") for r in reports}
    if len(identities - {None}) > 1:
        raise ValueError("different installers")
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
    return merged


def check(plan, reports=None):
    versions = [int(m[1]) for p in plan.glob("preview*.md")
                if (m := re.fullmatch(r"preview([1-9]\d*)\.md", p.name))]
    if not versions:
        if "**最新验收**" in (plan / "README.md").read_text(encoding="utf-8"):
            raise ValueError("missing preview record")
        return
    latest = max(versions)
    name = f"preview{latest}.md"
    index = (plan / "README.md").read_text(encoding="utf-8")
    statuses = re.findall(r"^\*\*状态：阶段 .*", index, re.M)
    entries = re.findall(r"^\*\*最新验收.*", index, re.M)
    if len(statuses) != 1 or len(entries) != 1:
        raise ValueError("one status and one preview pointer required")
    content = (plan / name).read_text(encoding="utf-8")
    blocks = re.findall(r"<!-- acceptance\n(.+?)\n-->", content, re.S)
    if len(blocks) != 1:
        raise ValueError("expected one acceptance block in " + name)
    record = json.loads(blocks[0])
    if reports:
        if len(reports) not in (2, 3):
            raise ValueError('expected full report and one or two desktop reports')
        merged = from_reports(record, *(json.loads(p.read_text(encoding="utf-8-sig")) for p in reports))
        print(json.dumps(merged, ensure_ascii=False))
        if merged != record:
            raise ValueError("reports disagree with recorded results")
    status = summarize(record)
    if record.get("preview") != latest or entries[0] != f"**最新验收** [preview.{latest} · {status}]({name})":
        raise ValueError("preview pointer or status drift")
    if status != "ACCEPTED" and not statuses[0].startswith("**状态：阶段 4"):
        raise ValueError("pending preview requires stage 4")
    if status == "ACCEPTED":
        decisions = (plan / "decisions.md").read_text(encoding="utf8")
        if not re.search(r"^#+ " + record["decision_id"] + r"\b", decisions, re.M):
            raise ValueError("missing decision reference")
    print(name, status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    parser.add_argument("--reports", nargs="+", type=Path, metavar="REPORT")
    args = parser.parse_args()
    check(args.plan, args.reports)
