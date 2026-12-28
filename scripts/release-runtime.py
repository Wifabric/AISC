"""Release-only probes. A skipped probe never counts as a pass."""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def probe(args, expected, cwd=ROOT, **env):
    environment = {**os.environ, **env}
    environment.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run(args, cwd=cwd, env=environment,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    log = result.stdout.decode("utf-8", "replace")
    print(log, flush=True)
    result.check_returncode()
    if not re.search(expected, re.sub(r"\x1b\[[0-9;]*m", "", log)):
        raise SystemExit("Release probe did not execute all required tests")


def main():
    probe([sys.executable, "scripts/provider-regression.py", "--full"],
          r"(?m)^provider regression full PASS\s*$")
    pins = dict(line.split("=", 1) for line in (ROOT / "config/versions.env").read_text(
        encoding="utf-8").splitlines() if line.startswith(("CLAUDE_CODE_VERSION=", "CODEX_VERSION=", "CC_SWITCH_VERSION=")))
    mounts = []
    for name in ("container", "tests", "src", "scripts", "config"):
        mounts.extend(["-v", f"{ROOT / name}:/root/app/projects/AISC/{name}:ro"])
    # A fresh network namespace per engine isolates native daemon ports.
    for agent in ("claude", "codex"):
        probe(["docker", "run", "--rm", "--pull=never", "--network=none", *mounts,
               "-e", "EXPECTED_CODEX=" + pins["CODEX_VERSION"],
               "-e", "EXPECTED_CLAUDE=" + pins["CLAUDE_CODE_VERSION"],
               "-e", "EXPECTED_CC=" + pins["CC_SWITCH_VERSION"].removeprefix("v"),
               "aisc-dev-test:local", "bash scripts/dev-test-run.sh picker " + agent],
              rf"(?m)^native route PASS {agent}\s*$")
    probe([sys.executable, "-m", "pytest", "-q", "-s",
           "tests/integration/docker/test_docker_socket_restart.py"], r"\b[1-9]\d* passed\b(?!, \d+ skipped)")


if __name__ == "__main__":
    main()
