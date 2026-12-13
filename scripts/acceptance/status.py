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


def from_reports(record, automated, desktop):
    """Never promote smoke runs, hidden windows or mixed installers to a clean pass."""
    if automated.get("suite") != "full" or desktop.get("suite") != "desktop":
        raise ValueError("full and desktop reports required")
    identities = [r.get("install", {}).get("sha256") for r in (automated, desktop)]
    if all(identities) and identities[0] != identities[1]:
        raise ValueError("different installers")
    for report in (automated, desktop):
        version = report.get("install", {}).get("version", "")
        if version and not version.endswith(f"-preview.{record['preview']}"):
            raise ValueError("wrong preview number")
    merged = dict(record)
    for key, report in (("automation", automated), ("desktop", desktop)):
        checks = report.get("checks", [])
        result = report["status"]
        if result == "PASS":
            if not report.get("install", {}).get("sha256") or not checks or report.get("not_run"):
                raise ValueError("incomplete evidence")
            if any(c.get("status") != "PASS" for c in checks) or report.get("errors"):
                raise ValueError("contradictory evidence")
            if key == "desktop" and not report.get("visible_at_end"):
                result = "NOT RUN"
        merged[key] = result
    if automated.get("intervened") and merged["intervention"] == "none":
        raise ValueError("missing intervention record")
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
    parser.add_argument("--reports", nargs=2, type=Path, metavar=("FULL", "DESKTOP"))
    args = parser.parse_args()
    check(args.plan, args.reports)
