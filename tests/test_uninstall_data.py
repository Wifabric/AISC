"""Disposable replicas of the Windows data layout. Never use a real profile."""
import json

import pytest

from aisc.application.toolchain import prepare_toolchain
from aisc.application.uninstall_data import clean_user_data


@pytest.fixture
def profile(tmp_path, monkeypatch):
    root = tmp_path / "用户 数据"
    monkeypatch.setenv("AISC_DATA_ROOT", str(root))
    for key in ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME"):
        monkeypatch.setenv(key, str(tmp_path / key))
    (root / "config").mkdir(parents=True)
    (root / "config/history.json").write_text('{"schema_version":1,"workspaces":[]}')
    return root


@pytest.mark.parametrize("data,tools", [(False, False), (False, True), (True, False), (True, True)])
def test_independent_cleanup(profile, data, tools):
    workspace = profile / "workspaces" / ("sha256-v1-" + "1" * 64)
    toolchain = prepare_toolchain(workspace)
    session = workspace / "claude/session.json"
    session.parent.mkdir()
    project = profile / "project.py"
    cli = profile / "aisc.exe"
    for path in (session, project, cli):
        path.write_text("keep")
    seen = []

    def approve(message):
        seen.append(message)
        return True

    assert clean_user_data(data, tools, approve)
    assert session.exists() == (not data)
    assert (profile / "config/history.json").exists() == (not data)
    assert toolchain.exists() == (not tools)
    assert project.read_text() == cli.read_text() == "keep"
    if data or tools:
        assert str(profile) in seen[0] and "不可恢复" in seen[0]
    else:
        assert not seen


@pytest.mark.parametrize("unsafe", ["profile", "unknown", "project", "nested", "alias"])
def test_ambiguous_ownership_stops_before_any_deletion(profile, monkeypatch, unsafe):
    history = profile / "config/history.json"
    if unsafe == "profile":
        monkeypatch.setenv("USERPROFILE", str(profile))
    elif unsafe == "unknown":
        history.write_text("{}")
    elif unsafe == "project":
        (profile / "config/.git").mkdir()
    elif unsafe == "nested":
        history.write_text(json.dumps({"schema_version": 1, "workspaces": [
            {"path": str(profile / "cache/project")}
        ]}))
        (profile / "cache/project").mkdir(parents=True)
    elif unsafe == "alias":
        (profile / "cache/toolchain").mkdir(parents=True)
    with pytest.raises(ValueError):
        clean_user_data(True, False, lambda _: True)
    assert history.exists()


def test_cancel_keeps_legacy_and_current_data(profile, monkeypatch):
    legacy = profile.parent / "APPDATA/cn.aisc.workbench"
    legacy.mkdir(parents=True)
    settings = legacy / "settings.json"
    settings.write_text('{"schema_version":1}')
    project = legacy / "notes.txt"
    project.write_text("keep")
    prompts = []
    assert not clean_user_data(True, False, lambda text: prompts.append(text))
    assert str(legacy) in prompts[0]
    assert settings.exists() and (profile / "config/history.json").exists()
    assert clean_user_data(True, False, lambda _: True)
    assert project.exists() and not settings.exists()


def test_cli_refuses_unattended_cleanup(profile):
    import subprocess
    import sys
    result = subprocess.run([sys.executable, "-m", "aisc", "maintenance", "uninstall-data",
                             "--personal", "--yes"], capture_output=True, timeout=15)
    assert result.returncode != 0
    assert (profile / "config/history.json").exists()
    help_text = subprocess.check_output([sys.executable, "-m", "aisc", "maintenance",
                                         "uninstall-data", "--help"])
    assert b"--personal" in help_text and b"--toolchains" in help_text


def test_toolchain_inside_a_registered_project_is_protected(profile):
    ws = profile / "workspaces" / ("sha256-v1-" + "2" * 64)
    tool = prepare_toolchain(ws)
    (profile / "config/history.json").write_text(json.dumps({
        "schema_version": 2, "workspaces": [{"path": str(tool / "project")}]}))
    with pytest.raises(ValueError):
        clean_user_data(False, True, lambda _: True)
    assert tool.exists()


def test_link_to_external_project_stops_the_entire_plan(profile):
    import os
    import subprocess
    external = profile.parent / "external"
    external.mkdir()
    marker = external / "notes.txt"
    marker.write_text("protected")
    link = profile / "cache"
    if os.name == "nt":
        subprocess.run(["pwsh", "-NoProfile", "-Command",
                        "New-Item -ItemType Junction -Path ./cache -Target (Resolve-Path ../external).Path"],
                       cwd=profile, check=True)
    else:
        link.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError):
        clean_user_data(True, False, lambda _: True)
    assert (profile / "config/history.json").exists()
    assert marker.read_text() == "protected"


def test_known_workspace_files_and_unrelated_config(profile):
    ws = profile / "workspaces" / ("sha256-v1-" + "a" * 64)
    ws.mkdir(parents=True)
    record = ws / "containers.json"
    record.write_text("{}")
    notes = profile / "config/notes.txt"
    notes.write_text("protected")
    assert clean_user_data(True, False, lambda _: True)
    assert not record.exists() and notes.exists()


def test_custom_data_root_must_not_be_a_toolchain(profile, monkeypatch):
    tool = prepare_toolchain(profile / "workspaces" / ("sha256-v1-" + "a" * 64))
    nested = tool / "cache/nested"
    (nested / "config").mkdir(parents=True)
    history = nested / "config/history.json"
    history.write_text('{"schema_version":2,"workspaces":[]}')
    monkeypatch.setenv("AISC_DATA_ROOT", str(nested))
    with pytest.raises(ValueError):
        clean_user_data(True, False, lambda _: True)
    assert history.exists()


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows MessageBox")
def test_windows_entry_closing_native_confirmation_cancels_cleanup(profile, monkeypatch):
    import ctypes
    from aisc.cli.main import main

    def dismiss(owner, message, title, flags):
        assert str(profile) in message and flags & 0x100  # MB_DEFBUTTON2
        return 0

    monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", dismiss)
    with pytest.raises(SystemExit) as result:
        main(["maintenance", "uninstall-data", "--personal"])
    assert result.value.code == 2
    assert (profile / "config/history.json").exists()
