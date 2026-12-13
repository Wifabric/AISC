import hashlib
import os
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("tools", ROOT / "scripts/worktree-tools.py")
tools = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tools)


@pytest.mark.parametrize("name", ["..", ".", "", "../other", "x/y", r"x\y", "C:bad"])
def test_rejects_unsafe_name_before_git(tmp_path, name):
    with pytest.raises(SystemExit):
        tools.finish(tmp_path, name, True)


def test_dependency_error_precedes_compilation(tmp_path):
    with pytest.raises(SystemExit, match="aisc-x86_64-pc-windows-msvc.exe"):
        tools.dependencies(tmp_path)


def test_archive_and_refuse_unaccounted_files(tmp_path, monkeypatch):
    source = tmp_path / "integration"
    root = tmp_path / ".codex/worktrees/b50/AISC"
    root.mkdir(parents=True)
    source.mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(tools, "source_for", lambda s, branch: root if branch=="ticket" else source)
    removed = []
    def git(cwd, *args):
        if args[0] == "branch":
            return "ticket"
        if args[0] == "rev-parse":
            return str(tmp_path) if "--git-common-dir" in args else "a"*40
        if args[0] == "ls-files":
            assert args[-2:] == ("--", ".")
            return ".tools/gates/run/gate.log\0" + ("keep" if (root/"keep").exists() else "")
        if args[:2] == ("worktree", "remove"):
            assert args[2:] == (str(root),)
            removed.append(args[2])
            return ""
        return ""
    monkeypatch.setattr(tools, "git", git)
    tools.register(root, source, "integration", {})
    evidence = root/".tools/gates/run/gate.log"
    evidence.parent.mkdir(parents=True)
    evidence.write_bytes(b"gate")
    (root/"keep").touch()
    with pytest.raises(SystemExit, match="unclassified"):
        tools.finish(source, "b50", True)
    assert not removed
    (root/"keep").unlink()
    tools.finish(source, "b50", False)
    assert not removed and not (source/".tools/worktree-archive").exists()
    # Mock Git leaves the checkout in place. The postcondition must catch that.
    with pytest.raises(SystemExit, match="incomplete"):
        tools.finish(source, "b50", True)
    manifest = next(source.rglob("manifest.json"))
    assert removed == [str(root)]
    assert json.loads(manifest.read_text())["files"][evidence.relative_to(root).as_posix()] == hashlib.sha256(b"gate").hexdigest()


def test_link_escape(tmp_path):
    other = tmp_path/"outside"
    other.mkdir()
    try:
        (tmp_path/"link").symlink_to(other,target_is_directory=True)
    except OSError:
        if not shutil.which("pwsh") or tools.os.name != "nt":
            pytest.skip("symlinks unavailable")
        subprocess.run(["pwsh", "-NoProfile", "-Command",
                        "New-Item -ItemType Junction -Path link -Target (Resolve-Path outside).Path -ErrorAction Stop"],
                       cwd=tmp_path, check=True)
    with pytest.raises(SystemExit,match="unexpected link"):
        tools.plain_path(tmp_path, "link/child")


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell 7 unavailable")
def test_vm_scripts_parse_and_refuse_wrong_guest(tmp_path):
    vm = ROOT / "scripts/acceptance/vm"
    subprocess.run(["pwsh","-NoProfile","-Command",
        "Get-ChildItem *.ps1 | ForEach-Object { $e=$null; [void][Management.Automation.Language.Parser]::ParseFile($_.FullName,[ref]$null,[ref]$e); if ($e) {throw $e[0]} }"],check=True,cwd=vm)
    result = subprocess.run(["pwsh","-NoProfile","-File",str(vm/"guest.ps1"),"-Installer","none",
        "-OutputDir",str(tmp_path/"out"),"-Scenario","Fresh","-GuestUUID","wrong","-Execute"],capture_output=True)
    assert result.returncode and not (tmp_path/"out").exists()


def test_scan_never_follows_unregistered_junctions(tmp_path,monkeypatch):
    root = tmp_path/".codex/worktrees/t1/AISC"
    source = tmp_path/"source"
    root.mkdir(parents=True)
    source.mkdir()
    outside = tmp_path/"outside"
    outside.mkdir()
    if tools.os.name == "nt":
        subprocess.run(["pwsh","-NoProfile","-Command",
                        "New-Item -ItemType Junction -Path other -Target $env:AISC_OUTSIDE -ErrorAction Stop"],
                       env=dict(tools.os.environ,AISC_OUTSIDE=str(outside)),cwd=root,check=True)
    else:
        (root/"other").symlink_to(outside,target_is_directory=True)
    monkeypatch.setattr(Path,"home",lambda:tmp_path)
    monkeypatch.setattr(tools,"source_for",lambda s,b: root if b=="ticket" else source)
    def git(cwd,*args):
        if args[0] == "branch":
            return "ticket"
        if args[0] == "rev-parse":
            return str(tmp_path) if "--git-common-dir" in args else "a"*40
        assert args[0] in ("status","merge-base")
        return ""
    monkeypatch.setattr(tools,"git",git)
    tools.register(root,source,"integration",{})
    with pytest.raises(SystemExit,match="unsafe link"):
        tools.finish(source,"t1",True)
    assert outside.exists()


@pytest.mark.skipif(os.name != "nt" or not shutil.which("pwsh"), reason="Windows PowerShell 7 required")
def test_vm_identity_accepts_only_expected_local_console():
    vm = ROOT / "scripts/acceptance/vm"
    script = """
    $ErrorActionPreference = 'Stop'
    $env:SESSIONNAME = 'Console'
    $env:GITHUB_ACTIONS = $null
    $uuid = '12345678-1234-4321-8765-0123456789ab'
    function Get-CimInstance { @{Model='VMware'; UUID=$uuid} }
    & ./check-identity.ps1 -GuestUUID $uuid
    $env:GITHUB_ACTIONS = 'true'
    try { & ./check-identity.ps1 -GuestUUID $uuid } catch { exit 0 }
    exit 1
    """
    subprocess.run(["pwsh", "-NoProfile", "-Command", script], cwd=vm, check=True)
