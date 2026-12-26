"""Read-only inventory, scoped search and allowlisted diagnostic evidence."""
import argparse
import datetime
import json
from pathlib import Path
import re
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]


def inventory(pages):
    numbers = [n for page in pages for n in page["numbers"]]
    if (not pages or len(set(numbers)) != len(numbers)
            or any(p["partial"] or p["total"] != len(numbers) for p in pages)):
        raise ValueError("Incomplete or changing GitHub result, narrow the date range and retry")
    return sorted(numbers)


def query(kind, state, since):
    q = f"repo:Wifabric/AISC is:{kind} is:{state}"
    if since:
        q += f" updated:>={since}"
    cmd = ["gh", "api", "--hostname", "github.com", "--paginate", "--method", "GET",
           "search/issues", "-f", "q=" + q, "-f", "per_page=100", "--jq",
           "{total:.total_count,partial:.incomplete_results,numbers:[.items[].number]}"]
    try:
        pages = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("GitHub inventory unavailable. Check gh, access and connectivity.") from None
    return inventory([json.loads(line) for line in pages.splitlines()])


def search(pattern, include):
    cmd = ["rg", "-n"]
    if not include:
        cmd += ["-g", "!**/{fixtures,__fixtures__,tests,__tests__,archive,vendor,node_modules,_bundle,third_party}/**",
                "-g", "!*.{test,spec}.*", "-g", "!**/{__mocks__,testdata,dist,build,target}/**"]
    return subprocess.call([*cmd, "--", pattern, "."], cwd=ROOT)


def diagnose(command):
    # Never persist raw output, arguments, request bodies or exception text.
    folder = ROOT / ".tools/diagnostics"
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / (uuid.uuid4().hex + ".log")
    counts = {}
    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as proc, log.open("w") as out:
        for index, line in enumerate(proc.stdout, 1):
            for label in (b"PASS", b"FAIL", b"AssertionError", b"TimeoutExpired",
                          b"FileNotFoundError", b"workspace routing discovery timed out",
                          b"docker: Error", b"permission denied", b"Invalid candidate provider setting"):
                if re.search(rb"\b" + label + rb"\b", line):
                    key = label.decode()
                    counts[key] = counts.get(key, 0) + 1
                    print(index, key, file=out)
    print(f"exit={proc.returncode} events={counts} log={log}")
    return proc.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="mode")
    issues = sub.add_parser("inventory")
    issues.add_argument("--state", choices=["open", "closed"], default="open")
    issues.add_argument("--since", type=datetime.date.fromisoformat)
    grep = sub.add_parser("search")
    grep.add_argument("pattern")
    grep.add_argument("--include-all", action="store_true")
    sub.add_parser("diagnose").add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.mode == "inventory":
        for kind in ("issue", "pr"):
            result = query(kind, args.state, args.since)
            print(kind, len(result), result)
        return 0
    if args.mode == "search":
        return search(args.pattern, args.include_all)
    if not args.command:
        parser.error("diagnose requires a command")
    return diagnose(args.command)


if __name__ == "__main__":
    raise SystemExit(main())
