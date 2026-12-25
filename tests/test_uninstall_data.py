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
@pytest.mark.parametrize("selected", [False, True])
def test_independent_docker_cleanup(profile, data, tools, selected):
    docker = Docker()
    (profile / "state").mkdir()
    external = profile.parent / "project.txt"
    external.write_text("external")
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

    assert clean_user_data(data, tools, approve, docker=docker if selected else None, notify=pytest.fail)
    assert (CID in docker.containers) == (not selected)
    assert (IID in docker.images) == (not selected)
    assert external.read_text() == "external"
    assert session.exists() == (not data)
    assert (profile / "config/history.json").exists() == (not data)
    assert toolchain.exists() == (not tools)
    assert project.read_text() == cli.read_text() == "keep"
    if data or tools:
        assert str(profile) in seen[0] and "不可恢复" in seen[0]
    elif not selected:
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

CID = "a" * 64
IID = "sha256:" + "b" * 64


class Docker:
    """In-memory Docker CLI boundary. No host commands or real engine."""
    def __init__(self):
        from aisc.domain.docker_ownership import image_labels, runtime_labels
        self.containers = {CID: {
            "Id": CID, "Name": "/aisc-wb-example", "Image": IID,
            "State": {"Running": True},
            "Config": {"Labels": runtime_labels(
                "b55691d4-03e1-420d-ab90-d2be669633bb", "workbench", "f" * 64)},
            "Mounts": [{"Destination": "/root/app", "Source": "/projects/demo"}],
        }}
        self.images = {IID: {"Id": IID, "RepoTags": ["super-claude:latest"],
                             "Config": {"Labels": image_labels("0.4.0")}}}
        self.events = []
        self.fail = ""

    def run_captured(self, argv, timeout):
        from types import SimpleNamespace
        assert argv[0] == "--host=npipe:////./pipe/docker_engine"
        argv = argv[1:]
        op = argv[0]
        if op == self.fail:
            return SimpleNamespace(exit_code=1, stdout="", stderr="sensitive diagnostic")
        if op in ("ps", "images"):
            out = "\n".join(self.containers if op == "ps" else self.images)
        elif op in ("container", "image") and argv[1] == "inspect":
            record = (self.containers if op == "container" else self.images)[argv[2]]
            out = json.dumps([record])
        elif op == "stop":
            self.events.append("stop")
            self.containers[argv[-1]]["State"]["Running"] = False
            out = argv[-1]
        elif op == "rm" and len(argv) == 2:
            assert not self.containers[argv[-1]]["State"]["Running"]
            del self.containers[argv[-1]]
            out = argv[-1]
        elif op == "rmi" and "-f" not in argv:
            del self.images[argv[-1]]
            out = argv[-1]
        else:
            pytest.fail(f"unexpected Docker operation {argv}")
        return SimpleNamespace(exit_code=0, stdout=out, stderr="")


def test_docker_cancel_before_removing_anything(profile):
    docker = Docker()

    def confirm(message):
        docker.events.append(message)
        return "不可恢复" in message

    assert not clean_user_data(True, False, confirm, docker=docker, notify=pytest.fail)
    assert len(docker.events) == 2
    assert "/projects/demo" in docker.events[1] and "停止" in docker.events[1]
    assert docker.containers[CID]["State"]["Running"] and IID in docker.images
    assert (profile / "config/history.json").exists()


