"""Windows build dependencies and opt-in cleanup of a registered, merged worktree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

MODULES = "workbench/node_modules"
BIN = "workbench/src-tauri/binaries"
BUNDLE = "workbench/src-tauri/nsis/bundle"
SHARED = (MODULES, BIN, BUNDLE)


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def git(root, *args):
    return subprocess.check_output(["git", "-c", "core.filemode=false", "-C", root, *args],
                                   text=True, encoding="utf8").strip()


def link(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) &
                                     stat.FILE_ATTRIBUTE_REPARSE_POINT)


def plain_path(base, relative):
    """Forbid intermediate links, including ones pointing inside this tree."""
    path = base
    for part in Path(relative).parts:
        require(part not in ("..", ".") and not Path(part).anchor, "invalid path")
        path = path / part
        require(not os.path.lexists(path) or not link(path), f"unexpected link: {path}")
    return path


def source_for(root, branch):
    for block in git(root, "worktree", "list", "--porcelain").split("\n\n"):
        lines = block.splitlines()
        if "branch refs/heads/" + branch in lines:
            return Path(lines[0].removeprefix("worktree ")).resolve(strict=True)
    raise SystemExit("local integration checkout required")


def dependencies(base):
    required = [MODULES + "/@rollup/rollup-win32-x64-msvc", MODULES + "/.bin/vitest.cmd",
                BIN + "/aisc-x86_64-pc-windows-msvc.exe", BUNDLE + "/aisc-bundle/container/Dockerfile"]
    missing = [f for f in required if not (base / f).exists()]
    require(not missing, f"missing Windows resources under {base}: {missing}")
    with (base / required[2]).open("rb") as stream:
        require(stream.read(2) == b"MZ", "invalid Windows sidecar")
    for cmd in ([sys.executable, "-c", "import pytest,sys;assert sys.version_info >= (3,11)"],
                ["node", "-e", "require('rollup');require('esbuild').transformSync('1');if(process.platform!=='win32'||parseInt(process.versions.node)<22)process.exit(1)"],
                ["rustc", "--version"], ["cargo", "--version"]):
        subprocess.run(cmd, cwd=base / "workbench", check=True)
    target = Path(os.getenv("CARGO_TARGET_DIR", base / "workbench/src-tauri/target")).resolve()
    parent = target
    while not parent.exists():
        parent = parent.parent
    require(parent.is_dir() and os.access(parent, os.W_OK), f"unusable cargo target: {target}")
    host = subprocess.check_output(["rustc", "-vV"], text=True)
    require("host: x86_64-pc-windows-msvc" in host, "Windows MSVC x64 Rust required")
    print("Windows dependencies OK. Rust target:", target)


def prepare(root, branch, init):
    source = source_for(root, branch)
    require(git(root, "rev-parse", "HEAD") == git(source, "rev-parse", "HEAD"), "base changed")
    if init:
        require(source != root, "cannot initialize integration checkout")
        dependencies(source)
    links = {}
    for name in SHARED:
        dst = root / name
        plain_path(root, Path(name).parent)
        src = plain_path(source, name)
        if init and not os.path.lexists(dst):
            dst.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["pwsh", "-NoProfile", "-Command",
                            "New-Item -ItemType Junction -Path $env:AISC_DST -Target $env:AISC_SRC -ErrorAction Stop | Out-Null"],
                           env=dict(os.environ, AISC_DST=str(dst), AISC_SRC=str(src)), check=True)
        if os.path.lexists(dst) and link(dst):
            require(dst.resolve(strict=True) == src, f"wrong junction target: {dst}")
            links[name] = str(src)
    dependencies(root)
    if init:
        register(root, source, branch, links)


def register(root, source, branch, links):
    allowed = Path.home() / ".codex/worktrees"
    require(root != source and root.parent.parent == allowed.resolve() and root.name == "AISC",
            "only dedicated Codex worktrees may be registered")
    child = git(root, "branch", "--show-current")
    require(child and child not in ("develop", "main", branch), "invalid ticket branch")
    require(Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
            == Path(git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve(),
            "different repository")
    path = plain_path(source, Path(".tools/worktree-registry") / (root.parent.name + ".json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = dict(root=str(root), source=str(source), branch=branch, child=child,
                base=git(root, "rev-parse", "HEAD"), links=links)
    if path.exists():
        require(json.loads(path.read_text(encoding="utf8")) == meta, "registration conflict")
    else:
        with path.open("x", encoding="utf8") as f:
            json.dump(meta, f)
    print("registered", path)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def finish(source, name, apply):
    require(name and name not in (".", "..") and "/" not in name and "\\" not in name and ":" not in name and Path(name).name == name, "invalid worktree name")
    registry = plain_path(source, Path(".tools/worktree-registry") / (name + ".json"))
    meta = json.loads(registry.read_text(encoding="utf8"))
    root = plain_path((Path.home()/".codex/worktrees").resolve(), Path(name)/"AISC")
    require(root.is_dir() and root != source and meta["root"] == str(root) and meta["source"] == str(source),
            "registration mismatch")
    require(source_for(source, meta["child"]) == root and source_for(source, meta["branch"]) == source,
            "worktree moved or branch changed")
    head = git(root, "rev-parse", "HEAD")
    require(not git(root, "status", "--porcelain", "--untracked-files=all"), "dirty tree")
    for first, second in [(meta["base"], head), (head, git(source, "rev-parse", "HEAD"))]:
        git(source, "merge-base", "--is-ancestor", first, second)
    links, evidence = [], []
    for folder, dirs, files in os.walk(root, onerror=lambda e: sys.exit(str(e))):
        for entry in dirs[:] + files:
            item = Path(folder) / entry
            rel = item.relative_to(root).as_posix()
            if link(item):
                require(rel in SHARED and rel in meta["links"] and entry in dirs
                        and item.resolve(strict=True) == plain_path(source, rel) == Path(meta["links"][rel]),
                        f"unsafe link {rel}")
                dirs.remove(entry)
                links.append(item)
            elif entry in files and (rel.startswith(".tools/gates/") or
                                     (rel.endswith(".log") and item.parent in (root, root/".tools"))):
                evidence.append(rel)
    require(len(links) == len(meta["links"]), "registered links changed")
    # Git for Windows descends into ignored junctions unless explicitly excluded.
    excludes = [":(exclude,top)" + rel for rel in meta["links"]]
    ignored = git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", ".", *excludes)
    for rel in ignored.split("\0"):
        require(not rel or rel in evidence or rel.rstrip("/") in meta["links"]
                or ("/__pycache__/" in rel and rel.endswith(".pyc")) or rel.startswith((".pytest_cache/", ".ruff_cache/")),
                f"preserve unclassified ignored file: {rel}")
    archive = plain_path(source, Path(".tools/worktree-archive") / name / head)
    print("archive", archive, "files", len(evidence), "junctions", len(links), "apply", apply)
    if not apply:
        return
    archive.mkdir(parents=True, exist_ok=False)
    manifest = {}
    for rel in evidence:
        dst = archive / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, dst)
        manifest[rel] = digest(dst)
        require(manifest[rel] == digest(root / rel), "archive mismatch")
    (archive / "manifest.json").write_text(json.dumps(dict(meta, files=manifest), indent=2), encoding="utf8")
    require(git(root, "rev-parse", "HEAD") == head and not git(root, "status", "--porcelain"), "changed")
    for item in links:
        require(link(item) and item.resolve(strict=True) == source/item.relative_to(root), "link changed")
        if item.is_symlink():
            item.unlink()
        else:
            item.rmdir()  # Windows junction only, never recursively remove its target.
    git(source, "worktree", "remove", str(root))
    require(not root.exists() and all((source/r).exists() for r in meta["links"]), "cleanup incomplete")
    registry.rename(archive/"registration.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("check", "init", "finish"))
    parser.add_argument("name", help="integration branch for check/init, registered directory name for finish")
    parser.add_argument("--apply", action="store_true", help="finish only; default is audit")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.action == "finish":
        finish(root, args.name, args.apply)
    else:
        prepare(root, args.name, args.action == "init")
