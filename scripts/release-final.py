"""Read-only by default. Publish exactly one new stable Workbench tag."""
import argparse
import importlib.util
from pathlib import Path
import re
import runpy
import time
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("release_preview", HERE / "release-preview.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
require = release.require
acceptance = runpy.run_path(str(HERE / "acceptance/status.py"))


def latest(workflow, branch, sha, events):
    page = release.api(f"actions/workflows/{workflow}/runs?head_sha={sha}&per_page=100")
    require(page["total_count"] <= 100, "Ambiguous run history")
    candidates = [r for r in page["workflow_runs"] if r["head_sha"] == sha
                  and r["head_branch"] == branch and r["event"] in events
                  and r["path"] == ".github/workflows/" + workflow
                  and r["repository"]["full_name"] == release.REPO
                  and (r.get("head_repository") or {}).get("full_name") == release.REPO]
    return max(candidates, key=lambda r: r["id"], default=None)


def check_ci(sha):
    runs = {}
    for workflow in release.WORKFLOWS:
        run = latest(workflow, "develop", sha, {"push", "workflow_dispatch"})
        require(run and run["status"] == "completed" and run["conclusion"] == "success",
                "Missing or non-green develop run: " + workflow)
        runs[workflow] = {k: run[k] for k in ("event", "id", "run_attempt")}
        print(workflow, run["event"], run["html_url"])
    return runs


def remote(tag):
    lines = release.retry_read(lambda: release.git(
        "ls-remote", "origin", "refs/heads/develop", "refs/tags/"+tag, "refs/tags/"+tag+"^{}"))
    refs = {ref: sha for sha, ref in (line.split() for line in lines.splitlines())}
    key = "refs/tags/" + tag
    return refs.get("refs/heads/develop"), refs.get(key+"^{}", refs.get(key))


def preflight(args, plan):
    require(release.git("rev-parse", "HEAD") == args.commit and not release.git("status", "--porcelain"),
            "Clean matching HEAD required")
    require(release.product_version() == args.version, "Version mismatch")
    require((release.ROOT / "docs/releases" / f"v{args.version}.md").is_file(), "Missing notes")
    require(args.evidence, "Need clean release gate evidence")
    release.check_evidence(args.evidence, args.commit)
    require(args.reports, "Need original preview reports")
    require(acceptance["check"](plan, args.reports, manifest=args.manifest,
                                manifest_sha256=args.manifest_sha256) == "ACCEPTED", "Unsigned preview")
    require(acceptance["plan_phase"]((plan/"README.md").read_text(encoding="utf8")) == "final",
            "Expected final release phase")
    require(remote("v"+args.version) == (args.commit, None), "Branch or tag changed")


def verify(version, sha, runs, wait):
    tag = "v"+version
    deadline = time.monotonic()+3600
    while True:
        require(remote(tag)[1] == sha, "Tag target mismatch")
        run = latest("nsis-installer.yml", tag, sha, {"push"})
        state = dict(version=version, tag=tag, commit=sha, ci=runs, run_id=run and run["id"],
                     status=run["status"] if run else "waiting", conclusion=run and run["conclusion"])
        release.persist(version, "release-state.json", state)
        if run and run["status"] == "completed":
            require(run["conclusion"] == "success", "NSIS failed")
            digest = release.verify_assets(version, final=True)
            release.persist(version, "candidate.json", dict(state, sha256=digest))
            return
        require(wait and time.monotonic() < deadline, "NSIS pending. Repeat without --publish.")
        time.sleep(60)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("commit")
    parser.add_argument("--decision", required=True, help="D-N for final publication")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--reports", nargs="+", type=Path)
    parser.add_argument("--manifest", type=Path, help="original preview candidate.json")
    parser.add_argument("--manifest-sha256", help="independent Actions digest of the preview manifest")
    args = parser.parse_args(argv)
    require(re.fullmatch(r"\d+\.\d+\.\d+", args.version) and re.fullmatch("[a-f0-9]{40}", args.commit),
            "Expected final version and full SHA")
    for opt in ([], ["--push"]):
        require(release.git("remote", "get-url", *opt, "--all", "origin") == f"https://github.com/{release.REPO}.git",
                "Unexpected origin")
    name = args.version + "-dev-plans"
    plan = release.ROOT / "docs/plans" / name
    if not plan.exists() and (release.ROOT / "docs/archive" / name).is_dir():
        plan = release.ROOT / "docs/archive" / name
    acceptance["require_decision"](plan, args.decision, "publish", args.version, "develop")
    tag = "v" + args.version
    _, target = remote(tag)
    require(target in (None, args.commit), "Tag target mismatch")
    runs = check_ci(args.commit)
    if target is not None:
        return verify(args.version, args.commit, runs, args.publish)
    require(plan.parent.name == "plans", "Archived plan cannot publish a new tag")
    preflight(args, plan)
    if not args.publish:
        return print("Preflight passed. No push.")
    print("Publishing", tag, args.commit, flush=True)
    release.git("push", "--no-follow-tags", "origin", args.commit+":refs/tags/"+tag)
    verify(args.version, args.commit, runs, True)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        raise SystemExit(f"GitHub HTTP {exc.code}. Check access or quota.")
    except (ValueError, OSError) as exc:
        raise SystemExit(f"STOP {exc}")
