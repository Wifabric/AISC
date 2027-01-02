"""Interactive Workbench uninstall. Legacy names are hints only."""
import json
import re

from aisc.adapters.maintenance_lock import docker_maintenance_lock_at_root
from aisc.application.data_root import shared_root
from aisc.application.docker_lifecycle import DEFAULT_IMAGE_TAG
from aisc.domain.models import CliError
from aisc.domain import docker_ownership as ownership
from aisc.application.runtime import validate_uuid_v4


def _run(executor, argv):
    # The selected context or DOCKER_HOST may point to a remote engine.
    result = executor.run_captured(["--host=npipe:////./pipe/docker_engine", *argv], timeout=30.0)
    if result.exit_code:
        raise OSError(argv[0])
    return result.stdout


def _records(executor, kind):
    command = ["ps", "-a"] if kind == "container" else ["images"]
    pattern = r"[a-f0-9]{64}" if kind == "container" else r"sha256:[a-f0-9]{64}"
    for identifier in dict.fromkeys(_run(executor, [*command, "-q", "--no-trunc"]).splitlines()):
        if not re.fullmatch(pattern, identifier):
            raise ValueError("Invalid Docker ID")
        record, = json.loads(_run(executor, [kind, "inspect", identifier]))
        if record["Id"] != identifier:
            raise ValueError("Unexpected Docker identity")
        yield record


def _owned(container):
    labels = container["Config"].get("Labels") or {}
    if ownership.one_shot_labels().items() <= labels.items():
        return True
    runtime = labels.get(ownership.LABEL_RUNTIME_ID, "")
    key = labels.get(ownership.LABEL_WORKSPACE_KEY, "")
    return (validate_uuid_v4(runtime) and re.fullmatch("[0-9a-f]{64}", key)
            and ownership.runtime_labels(runtime, ownership.OWNER_WORKBENCH, key).items() <= labels.items())


def _description(container):
    workspace = next((m["Source"] for m in container["Mounts"] if m["Destination"] == "/root/app"), "")
    return f'{container["Name"]} ({container["Id"][:12]}) {workspace}'


_GUIDANCE = (
    "Docker 清理未完成，卸载可继续。启动 Docker Desktop 后核对归属和引用。"
    "仅在确认独占后，通过 Docker Desktop 先停止并删除容器，再删除未使用的镜像。\n"
    "Docker cleanup incomplete. Uninstall can continue. Start Docker Desktop and verify "
    "ownership and references before stopping and deleting containers, then unused images.\n"
    "docker --host=npipe:////./pipe/docker_engine ps -a --no-trunc\n"
    "docker --host=npipe:////./pipe/docker_engine images --no-trunc\n"
)
_ERRORS = (CliError, OSError, ValueError, KeyError, TypeError, AttributeError)


def _cleanup(executor, confirm, kept):
    planned = {}
    running = []
    for c in _records(executor, "container"):
        if _owned(c):
            planned[c["Id"]] = c["State"]["Running"]
            if planned[c["Id"]]:
                running.append(_description(c))
        elif ("aisc" in c["Name"].lower() or "super-claude" in c["Name"]
              or "super-claude" in c["Config"].get("Image", "")
              or any(k.startswith("io.aisc.") for k in c["Config"].get("Labels") or {})):
            kept.append(f'归属不明 / Unverified: {c["Name"]} ({c["Id"][:12]})')

    if not running and not confirm("清理 AISC 容器与未共享的镜像？取消将中止卸载。\n"
                                   "Remove AISC containers and unshared images? No cancels uninstall."):
        return False
    for start in range(0, len(running), 8):
        if not confirm("停止以下运行中的工作区并清理 Docker？取消将中止卸载。\n"
                       "Stop these workspaces and clean up Docker? No cancels uninstall.\n"
                       + "\n".join(running[start:start + 8])):
            return False

    with docker_maintenance_lock_at_root(shared_root(), timeout=5):
        # Never switch to a replacement by name, or stop a newly started workspace.
        for c in _records(executor, "container"):
            identifier = c["Id"]
            if not _owned(c):
                continue
            if identifier not in planned or (c["State"]["Running"] and not planned[identifier]):
                kept.append("状态改变 / Changed: " + _description(c))
                continue
            try:
                if c["State"]["Running"]:
                    _run(executor, ["stop", "-t", "10", identifier])
                _run(executor, ["rm", identifier])
            except _ERRORS:
                kept.append("容器未清理 / Container kept: " + _description(c))

        # Include stopped containers and references through aliases or raw IDs.
        referenced = {c["Image"] for c in _records(executor, "container")}
        for image in _records(executor, "image"):
            labels = image["Config"].get("Labels") or {}
            version = labels.get(ownership.IMAGE_LABEL_SOURCE_VERSION)
            tags = image["RepoTags"] or []
            identifier = image["Id"]
            description = f'{identifier[7:19]} {", ".join(tags)}'
            if not version or not ownership.image_labels(version).items() <= labels.items():
                if any(k.startswith("org.aisc.") for k in labels) or any(
                        "super-claude" in tag or "aisc" in tag for tag in tags):
                    kept.append("归属不明 / Unverified: " + description)
            elif identifier in referenced or len(tags) > 1:
                kept.append("共享或使用中 / Shared or in use: " + description)
            elif tags != [DEFAULT_IMAGE_TAG]:
                # Derivatives can inherit every workstation label.
                kept.append("归属不明 / Unverified: " + description)
            else:
                try:
                    _run(executor, ["rmi", "--no-prune", identifier])
                except _ERRORS:
                    kept.append("镜像未清理 / Image kept: " + description)
    return True


def clean_docker(executor, confirm, notify):
    kept = []
    try:
        if not _cleanup(executor, confirm, kept):
            return False
    except _ERRORS:
        kept.append("无法完整核对 AISC 容器和镜像 / AISC container and image inventory incomplete")
    for start in range(0, len(kept), 8):
        notify(_GUIDANCE + "\n".join(kept[start:start + 8]))
    return True
