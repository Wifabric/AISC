"""Check develop CI, publish one immutable preview tag, verify CI artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import runpy
import ssl
from http.client import IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = "Wifabric/AISC"
WORKFLOWS = ("workbench-ci.yml", "cli-sidecar.yml", "bundle-linux-macos.yml")


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def retry_read(action):
    """Retry only reads. Never retry a push, certificate failure or invalid evidence."""
    for attempt in range(4):
        try:
            return action()
        except HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504):
                raise
            reason = f"HTTP {exc.code}"
        except (URLError, TimeoutError, ConnectionError, IncompleteRead, ssl.SSLEOFError,
                RemoteDisconnected, subprocess.CalledProcessError) as exc:
            cause = getattr(exc, "reason", exc)
            if isinstance(cause, ssl.SSLCertVerificationError):
                raise
            reason = type(cause).__name__
        if attempt == 3:
            raise SystemExit(f"{reason}: read retries exhausted. Check tag and resume with -VerifyOnly")
        print(f"{reason}: retrying read in {2**attempt}s", flush=True)
        time.sleep(2**attempt)


def read_url(request, timeout, size=None):
    def fetch():
        with urlopen(request, timeout=timeout) as response:
            data = response.read()
        if size is not None and len(data) != size:
            raise IncompleteRead(data, size)
        return data
    return retry_read(fetch)


def release_dir(version):
    if "-preview." in version:
        return ROOT / ".tools/previews" / version
    return ROOT / ".tools/releases" / ("v" + version)


def persist(version, name, data):
    folder = release_dir(version)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf8")
    tmp.replace(path)


def api(path):
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN") or os.getenv("AISC_GH_API_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    return json.loads(read_url(Request(f"https://api.github.com/repos/{REPO}/{path}", headers=headers), 30))


def latest(workflow, ref, sha):
    page = api(f"actions/workflows/{workflow}/runs?head_sha={sha}&event=push&per_page=100")
    require(page["total_count"] <= 100, "Ambiguous run history")
    matches = [r for r in page["workflow_runs"] if r["head_sha"] == sha
               and r["head_branch"] == ref and r["event"] == "push"]
    return max(matches, key=lambda r: r["id"], default=None)


def check_ci(sha):
    for workflow in WORKFLOWS:
        run = latest(workflow, "develop", sha)
        require(run and run["status"] == "completed" and run["conclusion"] == "success",
                f"Missing or non-green develop push: {workflow} {sha}")
        print(workflow, run["html_url"])


def check_evidence(file, sha):
    data = json.loads(file.read_text(encoding="utf-8"))
    require(data["scope"] == "release" and data["status"] == "PASS" and data["exit_code"] == 0
            and data["sha"] == data["after"]["sha"] == sha and not data["dirty"] and not data["after"]["dirty"],
            "Clean release PASS required for this exact commit")
    log = (file.parent / "gate.log").read_bytes()
    require(hashlib.sha256(log).hexdigest() == data["log_sha256"], "Gate log mismatch")


def refs(base):
    lines = retry_read(lambda: git("ls-remote", "origin", "refs/heads/develop", f"refs/tags/v{base}-preview.*"))
    return {name: sha for sha, name in (line.split() for line in lines.splitlines())}


def product_version():
    return json.loads((ROOT / "workbench/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"]


def preflight(args, base, number):
    require(git("rev-parse", "HEAD") == args.commit and not git("status", "--porcelain"), "Clean matching HEAD required")
    require(product_version() == base, "Version mismatch")
    remote = refs(base)
    require(remote.get("refs/heads/develop") == args.commit, "origin/develop changed")
    prior = [int(k.split(".")[-1]) for k in remote if k.startswith("refs/tags/") and not k.endswith("^{}")]
    require(number > max(prior, default=0), "Preview already used or older")
    if len(prior) >= 3:
        require(args.decision and args.decision.strip(), "Preview limit reached. Supply lead decision reference")
    if args.decision or getattr(args, "publish", False):
        path, _, ref = (args.decision or "").partition("#")
        expected = f"docs/plans/{base}-dev-plans/decisions.md"
        require(path == expected, "Expected project decisions.md#D-N")
        validator = runpy.run_path(str(ROOT / "scripts/acceptance/decision.py"))["require_decision"]
        try:
            validator((ROOT / path).parent, ref, "publish", f"{base}-preview.{number}", "develop")
        except (ValueError, OSError) as exc:
            raise SystemExit(f"Invalid publish decision: {exc}") from exc
        print("Lead decision", args.decision)


def verify_assets(version, *, final=False):
    release = api("releases/tags/v" + version)
    require(release["tag_name"] == "v" + version and release["prerelease"] is (not final) and not release["draft"],
            "Unexpected release type or draft")
    assets = {item["name"]: item for item in release["assets"]}
    name = f"AISC-Workbench-{version}-setup.exe"
    folder = release_dir(version)
    folder.mkdir(parents=True, exist_ok=True)
    for filename in (name + ".sha256", name):
        item = assets[filename]
        if final:
            require(item["state"] == "uploaded" and item.get("digest"), "Missing final asset metadata")
        url = f"https://github.com/{REPO}/releases/download/v{version}/{filename}"
        require(item["browser_download_url"] == url, "Unexpected asset URL")
        cached = folder / filename
        if (filename == name and item.get("digest") and cached.is_file() and cached.stat().st_size == item["size"]
                and hashlib.sha256(cached.read_bytes()).hexdigest() == checksum[:64]):
            blob = cached.read_bytes()
        else:
            blob = read_url(url, 120, item["size"])
        if item.get("digest"):
            require(item["digest"] == "sha256:" + hashlib.sha256(blob).hexdigest(), "Release digest mismatch")
        require(len(blob) == item["size"] > 0, "Incomplete asset")
        if filename != name:
            checksum = blob.decode("ascii").strip()
            require(re.fullmatch(r"[0-9a-f]{64}  " + re.escape(name), checksum), "Invalid checksum file")
        else:
            require(hashlib.sha256(blob).hexdigest() == checksum[:64], "Installer SHA256 mismatch")
            if not cached.is_file() or hashlib.sha256(cached.read_bytes()).hexdigest() != checksum[:64]:
                partial = cached.with_suffix(".download")
                partial.write_bytes(blob)
                partial.replace(cached)
            (folder / (name + ".sha256")).write_text(checksum + "\n", encoding="ascii")
            print(folder / name, checksum[:64])
            return checksum[:64]


def verify(version, base, sha, wait):
    tag = "v" + version
    key = "refs/tags/" + tag
    deadline = time.monotonic() + (3600 if wait else 0)
    previous = None
    while True:
        remote = refs(base)
        require(remote.get(key + "^{}", remote.get(key)) == sha, "Tag target mismatch")
        run = latest("nsis-installer.yml", tag, sha)
        state = dict(version=version, commit=sha, tag=tag, run_id=run and run["id"],
                     status=run["status"] if run else "waiting", conclusion=run and run.get("conclusion"))
        if state != previous:
            persist(version, "release-state.json", state)
            print("NSIS", state["run_id"], state["status"], state["conclusion"], flush=True)
            previous = state
        if run and run["status"] == "completed":
            require(run["conclusion"] == "success", run["html_url"])
            print(run["html_url"])
            digest = verify_assets(version)
            persist(version, "candidate.json", dict(state, sha256=digest))
            return
        require(time.monotonic() < deadline, "NSIS not complete. Resume with -VerifyOnly")
        time.sleep(60)


def check_readiness(version, path):
    require(path, "Run scripts/acceptance/vm/readiness.ps1 and supply --readiness for this preview")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    cases = data.get("scenarios", {})
    require(isinstance(cases, dict) and data.get("checked") and data.get("fallback"),
            "Missing readiness evidence")
    require(data.get("version") == version and set(cases) == {"Fresh", "Recovery", "ImageRetry", "LowSpace"}
            and data.get("readOnlyPreflight") in ("READY", "MISSING_ENV")
            and all(v in ("AUTH_REQUIRED", "MISSING_ENV") for v in cases.values())
            and (data["readOnlyPreflight"] == "READY" or set(cases.values()) == {"MISSING_ENV"}),
            "Invalid or stale preview readiness")
    print("Guest planning only", cases, data["fallback"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("commit")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--verify-only", action="store_true")
    parser.add_argument("--decision")
    parser.add_argument("--readiness", type=Path)
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    match = re.fullmatch(r"((?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2})-preview\.([1-9][0-9]*)", args.version)
    require(match and re.fullmatch("[0-9a-f]{40}", args.commit), "Expected X.Y.Z-preview.N and full commit SHA")
    base, number = match.groups()
    remote = f"https://github.com/{REPO}.git"
    for opt in ([], ["--push"]):
        require(git("remote", "get-url", *opt, "--all", "origin") == remote, "Unexpected origin")
    if args.publish:
        existing = refs(base)
        tag = "refs/tags/v" + args.version
        if tag in existing:
            require(existing.get(tag + "^{}", existing[tag]) == args.commit, "Tag target mismatch")
            print("Tag exists. Resuming verification only.")
            check_ci(args.commit)
            return verify(args.version, base, args.commit, True)
    if args.verify_only:
        check_ci(args.commit)
        return verify(args.version, base, args.commit, False)
    preflight(args, base, int(number))
    check_ci(args.commit)
    if not args.publish:
        return print("Checks passed. No tag pushed.")
    check_readiness(args.version, args.readiness)
    require(args.evidence, "Missing gate result")
    check_evidence(args.evidence, args.commit)
    preflight(args, base, int(number))
    tag = "refs/tags/v" + args.version
    persist(args.version, "release-state.json", dict(version=args.version, commit=args.commit,
                                                   tag="v" + args.version, status="pushing"))
    try:
        git("push", "origin", f"{args.commit}:{tag}")
    except subprocess.CalledProcessError:
        require(refs(base).get(tag) == args.commit, "Push unresolved. Inspect remote; never force-push.")
    verify(args.version, base, args.commit, True)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit(f"GitHub HTTP {error.code}: {error.reason}. Check API quota and access.")
