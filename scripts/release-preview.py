"""Check develop CI, publish one immutable preview tag, verify CI artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = "Wifabric/AISC"
WORKFLOWS = ("workbench-ci.yml", "cli-sidecar.yml", "bundle-linux-macos.yml")


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def api(path):
    headers = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN") or os.getenv("AISC_GH_API_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    with urlopen(Request(f"https://api.github.com/repos/{REPO}/{path}", headers=headers), timeout=30) as response:
        return json.load(response)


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
    lines = git("ls-remote", "origin", "refs/heads/develop", f"refs/tags/v{base}-preview.*")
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
        print("Lead decision", args.decision)


def verify_assets(version):
    release = api("releases/tags/v" + version)
    require(release["tag_name"] == "v" + version and release["prerelease"] and not release["draft"],
            "Expected a published prerelease")
    assets = {item["name"]: item for item in release["assets"]}
    name = f"AISC-Workbench-{version}-setup.exe"
    folder = ROOT / ".tools/previews" / version
    folder.mkdir(parents=True, exist_ok=True)
    for filename in (name + ".sha256", name):
        item = assets[filename]
        url = f"https://github.com/{REPO}/releases/download/v{version}/{filename}"
        require(item["browser_download_url"] == url, "Unexpected asset URL")
        with urlopen(url, timeout=120) as response:
            blob = response.read()
        require(len(blob) == item["size"] > 0, "Incomplete asset")
        if filename != name:
            checksum = blob.decode("ascii").strip()
            require(re.fullmatch(r"[0-9a-f]{64}  " + re.escape(name), checksum), "Invalid checksum file")
        else:
            require(hashlib.sha256(blob).hexdigest() == checksum[:64], "Installer SHA256 mismatch")
            (folder / name).write_bytes(blob)
            (folder / (name + ".sha256")).write_text(checksum + "\n", encoding="ascii")
            print(folder / name, checksum[:64])


def verify(version, base, sha, wait):
    tag = "v" + version
    key = "refs/tags/" + tag
    deadline = time.monotonic() + (3600 if wait else 0)
    while True:
        remote = refs(base)
        require(remote.get(key + "^{}", remote.get(key)) == sha, "Tag target mismatch")
        run = latest("nsis-installer.yml", tag, sha)
        if run and run["status"] == "completed":
            require(run["conclusion"] == "success", run["html_url"])
            print(run["html_url"])
            return verify_assets(version)
        require(time.monotonic() < deadline, "NSIS not complete. Resume with -VerifyOnly")
        time.sleep(60)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("commit")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true")
    mode.add_argument("--verify-only", action="store_true")
    parser.add_argument("--decision")
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    match = re.fullmatch(r"((?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2})-preview\.([1-9][0-9]*)", args.version)
    require(match and re.fullmatch("[0-9a-f]{40}", args.commit), "Expected X.Y.Z-preview.N and full commit SHA")
    base, number = match.groups()
    remote = f"https://github.com/{REPO}.git"
    for opt in ([], ["--push"]):
        require(git("remote", "get-url", *opt, "--all", "origin") == remote, "Unexpected origin")
    if args.verify_only:
        check_ci(args.commit)
        return verify(args.version, base, args.commit, False)
    preflight(args, base, int(number))
    check_ci(args.commit)
    if not args.publish:
        return print("Checks passed. No tag pushed.")
    require(args.evidence, "Missing gate result")
    check_evidence(args.evidence, args.commit)
    preflight(args, base, int(number))
    git("push", "origin", f"{args.commit}:refs/tags/v{args.version}")
    verify(args.version, base, args.commit, True)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as error:
        raise SystemExit(f"GitHub HTTP {error.code}: {error.reason}. Check API quota and access.")
