"""Interactive NSIS cleanup. Never remove the data root or a workspace wholesale."""
import json
import os
from pathlib import Path
import re
import stat

from aisc.application.data_root import DataRootResolver
from aisc.domain.data_root import SHARED_SUBDIRS, WORKSPACE_SUBDIRS
from aisc.domain.models import CliError
from aisc.domain.toolchain import ENVIRONMENT_MARKER, ENVIRONMENT_MARKER_SCHEMA


_APP_FILES = ("settings.json", "history.json", "onboarding.json", "artifacts.json",
              "settings-store.json", "network-subscription.json", "extension-modules.json")
_UUID4 = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
_GENERATED = {
    "config": re.compile(rf"history-(?:v1|original)-{_UUID4}\.json"),
    "sessions": re.compile(rf"{_UUID4}\.spool", re.IGNORECASE | re.ASCII),
}
_WS_FILES = ("config.json", "containers.json", "state.env", "runtime-lease.json")


def _check_path(path):
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("untrusted path")
    for item in (*reversed(path.parents), path):
        try:
            info = item.lstat()
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("link or reparse point")


def _inventory(path, *, owned_tool_root=False):
    _check_path(path)
    if path.name.lower() in {".git", ".hg", ".svn", ".aisc", "aisc.exe"} or (
            path.name.lower() == "toolchain" and not owned_tool_root):
        raise ValueError("nested protected item")
    if path.is_dir():
        for child in sorted(path.iterdir()):
            yield from _inventory(child)
    elif not path.is_file():
        raise ValueError("unexpected file type")
    yield path


def _validate_root(root, data):
    _check_path(root)
    for key in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "SystemRoot", "ProgramFiles"):
        if os.getenv(key) and Path(os.environ[key]).resolve().is_relative_to(root.resolve()):
            raise ValueError("protected location")
    if root.parent == root or any(part.lower() == "toolchain" for part in root.parts):
        raise ValueError("unsafe root")
    if any((root / name).exists() for name in (".git", ".aisc", "config/.git", "config/.aisc")):
        raise ValueError("unsafe root")
    history = root / "config/history.json"
    _check_path(history)
    if history.exists():
        records = json.loads(history.read_bytes())
        if not isinstance(records, dict) or records.get("schema_version") not in (1, 2) or not isinstance(
                records.get("workspaces"), list):
            raise ValueError("unknown history")
        for entry in records["workspaces"]:
            if not isinstance(entry, dict) or not entry.get("path"):
                raise ValueError("unknown workspace")
            workspace = Path(entry["path"])
            if workspace.is_absolute() and (workspace.resolve().is_relative_to(root.resolve())
                                            or root.resolve().is_relative_to(workspace.resolve())):
                raise ValueError("project overlaps data root")
    elif data and root.exists() and any(root.iterdir()):
        raise ValueError("unverified data root")


def _legacy_files(root):
    for key in ("APPDATA", "LOCALAPPDATA"):
        if not os.getenv(key):
            continue
        legacy = Path(os.environ[key]) / "cn.aisc.workbench"
        _check_path(legacy)
        if not legacy.exists():
            continue
        if root.is_relative_to(legacy) or legacy.is_relative_to(root) or (legacy / ".git").exists():
            raise ValueError("ambiguous legacy location")
        for name in _APP_FILES:
            path = legacy / name
            if path.is_file():
                yield path


def _generated_files(root, leftovers):
    for name, pattern in _GENERATED.items():
        directory = root / name
        _check_path(directory)
        if not directory.is_dir():
            continue
        if (directory / ".git").exists() or (directory / ".aisc").exists():
            raise ValueError("project in personal data")
        for path in sorted(directory.iterdir()):
            if name == "config" and path.name in (*_APP_FILES, "mihomo"):
                continue
            if pattern.fullmatch(path.name) and path.is_file():
                yield path
            else:
                leftovers.append(path)


def _targets(root, data, tools):
    if data:
        for name in _APP_FILES:
            path = root / "config" / name
            if path.is_file():
                yield path
        if (root / "config/mihomo").is_dir():
            yield root / "config/mihomo"
        for name in SHARED_SUBDIRS:
            if name not in ("workspaces", "config") and (root / name).is_dir():
                yield root / name
    workspaces = root / "workspaces"
    _check_path(workspaces)
    if not workspaces.is_dir():
        return
    for ws in workspaces.iterdir():
        if not re.fullmatch(r"sha256-v1-[0-9a-f]{64}", ws.name) or not ws.is_dir():
            continue
        _check_path(ws)
        if data:
            for name in _WS_FILES:
                if (ws / name).is_file():
                    yield ws / name
            for name in WORKSPACE_SUBDIRS:
                if (ws / name).is_dir():
                    yield ws / name
        if tools:
            toolchain = ws / "toolchain"
            marker = toolchain / ENVIRONMENT_MARKER
            _check_path(marker)
            if marker.is_file():
                metadata = json.loads(marker.read_bytes())
                if isinstance(metadata, dict) and metadata.get("schema") == ENVIRONMENT_MARKER_SCHEMA:
                    yield toolchain


def clean_user_data(data, tools, confirm, *, docker=None, notify=None):
    from aisc.application.uninstall_docker import clean_docker
    if not (data or tools):
        return docker is None or clean_docker(docker, confirm, notify)
    try:
        root = DataRootResolver().resolve_shared_root()
    except CliError as exc:
        # Resolution can reject an incompatible history before _validate_root.
        # Keep the cleanup API's existing unsafe-directory error boundary.
        raise ValueError("unverified data root") from exc
    _validate_root(root, data)
    legacy = list(dict.fromkeys(_legacy_files(root))) if data else []
    targets = list(_targets(root, data, False)) + legacy
    leftovers = []
    if data:
        targets.extend(_generated_files(root, leftovers))
    inventory = [item for target in targets for item in _inventory(target)]

    def tool_inventory():
        return [item for target in _targets(root, False, True)
                for item in _inventory(target, owned_tool_root=True)]

    tool_items = tool_inventory() if tools else []
    message = "删除所选内容？此操作不可恢复。\nPermanently delete the selected items? This cannot be undone.\n"
    if data:
        message += f"个人数据 / Personal data: {root}\n"
        for directory in dict.fromkeys(path.parent for path in legacy):
            message += f"旧版配置 / Legacy settings: {directory}\n"
    if tools:
        message += f"工具链 / Toolchains: {root / 'workspaces' / 'sha256-v1-*' / 'toolchain'}\n"
    if not confirm(message):
        return False
    if docker is not None and not clean_docker(docker, confirm, notify):
        return False
    if data and docker is not None:
        # Only add the maintenance lock created by this operation, never
        # sweep unrelated files that appeared during confirmation.
        from aisc.adapters.maintenance_lock import MAINTENANCE_LOCK_NAME
        from aisc.domain.data_root import LOCKS_SUBDIR
        lock = root / LOCKS_SUBDIR / (MAINTENANCE_LOCK_NAME + ".lock")
        for item in (lock.parent.parent, lock.parent, lock):
            if item.exists() and item not in inventory:
                inventory.insert(0, item)
    # Recheck after the user may have spent time reading the prompt.
    _validate_root(root, data)
    if tools and tool_inventory() != tool_items:
        raise ValueError("toolchain changed during confirmation")
    inventory.extend(tool_items)
    for path in inventory:
        _check_path(path)
        if path.is_dir():
            path.rmdir()
        else:
            path.unlink()
    if leftovers and notify:
        notify("保留未识别项目，请手动核对 / Unrecognized items kept for review\n"
               + "\n".join(map(str, leftovers)))
    return True