@pytest.mark.parametrize("case", ["shared", "alias", "unlabelled", "partial", "offline", "stop", "rm", "rmi"])
def test_docker_residuals_are_identifiable_without_raw_diagnostics(profile, case):
    docker = Docker()
    other = "c" * 64
    if case == "shared":
        docker.containers[other] = {
            "Id": other, "Image": IID, "Name": "/foreign", "Config": {"Labels": {}},
            "State": {"Running": False},
        }
    elif case == "alias":
        docker.images[IID]["RepoTags"].append("other:latest")
    elif case == "unlabelled":
        docker.containers[CID]["Config"]["Labels"] = {}
        docker.images[IID]["Config"]["Labels"] = {}
    elif case == "partial":
        docker.containers[CID]["Config"]["Labels"] = {"io.aisc.managed": "true"}
    else:
        docker.fail = "ps" if case == "offline" else case
    messages = []
    assert clean_user_data(False, False, lambda _: True, docker=docker, notify=messages.append)
    assert IID in docker.images
    assert (CID in docker.containers) == (case not in ("rmi", "shared", "alias"))
    if case == "shared":
        assert other in docker.containers
    if case in ("unlabelled", "partial", "stop"):
        assert docker.containers[CID]["State"]["Running"]
    notice = "\n".join(messages)
    assert "sensitive diagnostic" not in notice
    assert "Docker Desktop" in notice and "docker --host=npipe:////./pipe/docker_engine ps" in notice
    if case != "offline":
        assert IID[7:19] in notice
        if CID in docker.containers:
            assert "aisc-wb-example" in notice


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows MessageBox")
@pytest.mark.parametrize("running", [True, False])
def test_windows_docker_only_entry_demands_explicit_approval(profile, monkeypatch, running):
    import ctypes
    from aisc.cli.main import main

    docker = Docker()
    docker.containers[CID]["State"]["Running"] = running
    monkeypatch.setattr("aisc.adapters.docker_.RealDockerExecutor", lambda: docker)
    prompts = []

    def dismiss(owner, message, title, flags):
        assert flags & 0x100
        prompts.append(message)
        return 0

    monkeypatch.setattr(ctypes.windll.user32, "MessageBoxW", dismiss)
    with pytest.raises(SystemExit) as result:
        main(["maintenance", "uninstall-data", "--docker"])
    assert result.value.code == 2 and prompts
    assert CID in docker.containers and IID in docker.images


def test_docker_rechecks_running_and_shared_state_after_confirmation(profile):
    docker = Docker()
    docker.containers[CID]["State"]["Running"] = False
    messages = []

    def approve(_):
        docker.containers[CID]["State"]["Running"] = True
        return True

    assert clean_user_data(False, False, approve, docker=docker, notify=messages.append)
    assert docker.containers[CID]["State"]["Running"]
    assert IID in docker.images and "Changed" in messages[0]


def test_docker_derivative_may_inherit_aisc_labels(profile):
    docker = Docker()
    docker.images[IID]["RepoTags"] = ["third-party:latest"]
    messages = []
    assert clean_user_data(False, False, lambda _: True, docker=docker, notify=messages.append)
    assert CID not in docker.containers
    assert IID in docker.images and "third-party:latest" in messages[0]


@pytest.mark.parametrize("marker", [".git", ".aisc", "aisc.exe"])
@pytest.mark.parametrize("during_confirmation", [False, True])
def test_unregistered_project_in_toolchain_is_protected(profile, marker, during_confirmation):
    tool = prepare_toolchain(profile / "workspaces" / ("sha256-v1-" + "a" * 64))
    project = tool / "packages/project"
    project.mkdir(parents=True)
    source = project / "main.py"
    source.write_text("keep")
    if not during_confirmation:
        (project / marker).touch()

    def approve(message):
        assert during_confirmation
        (project / marker).touch()
        return True

    with pytest.raises(ValueError):
        clean_user_data(True, True, approve)
    assert source.read_text() == "keep"
    assert (profile / "config/history.json").exists()


def test_personal_cleanup_only_removes_owned_backups_and_spools(profile):
    uid = "b55691d4-03e1-420d-ab90-d2be669633bb"
    (profile / "sessions").mkdir()
    owned = [profile / f"config/history-{label}-{uid}.json" for label in ("v1", "original")]
    owned.append(profile / f"sessions/{uid}.spool")
    unknown = [profile / "config/history-v1-old.json", profile / "sessions/notes.spool",
               profile / f"sessions/{uid}.spool.old", profile / f"config/history-v2-{uid}.json"]
    for path in owned + unknown:
        path.write_text("private")
    messages = []
    assert not clean_user_data(True, False, lambda _: False, notify=messages.append)
    assert all(path.exists() for path in owned) and not messages
    assert clean_user_data(True, False, lambda _: True, notify=messages.append)
    assert not any(path.exists() for path in owned)
    assert all(path.read_text() == "private" for path in unknown)
    assert all(str(path) in "\n".join(messages) for path in unknown)
    assert "private" not in "\n".join(messages)


def test_default_root_with_only_generic_directories_is_not_cleaned(profile, monkeypatch):
    root = profile.parent / "LOCALAPPDATA/AISC/data"
    monkeypatch.setenv("AISC_DATA_ROOT", str(root))
    project = root / "cache/main.py"
    project.parent.mkdir(parents=True)
    project.write_text("keep")
    with pytest.raises(ValueError):
        clean_user_data(True, False, lambda _: True)
    assert project.read_text() == "keep"
