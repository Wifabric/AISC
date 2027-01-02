"""Record one local gate run, including interruptions and partial coverage."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf-8").strip()


def paths(base):
    if not base:
        return []
    files = set()
    for cmd in (("diff", "--name-only", "--no-renames", base + "...HEAD"),
                ("diff", "--name-only", "--no-renames", "--cached"),
                ("diff", "--name-only", "--no-renames"),
                ("ls-files", "--others", "--exclude-standard")):
        output = subprocess.check_output(["git", *cmd, "-z"], cwd=ROOT)
        files.update(os.fsdecode(path) for path in output.split(b"\0") if path)
    return sorted(files)


def input_digest():
    # Index object IDs cover clean files. Hash local overrides including untracked files.
    index = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=ROOT)
    digest = hashlib.sha256(index)
    for name in paths("HEAD"):
        path = ROOT / name
        digest.update(os.fsencode(name) + b"\0")
        if path.is_symlink():
            digest.update(b"L" + os.fsencode(os.readlink(path)) + b"\0")
        elif path.is_file():
            with path.open("rb") as stream:
                digest.update(b"F" + hashlib.file_digest(stream, "sha256").digest())
        else:
            digest.update(b"-")
    return digest.hexdigest()


def state():
    return {"sha": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
            "input_sha256": input_digest(),
            "dirty": git("status", "--porcelain=v1", "-uall").splitlines()}


def verdict(code, log):
    clean = re.sub(r"\x1b\[[0-9;]*m", "", log).strip()
    if re.search(r"(?m)^LOCAL GATES: PARTIAL.*\Z", clean) and code in (0, 3):
        return "PARTIAL"
    if code or "LOCAL GATES: FAIL" in clean:
        return "FAIL"
    return "PASS" if clean.splitlines()[-1:] == ["LOCAL GATES: PASS"] else "UNKNOWN"


def gate_output(wrapper_code, output):
    # Preserve the Bash status independently of PowerShell's process status.
    marker = re.search(r"(?m)^AISC_GATE_EXIT=(\d+)\s*\Z", output)
    if not marker:
        return wrapper_code, output
    return int(marker[1]), output[:marker.start()]


def version(tool):
    try:
        return subprocess.check_output([tool, "--version"], timeout=10,
                                       stderr=subprocess.STDOUT, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def now():
    return datetime.now(timezone.utc).isoformat()


def save(folder, data):
    tmp = folder / "result.tmp"
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / "gate-result.json")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scoped", action="store_true")
    mode.add_argument("--release", action="store_true")
    parser.add_argument("--base")
    args = parser.parse_args()
    if args.base and not args.scoped:
        parser.error("--base requires --scoped")
    scope = "release" if args.release else "scoped" if args.scoped else "full"
    folder = ROOT / ".tools/gates" / uuid.uuid4().hex[:12]
    folder.mkdir(parents=True)
    log = folder / "gate.log"
    print(log, flush=True)
    env = os.environ.copy()
    env["AISC_GATE_CAPTURE"] = "1"
    env.pop("AISC_DOCKER_SCOPE", None)
    env.pop("AISC_GATE_BASE", None)
    if args.release:
        env.pop("PYTEST_ADDOPTS", None)
    base = git("rev-parse", "--verify", "--end-of-options", (args.base or "origin/develop") + "^{commit}") if args.scoped else None
    if base:
        env["AISC_GATE_BASE"] = base
    start = time.monotonic()
    data = dict(state(), worktree=str(ROOT), scope=scope, base=base, paths=paths(base), started=now(),
                tools={t: version(t) for t in ("git", "python", "node", "cargo", "docker")},
                status="UNKNOWN", log=str(log))
    save(folder, data)
    cmd = (["pwsh", "-NoProfile", "-File", "scripts/local-gates.ps1"] +
           ([] if scope == "full" else ["-" + scope.title()])) if os.name == "nt" else (
           ["bash", "scripts/local-gates.sh"] + ([] if scope == "full" else ["--" + scope]))
    with log.open("wb") as out:
        code = subprocess.call(cmd, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    raw = log.read_bytes()
    try:
        output = raw.decode("utf-8")
    except UnicodeDecodeError:
        output = raw.decode("mbcs" if os.name == "nt" else "utf-8", "replace")
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    wrapper_code = code
    code, output = gate_output(wrapper_code, output)
    result = verdict(code, output)
    if wrapper_code and wrapper_code != code:
        result = "FAIL"
    after = state()
    if any(data[k] != after[k] for k in after) or (
            args.release and result == "PASS" and data["dirty"]):
        result = "UNKNOWN"
    summary = [line.strip() for line in output.splitlines() if re.search(
        r"^docs: |^=== |\d+ passed|test result:|\d+ skipped|\d+ warnings|LOCAL GATES:|^\[i18n\]", line)]
    data.update(status=result, exit_code=code, wrapper_exit_code=wrapper_code, after=after, ended=now(),
                seconds=round(time.monotonic() - start, 2), summary=summary,
                log_sha256=hashlib.sha256(raw).hexdigest())
    save(folder, data)
    report = f"# {scope} · {result}\n\n{data['sha']} · {data['seconds']}s · exit {code} · wrapper {wrapper_code} · [log](gate.log)\n\n" + "\n".join("- " + s for s in summary)
    (folder / "evidence.md").write_text(report + "\n", encoding="utf-8")
    print(report)
    return 0 if result == "PASS" else 3 if result == "PARTIAL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
