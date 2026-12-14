"""Accept only a successful Cargo step for the exact clean release candidate."""
import json
import os
import subprocess
import sys

REPO = "Wifabric/AISC"


def accepts(head, run, jobs):
    return (
        run.get("head_sha") == head
        and run.get("path") == ".github/workflows/workbench-ci.yml"
        and run.get("conclusion") == "success"
        and run.get("event") in {"push", "workflow_dispatch"}
        and any(job.get("name") == "rust" and job.get("conclusion") == "success"
                and job.get("head_sha") == head
                and any(step.get("name") == "Cargo test" and step.get("conclusion") == "success"
                        for step in job.get("steps", []))
                for job in jobs)
    )


def main(run_id):
    if not run_id.isascii() or not run_id.isdigit():
        raise SystemExit("Expected numeric Workbench CI run ID")
    git = ["git", "-c", "core.filemode=false"] if os.name == "nt" else ["git"]
    if subprocess.check_output([*git, "status", "--porcelain"]):
        raise SystemExit("CI evidence requires a clean worktree")
    head = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    endpoint = f"repos/{REPO}/actions/runs/{run_id}"

    def fetch(path):
        return json.loads(subprocess.check_output(["gh", "api", "--hostname", "github.com", path]))

    run = fetch(endpoint)
    jobs = fetch(f"{endpoint}/attempts/{int(run['run_attempt'])}/jobs")["jobs"]
    if not accepts(head, run, jobs):
        raise SystemExit("No passing Workbench CI Cargo step for this commit")
    print(f"Rust PASS {head} https://github.com/{REPO}/actions/runs/{run_id}")


if __name__ == "__main__":
    main(sys.argv[1])
