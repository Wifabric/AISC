"""Check an already verified Actions artifact independently of any preview index."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import status


def check(directory, migration, reports):
    manifest = json.loads((directory / "candidate.json").read_bytes(), object_pairs_hook=status.unique_fields)
    exe, = directory.glob("*-setup.exe")
    with exe.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    version = manifest["workbench_version"]
    if (not status.uses_migration(version) or manifest["installer"] != exe.name
            or manifest["installer_sha256"] != digest or not re.fullmatch("[0-9a-f]{40}", manifest["commit"])):
        raise ValueError("wrong migration candidate")
    record = dict(commit=manifest["commit"], version=version, sha256=digest,
                  manual="NOT RUN", desktop="NOT RUN", recovery="NOT RUN", automation="NOT RUN",
                  decision="PENDING")
    report = status.load_report(migration, record)
    for key in ("run_id", "run_attempt"):
        if not manifest[key] or report.get(key) != manifest[key]:
            raise ValueError(f"wrong {key}")
        record[key] = manifest[key]
    results = status.suite_results([report], "migration", status.MIGRATION, record)
    passed = (set(results.values()) == {"PASS"} and report.get("first_status") == "PASS"
              and report.get("completed_baselines") == [version, "2.1.19", "2.2.2"]
              and report.get("cli_version") == manifest["cli_version"]
              and report.get("intervened") is False and report.get("intervention") == "none"
              and "previous_sha256" not in report)
    record.update(ci="PASS" if passed else "BLOCKED", migration=results)
    if reports:
        full, *rest = [status.load_report(path, record) for path in reports]
        record["image_id"] = full["image"]["id"]
        if "-preview." in version:
            record["preview"] = int(version.split(".")[-1])
        record = status.from_reports(record, full, report, *rest)
        passed = passed and status.complete_evidence(record)
        record["evidence"] = "PASS" if passed else "BLOCKED"
    print(json.dumps(record, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("migration", type=Path)
    parser.add_argument("--reports", type=Path, nargs="+", help="full, manual and both desktop/recovery pairs")
    args = parser.parse_args()
    raise SystemExit(check(args.directory, args.migration, args.reports))
