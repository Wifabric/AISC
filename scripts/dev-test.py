"""Linux tests from a disposable snapshot of this worktree, without a Docker socket."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(*args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, **kwargs)


def git(*args, **kwargs):
    flags = ["-c", "core.filemode=false"] if os.name == "nt" else []
    return run("git", *flags, *args, stdout=subprocess.PIPE, **kwargs).stdout.rstrip(b"\n")


def snapshot(directory):
    # Stage only in a private index. Keep ignored files, user configuration
    # and credentials out of the archive even when they are new.
    new = git("ls-files", "--others", "--exclude-standard", "-z")
    excluded = {".env", ".env.local", "api-keys", ".git-credentials", ".claude",
                ".claude_keys", ".cc-config", ".aisc", ".codex", "secrets"}
    for path in new.split(b"\0"):
        if excluded.intersection(Path(os.fsdecode(path)).parts):
            raise SystemExit("Refusing snapshot with untracked configuration or credentials.")
    index = directory / "index"
    shutil.copy(ROOT / os.fsdecode(git("rev-parse", "--git-path", "index")), index)
    objects = directory / "objects"
    objects.mkdir()
    original = git("rev-parse", "--path-format=absolute", "--git-path", "objects")
    env = dict(os.environ, GIT_INDEX_FILE=str(index), GIT_OBJECT_DIRECTORY=str(objects),
               GIT_ALTERNATE_OBJECT_DIRECTORIES=os.fsdecode(original))
    git("-c", "core.safecrlf=false", "add", "-A", env=env)
    tree = git("write-tree", env=env).decode()
    print("Testing tree", tree, flush=True)
    # Transfer original Git objects. Re-adding an extracted tar would normalize
    # legacy CRLF blobs in container/_bundle and invalidate vendor checksums.
    archive = directory / "source.pack"
    with archive.open("wb") as output:
        run("git", "pack-objects", "--revs", "--stdout", input=(tree + "\n").encode(),
            stdout=output, env=env)
    return archive, tree


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["full", "scoped", "smoke", "prepare"])
    parser.add_argument("--base", default="super-claude:latest")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="aisc-dev-") as tmp:
        directory = Path(tmp)
        context = directory / "deps"
        context.mkdir()
        for name in ("pyproject.toml", "workbench/package.json", "workbench/package-lock.json",
                     "scripts/dev-test.Dockerfile"):
            shutil.copy(ROOT / name, context)
        pins = dict(line.split("=", 1) for line in (ROOT / "config/versions.env").read_text(
            encoding="utf-8").splitlines() if line.startswith(("CLAUDE_CODE_VERSION=", "CC_SWITCH_VERSION=", "CODEX_VERSION=")))
        image = directory / "image"
        run("docker", "build", "--iidfile", image, "--build-arg", "BASE=" + args.base,
            "--build-arg", "CLAUDE_VERSION=" + pins["CLAUDE_CODE_VERSION"],
            "--build-arg", "CODEX_VERSION=" + pins["CODEX_VERSION"],
            "-f", context / "dev-test.Dockerfile", context)
        if args.mode == "prepare":
            run("docker", "tag", image.read_text().strip(), "aisc-dev-test:local")
            return
        archive, tree = snapshot(directory)
        command = ("git init -q && git index-pack --stdin && "
                   "git read-tree $SOURCE_TREE && git checkout-index -af && "
                   "git -c user.name=dev -c user.email=dev@example.org commit -qm snapshot && "
                   "git branch origin/develop HEAD && ")
        command += 'bash scripts/dev-test-run.sh "$TEST_MODE"'
        mounts = []
        if args.mode == "scoped":
            bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
            scope = directory / "scope"
            with scope.open("wb") as dst:
                run(bash if bash.exists() else "bash", "scripts/gate-scope.sh", stdout=dst)
            mounts = ["-v", f"{scope}:/tmp/changed:ro", "-e", "AISC_DOCKER_SCOPE=/tmp/changed"]
        with archive.open("rb") as source:
            run("docker", "run", "--rm", "-i", "--network=none", *mounts,
                "-e", "TEST_MODE=" + args.mode,
                "-e", "SOURCE_TREE=" + tree,
                "-e", "EXPECTED_CODEX=" + pins["CODEX_VERSION"],
                "-e", "EXPECTED_CLAUDE=" + pins["CLAUDE_CODE_VERSION"],
                "-e", "EXPECTED_CC=" + pins["CC_SWITCH_VERSION"].removeprefix("v"),
                image.read_text().strip(), command, stdin=source)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode)
