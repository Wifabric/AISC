"""Runtime application logic for Workbench Phase 0."""

import hashlib
import json
import os
import re
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from aisc.domain.data_root import workspace_key_from_canonical
from aisc.domain.models import (
    CliError,
    ImageInspectResult,
    ImageInspectStatus,
    RuntimeErrorCode,
    RuntimeExitCode,
    RuntimeSnapshot,
)


# Docker --memory accepts digits with an optional single byte-suffix. Keep the
# data layer aligned with the Rust settings sanitizer (PERF P8 review fix).
_MEMORY_LIMIT_RE = re.compile(r'^[0-9]+(?:[bkmg])?$')


# ---------------------------------------------------------------------------
# UUID v4 validation
# ---------------------------------------------------------------------------

def validate_uuid_v4(runtime_id: str) -> bool:
    """Validate that runtime_id is a strict UUID v4.

    Returns True if valid, False otherwise.
    """
    uuid_v4_pattern = re.compile(
        r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
        re.IGNORECASE
    )
    return bool(uuid_v4_pattern.match(runtime_id))


# ---------------------------------------------------------------------------
# Config fingerprint
# ---------------------------------------------------------------------------

def compute_config_fingerprint(
    image: str,
    network: str,
    scope: str,
    workspace: str,
    proxy_config_sha256: Optional[str] = None,
    mount_docker_sock: bool = True,
) -> str:
    """Compute canonical config fingerprint for runtime identity.

    Returns sha256:<hex> format per docs/gui-planning/03-lifecycle-contract.md.

    IDEA-2 (D1): ``proxy_config_sha256`` participates only when
    ``network == "proxy"`` — direct-mode canonical JSON stays byte-identical
    to the pre-IDEA-2 shape so existing direct containers never conflict.
    A refreshed subscription changes the hash, so the next start sees a
    fingerprint mismatch and the existing recreate guidance takes over.

    D-22: ``mount_docker_sock`` always participates, so toggling the switch
    changes the fingerprint and the existing recreate guidance rebuilds the
    container with/without the host socket mount. It is always included
    (not conditionally) so containers created before this field existed are
    recreated once under the now-default-on behaviour.
    """
    canonical_workspace = str(Path(workspace).resolve())
    config = {
        "image": image,
        "network": network,
        "scope": scope,
        "workspace": canonical_workspace,
        "mount_docker_sock": bool(mount_docker_sock),
    }
    if network == "proxy":
        config["proxy_config_sha256"] = proxy_config_sha256 or ""
    config_str = json.dumps(config, sort_keys=True, separators=(',', ':'))
    digest = hashlib.sha256(config_str.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _proxy_config_sha256(network: str, proxy_config: Optional[str]) -> str:
    """Subscription content hash for proxy-mode fingerprints (IDEA-2 D1).

    Empty string in direct mode and for proxy runs without any config file
    (TUN without a config stays a valid mode). Read-only by design: legacy
    adoption never happens here so preflight stays side-effect free.
    """
    if network != "proxy":
        return ""
    path = proxy_config
    if not path:
        from aisc.application.network_subscription import (
            resolve_subscription_config_path,
        )

        path = resolve_subscription_config_path(adopt_legacy=False)
    if not path:
        return ""
    try:
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ""
    return f"sha256:{digest}"


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------

@dataclass
class PreflightCheck:
    """Single preflight check result."""
    id: str
    status: str  # pass, warn, fail
    error_code: Optional[str] = None
    detail: Optional[str] = None


@dataclass
class PreflightResult:
    """Preflight command result per docs/gui-planning/05-cli-gui-contract.md §5.1."""
    spec: Dict[str, Any]
    checks: List[PreflightCheck]
    can_start: bool
    recommended_action: str  # start, reuse, restart, resolve_conflict
    matching_runtime_id: Optional[str]
    conflicts: List[Dict[str, Any]]
    observed_at: str


_HOST_ENTRY = "/usr/local/bin/aisc-workspace-forward"


def _network_error(network: str, machine: Optional[str] = None, *, managed=False) -> Optional[str]:
    # D-213: no public CLI flag, owner label or generic network capability
    # can authorize a host channel. Only trusted Workbench composition may bind it.
    if network == "host_proxy":
        if machine:
            return "host_proxy requires a local workspace"
        return None if managed else "host_proxy requires active Workbench authorization"
    if network not in ("direct", "proxy"):
        return f"Invalid network mode: {network}"
    return None


def preflight_runtime(
    runtime_id: str,
    workspace: str,
    image: str,
    network: str,
    scope: str,
    owner: str,
    executor: Any,
    registry_root: Optional[Path] = None,
    mount_docker_sock: bool = True,
    *, _host_authority: Optional["HostRuntimeAuthority"] = None,
) -> PreflightResult:
    """Execute preflight checks for runtime start.

    Read-only, zero side effects per contract §5.1.

    Args:
        runtime_id: UUID v4 provided by Workbench
        workspace: Target workspace path
        image: Docker image name
        network: Network mode (direct|proxy|host_proxy)
        scope: Runtime scope (project|temporary)
        owner: Owner identifier (workbench)
        executor: Docker executor for checks
        registry_root: Registry directory (defaults to workspace/.aisc)

    Returns:
        PreflightResult with all checks and recommendation
    """
    import time
    from aisc.adapters.container_registry import list_containers

    # Build spec
    try:
        canonical_workspace = str(Path(workspace).resolve())
    except Exception:
        canonical_workspace = workspace

    spec = {
        "runtime_id": runtime_id,
        "workspace": canonical_workspace,
        "image": image,
        "network": network,
        "scope": scope,
    }

    checks: List[PreflightCheck] = []

    # Check 1: docker
    docker_available = _check_docker(executor)
    if not docker_available:
        checks.append(PreflightCheck(
            id="docker",
            status="fail",
            error_code=RuntimeErrorCode.DOCKER_UNAVAILABLE,
            detail="Docker daemon is not running or CLI is not available"
        ))
    else:
        checks.append(PreflightCheck(id="docker", status="pass"))

    # Check 2: workspace
    workspace_valid = _check_workspace(workspace)
    if not workspace_valid:
        checks.append(PreflightCheck(
            id="workspace",
            status="fail",
            error_code=RuntimeErrorCode.WORKSPACE_INVALID,
            detail=f"Workspace does not exist or is not accessible: {workspace}"
        ))
    else:
        checks.append(PreflightCheck(id="workspace", status="pass"))

    # Check 3: image
    image_error = None
    if docker_available:
        image_error = _check_image(image, executor)
    else:
        image_error = RuntimeErrorCode.DOCKER_UNAVAILABLE

    if image_error:
        checks.append(PreflightCheck(
            id="image",
            status="fail",
            error_code=image_error,
            detail=f"Image not found: {image}" if image_error == RuntimeErrorCode.IMAGE_NOT_FOUND
            else "Cannot check image availability (Docker unreachable)"
        ))
    else:
        checks.append(PreflightCheck(id="image", status="pass"))

    # Check 4: network
    managed = (network == "host_proxy" and owner == "workbench"
               and _has_host_authority(_host_authority) and _local_docker(executor))
    if network_error := _network_error(network, managed=managed):
        checks.append(PreflightCheck(
            id="network",
            status="fail",
            error_code=RuntimeErrorCode.NETWORK_INVALID,
            detail=network_error
        ))
    else:
        checks.append(PreflightCheck(id="network", status="pass"))

    # Check 5: runtime_conflict (Stage 7: data-root state dir, DATA-01)
    if registry_root is None and workspace_valid:
        from aisc.application.data_root import workspace_state_dir

        registry_root = workspace_state_dir(Path(canonical_workspace))

    conflict_check, matching_runtime_id, conflicts, matching_state = _check_runtime_conflict(
        runtime_id=runtime_id,
        workspace=canonical_workspace,
        image=image,
        network=network,
        scope=scope,
        registry_root=registry_root,
        docker_available=docker_available,
        executor=executor,
        mount_docker_sock=mount_docker_sock,
        allow_socket_restart=True,
        discover_host_project=managed and scope == "project",
    )

    # 容器随镜像同步更新 (KI-4): a conflict caused ONLY by a rebuilt
    # image (same config fingerprint, image ID changed) is not a blocker — the
    # stale runtime is removed and recreated at start. Surface it as a passing
    # check so the summary enables Start instead of parking on resolve_conflict.
    if conflicts and all(c.get("recreatable") for c in conflicts):
        conflict_check = PreflightCheck(
            id="runtime_conflict",
            status="pass",
            detail="Runtime image updated; stale runtime will be recreated on start",
        )
    checks.append(conflict_check)

    # Compute can_start and recommended_action. "resolve_conflict" is reserved
    # for actual runtime conflicts (runtime_conflict check failed). Other
    # failed gates (docker down, image missing, bad workspace) keep
    # action="start" - the UI's per-gate messages/buttons drive recovery, and
    # a fresh install with a missing image must not be mislabeled as a
    # runtime conflict (S4.1.b regression).
    all_pass = all(c.status == "pass" for c in checks)
    can_start = all_pass and matching_runtime_id is None

    if conflict_check.status == "fail":
        recommended_action = "resolve_conflict"
    elif matching_runtime_id:
        # Config fingerprint matches existing runtime
        # Recommend reuse if running, restart if stopped
        if matching_state == "running":
            recommended_action = "reuse"
        elif matching_state == "stopped":
            recommended_action = "restart"
        else:
            # Unknown state, default to reuse
            recommended_action = "reuse"
    else:
        recommended_action = "start"

    observed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    return PreflightResult(
        spec=spec,
        checks=checks,
        can_start=can_start,
        recommended_action=recommended_action,
        matching_runtime_id=matching_runtime_id,
        conflicts=conflicts,
        observed_at=observed_at,
    )


def _check_docker(executor: Any) -> bool:
    """Check if Docker is available."""
    try:
        result = executor.preflight()
        return result.available
    except Exception:
        return False


def _check_workspace(workspace: str) -> bool:
    """Check if workspace exists and is a directory."""
    try:
        p = Path(workspace)
        return p.exists() and p.is_dir()
    except Exception:
        return False


def _check_image(image: str, executor: Any) -> Optional[str]:
    """Check if Docker image exists locally.

    Returns None if image exists, error code string otherwise.
    Distinguishes "image not found" from "cannot observe".
    """
    try:
        result = executor.inspect_image(image)
        from aisc.domain.models import ImageInspectStatus
        if result.status == ImageInspectStatus.EXISTS:
            return None
        if result.status == ImageInspectStatus.MISSING:
            return RuntimeErrorCode.IMAGE_NOT_FOUND
        # DOCKER_UNAVAILABLE, PERMISSION_DENIED, TIMEOUT, ERROR
        return RuntimeErrorCode.DOCKER_UNAVAILABLE
    except Exception:
        return RuntimeErrorCode.DOCKER_UNAVAILABLE


def _runtime_image_info(image: str, executor: Any) -> ImageInspectResult:
    try:
        result = executor.inspect_image(image)
        if result.status == ImageInspectStatus.EXISTS:
            return result
    except Exception:
        pass  # Metadata is best-effort for old images and temporary Docker failures.
    return ImageInspectResult()


def _resolve_image_id(image: str, executor: Any) -> Optional[str]:
    """Content-addressed image ID (``docker image inspect .Id``) for the
    image-sync conflict check (容器随镜像同步更新, KI-4 挂账).

    Returns None whenever the ID cannot be observed — a transient probe
    failure must never block reuse (unknown ≠ changed). Legacy registry
    records without an ``image_id`` are likewise treated as unknown.
    """
    return (_runtime_image_info(image, executor).image_id or "").strip() or None


def _query_docker_labels(
    runtime_id: str,
    executor: Any,
) -> List[Dict[str, str]]:
    """Query Docker for containers with matching io.aisc.runtime-id label.

    Returns list of {container_name, container_id, state, labels...} dicts.
    Empty list if Docker unavailable or no matches.
    """
    try:
        filter_label = f"label=io.aisc.runtime-id={runtime_id}"
        result = executor.run_captured(
            ["ps", "-a", "--filter", filter_label, "--format", "{{.ID}}\t{{.Names}}\t{{.Status}}"],
            timeout=10.0,
        )
    except AttributeError:
        # If executor doesn't have run_captured (e.g., protocol mock), skip
        return []
    except Exception:
        return []

    if result.exit_code != 0:
        return []

    containers = []
    for line in result.stdout.strip().split("\n"):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            containers.append({
                "container_id": parts[0].strip(),
                "container_name": parts[1].strip(),
                "status": parts[2].strip(),
            })

    return containers


def _check_runtime_conflict(
    runtime_id: str,
    workspace: str,
    image: str,
    network: str,
    scope: str,
    registry_root: Optional[Path],
    docker_available: bool,
    executor: Any,
    proxy_config: Optional[str] = None,
    mount_docker_sock: bool = True,
    allow_socket_restart: bool = False,
    discover_host_project: bool = False,
) -> tuple[PreflightCheck, Optional[str], List[Dict[str, Any]], Optional[str]]:
    """Check for runtime conflicts.

    Returns (check, matching_runtime_id, conflicts, matching_state).
    matching_state is "running", "stopped", or None.
    Fail-closed: if registry cannot be read, returns conflict fail.
    Also checks Docker labels to reconcile registry with actual container state.

    ``proxy_config`` (IDEA-2 D1) feeds the fingerprint's subscription hash;
    ``None`` auto-resolves read-only so preflight and start agree on the
    file the start would mount.
    """
    from aisc.adapters.container_registry import list_containers_readonly

    if not docker_available or registry_root is None:
        # Cannot verify conflicts without Docker or registry
        return (
            PreflightCheck(id="runtime_conflict", status="pass"),
            None,
            [],
            None
        )

    # Read registry without lock (read-only snapshot)
    # Returns empty dict if registry doesn't exist (fresh workspace)
    # Raises exception if registry exists but is corrupted
    try:
        registry_containers = list_containers_readonly(registry_root)
    except Exception as e:
        # Fail-closed: registry exists but cannot be read
        return (
            PreflightCheck(
                id="runtime_conflict",
                status="fail",
                error_code=RuntimeErrorCode.RUNTIME_CONFLICT,
                detail=f"Cannot read registry: {e}"
            ),
            None,
            [],
            None
        )

    # The launcher proposes a fresh ID on every visit. History is not proof
    # of ownership. Only an unambiguous, local, verified project can supply
    # the matching ID, and only for an owner's read-only host preflight.
    if discover_host_project:
        projects = [(name, meta) for name, meta in registry_containers.items()
                    if meta.get("scope") == "project" and meta.get("workspace") == workspace]
        if len(projects) == 1:
            name, meta = projects[0]
            candidate = meta.get("runtime_id", "")
            key = workspace_key_for(workspace)
            if (meta.get("network") == "host_proxy" and meta.get("owner") == "workbench"
                    and not meta.get("machine") and meta.get("workspace_key") == key
                    and validate_uuid_v4(candidate) and name == container_name_for(candidate)
                    and _host_runtime_matches(executor, meta.get("container_id", ""), key,
                                              candidate, mount_docker_sock,
                                              include_stopped=True, name=name)):
                runtime_id = candidate

    proxy_hash = _proxy_config_sha256(network, proxy_config)
    fingerprint = compute_config_fingerprint(
        image, network, scope, workspace,
        proxy_config_sha256=proxy_hash,
        mount_docker_sock=mount_docker_sock,
    )

    # 容器随镜像同步更新 (KI-4 挂账): the current image's content-addressed
    # ID, compared against the one recorded at create time inside the reuse
    # branch below. None (probe failure) disables the comparison — reuse is
    # never blocked on a transient Docker hiccup.
    current_image_id = _resolve_image_id(image, executor)

    # Query Docker for containers with matching runtime-id label
    docker_containers = _query_docker_labels(runtime_id, executor)
    registry_names = set(registry_containers.keys())

    # Track which Docker container names are NOT in registry
    docker_only_names = set()
    for dc in docker_containers:
        if dc["container_name"] not in registry_names:
            docker_only_names.add(dc["container_name"])

    matching_runtime_id = None
    matching_state = None  # "running" or "stopped"
    conflicts: List[Dict[str, Any]] = []

    # Process registry entries
    for container_name, meta in registry_containers.items():
        meta_runtime_id = meta.get("runtime_id", "")
        meta_workspace = meta.get("workspace", "")
        meta_scope = meta.get("scope", "")
        meta_fingerprint = meta.get("config_fingerprint", "")
        meta_owner = meta.get("owner", "")

        # Check actual Docker container state
        docker_state = _get_container_state(container_name, executor)

        # Legacy record detection: if scope or owner cannot be confirmed,
        # report as conflict per contract §5.1 line 140
        if not meta_scope or not meta_owner or not meta_runtime_id:
            conflicts.append({
                "runtime_id": meta_runtime_id or "(missing)",
                "container_name": container_name,
                "reason": (
                    "Legacy container record: missing "
                    + ", ".join(
                        [f for f, v in [
                            ("runtime_id", meta_runtime_id),
                            ("scope", meta_scope),
                            ("owner", meta_owner),
                        ] if not v]
                    )
                )
            })
            continue

        # Only preflight can recommend a restart on a socket-only mismatch.
        # Plain start cannot reuse a container with a different bind.
        socket_only = (
            allow_socket_restart and meta_runtime_id == runtime_id
            and docker_state == "stopped"
            and meta_fingerprint == compute_config_fingerprint(
                image, network, scope, workspace, proxy_config_sha256=proxy_hash,
                mount_docker_sock=not mount_docker_sock,
            )
        )
        if meta_runtime_id == runtime_id and (meta_fingerprint == fingerprint or socket_only):
            if docker_state == "not_found":
                # Stale registry record: the container was deleted (manually or
                # otherwise) while the registry entry survived. Reusing it would
                # dead-end on a missing container (observed 2026-08-10: preflight
                # reported reuse, the app opened the session, docker exec failed
                # with RUNTIME_NOT_FOUND, and re-preflight looped). Surface it as
                # a conflict so the UI lists the stale record and the user can
                # remove it, then start fresh - never as a reusable runtime.
                conflicts.append({
                    "runtime_id": meta_runtime_id,
                    "container_name": container_name,
                    "reason": "Registered runtime container no longer exists (stale record)"
                })
                continue
            # 容器随镜像同步更新: the fingerprint matches, but a rebuilt
            # image under the same tag would keep this container running
            # stale layers forever. A recorded image_id that differs from
            # the current one means the image changed — surface a conflict
            # so the existing recreate guidance takes over. Legacy records
            # without an image_id stay reusable (unknown ≠ changed) and are
            # healed by the next successful start.
            meta_image_id = str(meta.get("image_id") or "").strip()
            if meta_image_id and current_image_id and meta_image_id != current_image_id:
                conflicts.append({
                    "runtime_id": meta_runtime_id,
                    "container_name": container_name,
                    "reason": (
                        "Runtime image updated (image ID changed) — "
                        "remove and start again to recreate on the new image"
                    ),
                    "recreatable": not socket_only,
                })
                continue
            matching_runtime_id = meta_runtime_id
            matching_state = docker_state
            continue

        # Same runtime ID, different fingerprint -> conflict
        if meta_runtime_id == runtime_id and meta_fingerprint != fingerprint:
            conflicts.append({
                "runtime_id": meta_runtime_id,
                "container_name": container_name,
                "reason": "Runtime ID already in use with different config"
            })
            continue

        # Project scope: same workspace -> conflict
        if scope == "project" and meta_scope == "project":
            try:
                canonical_meta_workspace = str(Path(meta_workspace).resolve())
                canonical_request_workspace = str(Path(workspace).resolve())
                if canonical_meta_workspace == canonical_request_workspace:
                    conflicts.append({
                        "runtime_id": meta_runtime_id,
                        "container_name": container_name,
                        "reason": "Project runtime already exists for this workspace"
                    })
            except Exception:
                pass

    # Report Docker-only containers as conflicts (label reconciliation)
    for dc in docker_containers:
        name = dc["container_name"]
        if name in docker_only_names and name not in registry_names:
            conflicts.append({
                "runtime_id": runtime_id,
                "container_name": name,
                "reason": "Container exists in Docker but not in registry (labels only)"
            })

    if conflicts:
        return (
            PreflightCheck(
                id="runtime_conflict",
                status="fail",
                error_code=RuntimeErrorCode.RUNTIME_CONFLICT,
                detail=f"Found {len(conflicts)} conflicting runtime(s)"
            ),
            matching_runtime_id,
            conflicts,
            matching_state
        )

    return (
        PreflightCheck(id="runtime_conflict", status="pass"),
        matching_runtime_id,
        [],
        matching_state
    )


def _get_container_state(container_name: str, executor: Any) -> Optional[str]:
    """Get container state from Docker.

    Returns "running", "stopped", "not_found" when the container is absent, or
    None if the inspect failed for another (transient) reason.
    """
    try:
        result = executor.inspect_container(container_name)
        if result.exit_code != 0:
            # docker inspect exits 1 with "No such object/container" for a
            # missing container; any other nonzero exit is an inspect error.
            stderr = (result.stderr or "").lower()
            if "no such object" in stderr or "no such container" in stderr:
                return "not_found"
            return None

        # Parse JSON output to get State.Running
        import json
        data = json.loads(result.stdout)
        if isinstance(data, list) and len(data) > 0:
            state = data[0].get("State", {})
            running = state.get("Running", False)
            return "running" if running else "stopped"
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Runtime lifecycle: start / list / inspect / stop / restart / remove
# (docs/gui-planning/05-cli-gui-contract.md §5.2-5.5)
# ---------------------------------------------------------------------------

_RUNTIME_CONTEXT_PATH = "/run/aisc/runtime-context.json"
_RUNTIME_CONTEXT_SCHEMA = "aisc.runtime-context/v1"
_READY_POLL_INTERVAL = 0.5
_READY_DEFAULT_TIMEOUT = 60.0
# S8d (VM retest feedback #4): a workspace's FIRST start pages the image
# layers off disk and runs the entrypoint's first-time init — on weak
# (nested-virtualization) hardware that takes multiples of the steady-state
# budget, so "first use always times out at 60s". Cold starts get triple
# budget; warm starts keep the fast-fail.
_READY_COLD_TIMEOUT = 180.0


def container_name_for(runtime_id: str) -> str:
    """Deterministic container name: ``aisc-wb-<first 8 hex of runtime_id>``.

    Matches contract §5.2 example ``aisc-wb-0e7b7e3b``. Deterministic name
    enables idempotent retry and targeted ``docker rm``.

    Note: the 8-hex prefix carries 32 bits of entropy. Docker container names
    are global, and the conflict check is keyed on ``runtime_id`` (128 bits),
    not on the name. At ~65k runtimes per Docker daemon the birthday bound
    makes a name collision plausible; a colliding ``docker run --name`` then
    fails with RUNTIME_OPERATION_FAILED rather than a conflict. Acceptable for
    a single workstation; revisit if multi-tenant.
    """
    return f"aisc-wb-{runtime_id.split('-', 1)[0]}"


def workspace_key_for(workspace: str, machine: Optional[str] = None) -> str:
    """Return ``sha256`` hex of the canonical workspace path (machine-aware).

    Used as ``io.aisc.workspace-key`` label, registry/lease key and the
    workspace-lock filename. Never the raw host path.

    ``machine`` is the configured ``remoteMachines`` profile identity
    (``machine_name``/``machine_host``) the workspace is driven on. It is an
    ADDITIVE dimension: absent/empty or the reserved ``LOCAL_MACHINE``
    sentinel keeps the legacy path-only digest byte-identical, so a
    single-machine workspace never changes key. A remote machine token makes
    the same path on two machines two distinct workspaces.
    """
    canonical = str(Path(workspace).resolve())
    return workspace_key_from_canonical(canonical, machine)


def _docker_status_to_state(status: str) -> str:
    """Map a ``docker ps`` status string to a runtime state."""
    if not status:
        return "unknown"
    if status.startswith("Up"):
        return "running"
    return "stopped"


def _find_docker_container_by_runtime_id(
    runtime_id: str, executor: Any
) -> Optional[Dict[str, str]]:
    """Find a Docker container carrying ``io.aisc.runtime-id=<runtime_id>``.

    Returns ``{container_name, container_id, state}`` or ``None``. Uses the
    same label query as preflight reconciliation.
    """
    containers = _query_docker_labels(runtime_id, executor)
    if not containers:
        return None
    c = containers[0]
    return {
        "container_name": c.get("container_name", ""),
        "container_id": c.get("container_id", ""),
        "state": _docker_status_to_state(c.get("status", "")),
    }


def resolve_running_container(
    runtime_id: str,
    executor: Any,
    registry_root: Any,
    *,
    proxy_workspace: Optional[Path] = None,
) -> str:
    """Resolve to a running container name, or its verified ID for node control.

    Used by data-plane commands (session, provider) that need to ``docker exec``
    into the runtime. Raises ``CliError`` with a stable code if Docker is
    unavailable, the runtime is not found, or it is not running.
    """
    from aisc.adapters.container_registry import find_by_runtime_id

    if not _check_docker(executor):
        raise CliError(
            message="Docker daemon is not running or CLI is not available",
            exit_code=RuntimeExitCode.DOCKER_UNAVAILABLE,
            error_code=RuntimeErrorCode.DOCKER_UNAVAILABLE,
        )

    container_name = ""
    found = find_by_runtime_id(registry_root, runtime_id)
    if proxy_workspace is not None:
        # Never probe a proxy based on Docker label discovery alone. Use the
        # verified ID for exec so a replacement cannot inherit a late action.
        if (not found or found[1].get("network") != "proxy"
                or not found[1].get("workspace")
                or Path(found[1]["workspace"]) != proxy_workspace):
            raise CliError(message="Container proxy unavailable for this workspace",
                           exit_code=1, error_code=RuntimeErrorCode.NETWORK_INVALID)
        name, meta = found
        info, _ = inspect_socket_mount(executor, name, runtime_id, meta.get("container_id", ""))
        from aisc.domain.docker_ownership import LABEL_OWNER, LABEL_WORKSPACE_KEY

        labels = info["Config"]["Labels"]
        if (info["Id"] != meta["container_id"] or not info.get("State", {}).get("Running")
                or (meta.get("workspace_key") and labels.get(LABEL_WORKSPACE_KEY) != meta["workspace_key"])
                or (meta.get("owner") and labels.get(LABEL_OWNER) != meta["owner"])):
            raise CliError(message="Container proxy runtime changed or stopped",
                           exit_code=1, error_code=RuntimeErrorCode.RUNTIME_NOT_RUNNING)
        return info["Id"]
    if found is not None:
        container_name = found[0]
    else:
        dc = _find_docker_container_by_runtime_id(runtime_id, executor)
        if dc is not None:
            container_name = dc["container_name"]

    if not container_name:
        raise CliError(
            message=f"Runtime not found: {runtime_id}",
            exit_code=RuntimeExitCode.GENERAL_ERROR,
            error_code=RuntimeErrorCode.RUNTIME_NOT_FOUND,
        )

    state = _get_container_state(container_name, executor)
    if state != "running":
        raise CliError(
            message=f"Runtime is not running (state: {state or 'not_found'}). "
                    f"Start it first: aisc runtime start --runtime-id {runtime_id}",
            exit_code=RuntimeExitCode.RUNTIME_NOT_RUNNING,
            error_code=RuntimeErrorCode.RUNTIME_NOT_RUNNING,
        )

    return container_name


def _list_docker_runtime_containers(
    executor: Any, workspace_key: Optional[str] = None
) -> List[Dict[str, str]]:
    """List Docker containers labeled ``io.aisc.managed=true kind=runtime``.

    Optionally filtered by ``io.aisc.workspace-key``. Returns dicts with
    ``container_name``, ``container_id``, ``state``, ``runtime_id``,
    ``workspace_key``, ``owner``, ``image``.
    """
    fmt = (
        "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.Status}}\t"
        "{{.Label \"io.aisc.runtime-id\"}}\t"
        "{{.Label \"io.aisc.workspace-key\"}}\t"
        "{{.Label \"io.aisc.owner\"}}"
    )
    argv = [
        "ps", "-a",
        "--filter", "label=io.aisc.managed=true",
        "--filter", "label=io.aisc.kind=runtime",
        "--format", fmt,
    ]
    try:
        result = executor.run_captured(argv, timeout=10.0)
    except AttributeError:
        return []
    except Exception:
        # Transient docker ps failure (e.g. a momentary timeout): Docker-only
        # containers become invisible this round and any registry entry for
        # them is reported as state="not_found". A false negative, not an
        # error - _require_docker already passed; the next refresh recovers.
        return []
    if result.exit_code != 0:
        return []

    out: List[Dict[str, str]] = []
    for line in result.stdout.strip().split("\n"):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        cid, name, image, status, rid, wskey, owner = parts[:7]
        if workspace_key is not None and wskey != workspace_key:
            continue
        out.append({
            "container_id": cid.strip(),
            "container_name": name.strip(),
            "image": image.strip(),
            "state": _docker_status_to_state(status.strip()),
            "runtime_id": rid.strip(),
            "workspace_key": wskey.strip(),
            "owner": owner.strip(),
        })
    return out


def _registry_has_history(reg_root: Path) -> bool:
    """S8d: True when this workspace's registry already records a runtime —
    the proxy for "this host started this workspace before" (warm caches).
    A missing/empty registry means a cold first start. An unreadable
    (corrupt) registry keeps the steady-state timeout: the default must
    never depend on a broken state file."""
    from aisc.adapters.container_registry import list_containers_readonly

    try:
        return bool(list_containers_readonly(reg_root))
    except Exception:
        return True


def _wait_ready(
    executor: Any,
    container_name: str,
    runtime_id: str,
    timeout: float = _READY_DEFAULT_TIMEOUT,
) -> Optional[Dict[str, Any]]:
    """Poll the container's runtime-context.json until ready or timeout.

    Returns the validated context dict, or ``None`` on timeout/validation
    failure. Ready means: file exists, parses, ``schema_version`` present and
    ``runtime_id`` matches. Transient ``docker exec`` errors (e.g. the
    container briefly in a "restarting" state) keep polling until the deadline
    rather than aborting cleanup of a healthy container.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = executor.run_captured(
                ["exec", container_name, "cat", _RUNTIME_CONTEXT_PATH],
                timeout=5.0,
            )
        except Exception:
            # Transient exec error; retry until deadline.
            time.sleep(_READY_POLL_INTERVAL)
            continue
        if result.exit_code == 0 and result.stdout.strip():
            try:
                ctx = json.loads(result.stdout)
            except (ValueError, TypeError):
                ctx = None
            if isinstance(ctx, dict) and ctx.get("runtime_id") == runtime_id \
                    and ctx.get("schema_version"):
                return ctx
        time.sleep(_READY_POLL_INTERVAL)
    return None


def _resolve_registry_root(
    workspace: str, registry_root: Optional[Path]
) -> Path:
    """Return the registry state dir for *workspace*.

    Stage 7: default is the data-root ``workspaces/<hash>/runtime`` dir
    (DATA-01) — never a path inside the workspace.
    """
    if registry_root is not None:
        return registry_root
    from aisc.application.data_root import workspace_state_dir

    return workspace_state_dir(Path(workspace).resolve())


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _require_docker(executor: Any) -> None:
    """Raise CliError(3) if Docker is unavailable."""
    if not _check_docker(executor):
        raise CliError(
            message="Docker daemon is not running or CLI is not available",
            exit_code=RuntimeExitCode.DOCKER_UNAVAILABLE,
            error_code=RuntimeErrorCode.DOCKER_UNAVAILABLE,
        )


def _require_image(image: str, executor: Any) -> None:
    """Raise CliError if *image* is not locally available."""
    err = _check_image(image, executor)
    if err is None:
        return
    if err == RuntimeErrorCode.IMAGE_NOT_FOUND:
        raise CliError(
            message=f"Image '{image}' not found. Build it first: aisc build --tag {image}",
            exit_code=RuntimeExitCode.IMAGE_NOT_FOUND,
            error_code=RuntimeErrorCode.IMAGE_NOT_FOUND,
        )
    # DOCKER_UNAVAILABLE / others
    raise CliError(
        message=f"Cannot verify image '{image}': Docker unreachable",
        exit_code=RuntimeExitCode.DOCKER_UNAVAILABLE,
        error_code=RuntimeErrorCode.DOCKER_UNAVAILABLE,
    )


@dataclass
class RuntimeStartResult:
    """Result of ``aisc runtime start`` per contract §5.2."""
    runtime_id: str
    container_name: str
    container_id: str
    state: str
    ready: bool
    reused: bool
    config: Dict[str, Any]
    config_fingerprint: str
    created_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "runtime_id": self.runtime_id,
            "container_name": self.container_name,
            "container_id": self.container_id,
            "state": self.state,
            "ready": self.ready,
            "reused": self.reused,
            "config": self.config,
            "config_fingerprint": self.config_fingerprint,
            "created_at": self.created_at,
        }


def _build_start_payload(
    runtime_id: str,
    workspace: str,
    image: str,
    network: str,
    scope: str,
    container_name: str,
    container_id: str,
    state: str,
    ready: bool,
    reused: bool,
    fingerprint: str,
) -> RuntimeStartResult:
    return RuntimeStartResult(
        runtime_id=runtime_id,
        container_name=container_name,
        container_id=container_id,
        state=state,
        ready=ready,
        reused=reused,
        config={
            "workspace": workspace,
            "image": image,
            "network": network,
            "scope": scope,
        },
        config_fingerprint=fingerprint,
        created_at=iso_now(),
    )


@dataclass(frozen=True, repr=False)
class HostRuntimeAuthority:
    """Private owner callbacks. Neither callbacks nor grants enter Serve or the registry."""

    authorize: Callable[[Dict[str, str]], bool]
    revoke: Callable[[Dict[str, str]], bool]
    before_commit: Optional[Callable[[], bool]] = None


def _has_host_authority(authority) -> bool:
    return (isinstance(authority, HostRuntimeAuthority)
            and callable(authority.authorize) and callable(authority.revoke))


def _revoke_host(meta, authority):
    cid = meta.get("container_id")
    key = meta.get("workspace_key")
    identity = dict(workspace_key=key, runtime_id=meta["runtime_id"], container_id=cid)
    if (isinstance(authority, HostRuntimeAuthority)
            and re.fullmatch(r"[0-9a-f]{64}", cid or "")
            and re.fullmatch(r"[0-9a-f]{64}", key or "")):
        try:
            if authority.revoke(identity) is True:
                return
        except Exception:
            pass
    raise _restart_error("Cannot confirm host_proxy authorization revocation")


def _host_runtime_matches(executor, cid: str, workspace_key: str, runtime_id: str,
                          mount_docker_sock: Optional[bool], *, include_stopped: bool = False,
                          name: Optional[str] = None) -> bool:
    from aisc.domain.docker_ownership import runtime_labels

    if not isinstance(cid, str) or not re.fullmatch(r"[0-9a-f]{64}", cid):
        return False
    result = executor.inspect_container(name or cid)
    if result.exit_code != 0:
        return False
    try:
        item, = json.loads(result.stdout)
        config = item["Config"]
        expected = runtime_labels(runtime_id, "workbench", workspace_key)
        return (
            item["Id"] == cid
            and (item["State"]["Running"] is True or (include_stopped and item["State"]["Running"] is False))
            and config["Entrypoint"] == [_HOST_ENTRY]
            and (mount_docker_sock is None or (include_stopped and item["State"]["Running"] is False) or any(
                m["Destination"] == "/var/run/docker.sock" for m in item["Mounts"]
            ) == mount_docker_sock)
            and all(config["Labels"].get(k) == v for k, v in expected.items())
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def _local_docker(executor) -> bool:
    # Require a Windows local named pipe. A machine-less workspace can
    # still point at a remote daemon through a Docker context or override.
    if os.environ.get("DOCKER_HOST"):
        return False
    result = executor.run_captured(
        ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], timeout=8.0
    )
    return result.exit_code == 0 and result.stdout.strip() in {
        "npipe:////./pipe/dockerDesktopLinuxEngine", "npipe:////./pipe/docker_engine",
    }


def discover_host_runtimes(executor: Any, *, mount_docker_sock: Optional[bool],
                           include_workspace: bool = False) -> List[Dict[str, str]]:
    """Collect current local candidates only. Each grant still requires reauthorization."""
    from aisc.adapters.container_registry import list_containers_readonly
    from aisc.application.data_root import local_runtime_registries
    from aisc.domain.data_root import workspace_dir_name, workspace_hash_v1

    candidates = []
    for root in local_runtime_registries():
        try:
            entries = list_containers_readonly(root)
        except (ValueError, OSError):
            continue
        for name, meta in entries.items():
            if (not isinstance(meta, dict) or meta.get("network") != "host_proxy"
                    or meta.get("owner") != "workbench" or meta.get("machine")):
                continue
            try:
                rid, key, cid = meta["runtime_id"], meta["workspace_key"], meta["container_id"]
                workspace = Path(meta["workspace"])
                if (not all(isinstance(v, str) for v in (rid, key, cid))
                        or not validate_uuid_v4(rid) or name != container_name_for(rid)
                        or not workspace.is_absolute() or workspace.anchor.startswith("\\\\")
                        or root.parent.name != workspace_dir_name(workspace_hash_v1(workspace))
                        or key != workspace_key_for(str(workspace)) or not _local_docker(executor)
                        or not _host_runtime_matches(
                            executor, cid, key, rid,
                            resolve_mount_docker_sock(workspace) if mount_docker_sock is None else mount_docker_sock,
                        )):
                    continue
            except (KeyError, TypeError, ValueError, OSError, CliError):
                continue
            candidate = dict(runtime_id=rid, workspace_key=key, container_id=cid)
            if include_workspace:
                candidate["workspace"] = str(workspace)
            candidates.append(candidate)
    return candidates


def reauthorize_host_runtime(identity: Dict[str, str], executor: Any, registry_root: Path,
                             authority: HostRuntimeAuthority, *, mount_docker_sock: bool) -> bool:
    """Renew only the exact running instance. Never stop, recreate or reattach it."""
    from aisc.adapters.container_registry import find_by_runtime_id

    def current():
        rid = identity["runtime_id"]
        if not validate_uuid_v4(rid) or not _local_docker(executor):
            return False
        found = find_by_runtime_id(registry_root, rid)
        if not found:
            return False
        _, meta = found
        key = identity["workspace_key"]
        return (meta.get("network") == "host_proxy" and meta.get("owner") == "workbench"
                and not meta.get("machine") and re.fullmatch(r"[0-9a-f]{64}", key)
                and key == workspace_key_for(str(Path(meta["workspace"]).resolve()))
                and identity == {k: meta[k] for k in ("runtime_id", "workspace_key", "container_id")}
                and _host_runtime_matches(executor, identity["container_id"], key, rid,
                                          mount_docker_sock))

    if not isinstance(authority, HostRuntimeAuthority) or not current():
        return False
    try:
        if authority.authorize(identity.copy()) is True and current():
            return True
    except Exception:
        pass
    _revoke_host(identity, authority)
    return False


def _resume_stopped_host(executor, registry, meta, mounted, timeout, authority):
    """Called with the workspace lock held. Keep the writable layer on every outcome."""
    from aisc.adapters.container_registry import find_by_runtime_id
    from aisc.domain.docker_ownership import runtime_labels

    rid, key, cid = (meta[k] for k in ("runtime_id", "workspace_key", "container_id"))
    name = container_name_for(rid)
    info, actual = inspect_socket_mount(executor, name, rid, cid)
    if (find_by_runtime_id(registry, rid) != (name, meta)
            or meta.get("network") != "host_proxy" or meta.get("owner") != "workbench"
            or meta.get("machine") or not _local_docker(executor)
            or not re.fullmatch(r"[0-9a-f]{64}", cid) or info["Id"] != cid
            or key != workspace_key_for(str(Path(meta["workspace"]).resolve()))
            or info["State"]["Running"] is not False or actual != mounted
            or info["Config"].get("Entrypoint") != [_HOST_ENTRY]
            or not runtime_labels(rid, "workbench", key).items() <= info["Config"]["Labels"].items()):
        raise _restart_error("Cannot verify stopped host_proxy runtime")
    _revoke_host(meta, authority)
    if executor.run_captured(["start", cid], timeout=30).exit_code:
        raise _restart_error("Cannot start stopped host_proxy runtime")
    with ExitStack() as rollback:
        rollback.callback(executor.stop_container, cid)
        identity = dict(runtime_id=rid, workspace_key=key, container_id=cid)
        if not reauthorize_host_runtime(identity, executor, registry, authority, mount_docker_sock=mounted):
            raise _restart_error("host_proxy requires fresh workspace authorization")
        rollback.callback(_revoke_host, identity, authority)
        if (_wait_ready(executor, cid, rid, timeout) is None
                or not _host_runtime_matches(executor, cid, key, rid, mounted)
                or find_by_runtime_id(registry, rid) != (name, meta)
                or (authority.before_commit and not authority.before_commit())):
            raise _restart_error("Cannot confirm host_proxy restart")
        rollback.pop_all()


def start_runtime(
    runtime_id: str,
    workspace: str,
    image: str,
    network: str,
    scope: str,
    owner: str,
    executor: Any,
    registry_root: Optional[Path] = None,
    ready_timeout: float = _READY_DEFAULT_TIMEOUT,
    proxy_config: Optional[str] = None,
    host_mcp_url: Optional[str] = None,
    max_memory: Optional[str] = None,
    max_cpus: Optional[float] = None,
    machine: Optional[str] = None,
    mount_docker_sock: bool = True,
    _replacement: Optional[Dict[str, Any]] = None,
    _host_authority: Optional[HostRuntimeAuthority] = None,
) -> RuntimeStartResult:
    """Start a Workbench runtime per contract §5.2.

    Acquires the workspace lock, re-validates conflicts (idempotent reuse /
    conflict), creates a detached idle container, waits for readiness, then
    commits the registry entry. On registry-commit failure the new container
    is removed. Returns the §5.2 payload.
    """
    from aisc.adapters.container_registry import (
        list_containers_readonly,
        register,
        unregister,
        workspace_lock,
    )

    # --- validate inputs ---
    if not validate_uuid_v4(runtime_id):
        raise CliError(
            message=f"Invalid runtime ID (must be UUID v4): {runtime_id}",
            exit_code=RuntimeExitCode.INVALID_RUNTIME_ID,
            error_code=RuntimeErrorCode.INVALID_RUNTIME_ID,
        )
    if scope not in ("project", "temporary"):
        raise CliError(
            message=f"Invalid scope (must be project|temporary): {scope}",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code=RuntimeErrorCode.SCOPE_INVALID,
        )
    host = network == "host_proxy"
    managed = (host and owner == "workbench" and not machine
               and _has_host_authority(_host_authority))
    if network_error := _network_error(network, machine, managed=managed):
        raise CliError(
            message=network_error,
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code=RuntimeErrorCode.NETWORK_INVALID,
        )
    if host and host_mcp_url is not None:
        raise _restart_error("Host controls require private handoff")
    if host and not _local_docker(executor):
        raise _restart_error("host_proxy requires a new local Docker workspace")
    if max_memory is not None and not _MEMORY_LIMIT_RE.fullmatch(max_memory):
        raise CliError(
            message=(
                "Invalid max memory (must be digits with an optional "
                "b/k/m/g suffix): " + str(max_memory)
            ),
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code="AISC_ERR_USAGE",
        )

    ws_path = Path(workspace).resolve()
    if not (ws_path.exists() and ws_path.is_dir()):
        raise CliError(
            message=f"Workspace does not exist or is not a directory: {ws_path}",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code=RuntimeErrorCode.WORKSPACE_INVALID,
        )

    canonical_workspace = str(ws_path)

    # IDEA-2 (缺口①): the Workbench never passed --proxy-config, so proxy
    # launches got TUN caps with nothing mounted and the entrypoint silently
    # skipped mihomo. Auto-resolve from the data root (adopting the legacy
    # repo-root config once); an explicit --proxy-config still wins.
    resolved_proxy = proxy_config
    if network == "proxy" and not resolved_proxy:
        from aisc.application.network_subscription import (
            resolve_subscription_config_path,
        )

        resolved_proxy = resolve_subscription_config_path()

    fingerprint = compute_config_fingerprint(
        image, network, scope, canonical_workspace,
        proxy_config_sha256=_proxy_config_sha256(network, resolved_proxy),
        mount_docker_sock=mount_docker_sock,
    )
    ws_key = (_replacement["workspace_key"] if _replacement else
              workspace_key_for(canonical_workspace, machine))
    container_name = container_name_for(runtime_id)
    reg_root = _resolve_registry_root(canonical_workspace, registry_root)

    # S8d: no registry history for this workspace ⇒ its first-ever start
    # (cold) — widen the ready wait. Explicit overrides win.
    if ready_timeout == _READY_DEFAULT_TIMEOUT and not _registry_has_history(reg_root):
        ready_timeout = _READY_COLD_TIMEOUT
        from aisc.applog import append_event as _append

        _append("runtime_cold_start", source="cli", runtime_id=runtime_id,
                ready_timeout=ready_timeout)

    _require_docker(executor)
    _require_image(image, executor)

    # docker-resource 02 §4.1 (C1b): the default-tag → image-ID
    # resolution and the container create are a critical section vs.
    # installer no-cache rebuilds (a retag between resolve and create
    # would pin a brand-new runtime to a stale image). Lock ORDER is
    # frozen: maintenance -> workspace -> registry (never reversed;
    # reconcile follows the same order).
    from aisc.adapters.maintenance_lock import docker_maintenance_lock_at_root
    from aisc.application.data_root import shared_root

    with docker_maintenance_lock_at_root(shared_root()):
        # 容器随镜像同步更新 (KI-4 挂账): the image ID recorded at create time;
        # "" when unobservable (transient probe failure) — the conflict check
        # then simply skips the comparison for this start.
        image_info = _runtime_image_info(image, executor)
        image_id_at_start = (image_info.image_id or "").strip()

        # --- workspace lock covers conflict check -> create -> ready -> commit ---
        # Timeout must exceed ready_timeout so a concurrent project start on the same
        # workspace waits for the winner (then sees its registry entry -> conflict)
        # rather than spuriously failing with STATE_LOCK_TIMEOUT.
        with workspace_lock(reg_root, ws_key, timeout=ready_timeout + 30.0), ExitStack() as stack:
            # Re-validate inside the lock; do not trust client preflight.
            # conflict_check (PreflightCheck) is advisory only and unused here;
            # start decides from matching_runtime_id / conflicts / matching_state.
            _conflict_check, matching_runtime_id, conflicts, matching_state = (
                _check_runtime_conflict(
                    runtime_id=runtime_id,
                    workspace=canonical_workspace,
                    image=image,
                    network=network,
                    scope=scope,
                    registry_root=reg_root,
                    docker_available=True,
                    executor=executor,
                    proxy_config=resolved_proxy,
                    mount_docker_sock=mount_docker_sock,
                )
            )

            if _replacement:
                # The lock was acquired after inspect. Never replace a concurrent
                # winner or suppress conflicts involving any other container.
                current = list_containers_readonly(reg_root).get(container_name)
                if current != _replacement or any(
                    c.get("container_name") != container_name for c in conflicts
                ):
                    raise _restart_error("Runtime changed during restart; retry")
                matching_runtime_id = None
                conflicts = []

            # Idempotent reuse: same runtime_id + same fingerprint already registered.
            if matching_runtime_id == runtime_id:
                reg_entries = list_containers_readonly(reg_root)
                reuse_name = ""
                reuse_meta: Dict[str, Any] = {}
                for nm, meta in reg_entries.items():
                    if isinstance(meta, dict) and meta.get("runtime_id") == runtime_id \
                            and meta.get("config_fingerprint") == fingerprint:
                        reuse_name = nm
                        reuse_meta = meta
                        break
                if host:
                    cid = reuse_meta.get("container_id", "")
                    identity = dict(workspace_key=ws_key, runtime_id=runtime_id, container_id=cid)
                    if matching_state == "stopped" and reuse_name == container_name:
                        _resume_stopped_host(executor, reg_root, reuse_meta, mount_docker_sock,
                                             ready_timeout, _host_authority)
                    elif (matching_state != "running" or reuse_name != container_name
                            or not reauthorize_host_runtime(identity, executor, reg_root,
                                                            _host_authority, mount_docker_sock=mount_docker_sock)):
                        raise _restart_error("host_proxy requires fresh workspace authorization")
                    return _build_start_payload(
                        runtime_id, canonical_workspace, image, network, scope, reuse_name,
                        cid, "running", True, reused=True, fingerprint=fingerprint,
                    )
                # 挂账 heal: legacy records carry no image_id — record the
                # current image's ID in place so future rebuilds under the same
                # tag are detected. svc-2 adds the same in-place heal for the
                # gateway host port (Docker-observed, only when a mapping really
                # exists). set_default=False: a metadata fix must not steal the
                # registry default from another container.
                healed = dict(reuse_meta)
                changed = False
                if reuse_name and not str(healed.get("image_id") or "").strip() \
                        and image_id_at_start:
                    healed["image_id"] = image_id_at_start
                    changed = True
                if reuse_name and not int(healed.get("web_gateway_host_port") or 0):
                    from aisc.application.web_gateway import read_gateway_mapping

                    mapping = read_gateway_mapping(executor, reuse_name)
                    if mapping and mapping.get("active"):
                        healed["web_gateway_host_port"] = mapping["host_port"]
                        changed = True
                if reuse_name and changed:
                    register(reg_root, reuse_name, healed, set_default=False)
                from aisc.applog import append_event

                append_event("container_reused", source="cli",
                             container=reuse_name, runtime_id=runtime_id,
                             state=matching_state or "unknown")
                state = matching_state or "unknown"
                ready = state == "running"
                # A stopped matching runtime cannot satisfy `start`'s running
                # contract; restart it so the caller gets a ready runtime rather
                # than a reused-but-stopped limbo. `reused` stays True (the
                # container itself is reused, not freshly created).
                if state == "stopped":
                    start_proc = executor.run_captured(["start", reuse_name], timeout=30.0)
                    if start_proc.exit_code != 0:
                        raise CliError(
                            message=f"Failed to restart reused runtime: {(start_proc.stderr or '').strip()}",
                            exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                            error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
                            data={"container_name": reuse_name, "reused": True},
                        )
                    ctx = _wait_ready(executor, reuse_name, runtime_id, ready_timeout)
                    if ctx is None:
                        raise CliError(
                            message=f"Reused runtime did not become ready within {ready_timeout}s",
                            exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                            error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
                            data={"container_name": reuse_name, "reused": True},
                        )
                    state = "running"
                    ready = True
                return _build_start_payload(
                    runtime_id, canonical_workspace, image, network, scope,
                    reuse_name, reuse_meta.get("container_id", ""),
                    state, ready, reused=True, fingerprint=fingerprint,
                )

            # 容器随镜像同步更新 (KI-4): recreate-only conflicts (a rebuilt
            # image under the same tag) are healed in place — remove the stale
            # container + registry record, then fall through to create fresh.
            if conflicts and all(c.get("recreatable") for c in conflicts):
                for stale in conflicts:
                    stale_name = stale.get("container_name", "")
                    if stale_name:
                        previous = list_containers_readonly(reg_root).get(stale_name, {})
                        if previous.get("network") == "host_proxy":
                            _revoke_host(previous, _host_authority)
                            if not _safe_remove(executor, previous["container_id"]):
                                raise _restart_error("Could not remove obsolete host_proxy runtime")
                        else:
                            _safe_remove(executor, stale_name)
                        unregister(reg_root, stale_name)
                conflicts = []
            # Any conflict blocks creation.
            if conflicts:
                detail = "; ".join(
                    f"{c.get('container_name', c.get('runtime_id', '?'))}: {c.get('reason', '')}"
                    for c in conflicts
                )
                raise CliError(
                    message=f"Runtime conflict prevents start: {detail}",
                    exit_code=RuntimeExitCode.RUNTIME_CONFLICT,
                    error_code=RuntimeErrorCode.RUNTIME_CONFLICT,
                    data={"conflicts": conflicts, "config_fingerprint": fingerprint},
                )

            # --- create detached idle container ---
            from aisc.domain.docker_ownership import label_args, runtime_labels

            argv = [
                "run", "-d",
                "--name", container_name,
                *label_args(runtime_labels(runtime_id, owner, ws_key)),
                # F2 (D-10): the container reaches the host MCP through the
                # host-gateway alias (Docker Desktop resolves it natively;
                # native-Linux engines need this mapping — T-F2a PoC).
                "--add-host=host.docker.internal:host-gateway",
                "-e", f"CLI_SCOPE={scope}",
                "-e", "AISC_RUNTIME_MODE=idle",
                "-e", f"AISC_RUNTIME_ID={runtime_id}",
                "-e", "TERM=xterm-256color",
                # v2.1.8 T2: workspace key for the SQLite bash history chain
                # (raw hex — distinct from the sha256-v1- directory name).
                "-e", f"AISC_WORKSPACE_HASH={ws_key}",
                # 2.1.9 T3b (R1): artifact registry bridge mount — the
                # container-side `aisc` shim writes the same JSONL registry
                # the host CLI/Workbench reads. Created host-side so the
                # bind mount is real.
                "-e", "AISC_ARTIFACT_ROOT=/root/.local/state/aisc-artifacts",
                # runtime-lifecycle-ux 3a: the entrypoint stamps the toolchain
                # environment baseline with the content-addressed image id.
                "-e", f"AISC_IMAGE_ID={image_id_at_start}",
                # F2 (D-10): host-tools MCP endpoint (full URL incl. token
                # query). Absent = the feature is off; the entrypoint then
                # leaves the agents' MCP registrations untouched.
                *(["-e", f"AISC_HOST_MCP_URL={host_mcp_url}"] if host_mcp_url else []),
                # PERF P8 (D-13): low-spec resource limits — the container's
                # own budget, distinct from the WSL2 VM's. Only new containers;
                # a rebuild (remove + start) is how existing ones pick it up.
                *(["--memory", max_memory] if max_memory else []),
                *(["--cpus", str(max_cpus)] if max_cpus is not None else []),
                "-v", f"{canonical_workspace}:/root/app",
                # D-22: pass the host Docker daemon into the workspace so
                # agents can run `docker` there. Equivalent to host root —
                # gated by config.json defaults.mount_docker_sock (default on).
                *(["-v", "/var/run/docker.sock:/var/run/docker.sock"]
                  if mount_docker_sock else []),
            ]
            # svc-2 (web gateway): allocate a loopback host port and publish the
            # container-side gateway. Bind conflicts retry with the next free
            # port; the host port is runtime metadata only — never part of the
            # config fingerprint (decisions.md §7).
            from aisc.application.web_gateway import (
                allocate_gateway_host_port,
                docker_publish_argv,
                is_bind_conflict,
                registry_host_ports,
            )

            gw_exclude = registry_host_ports(list_containers_readonly(reg_root))
            gw_host_port = allocate_gateway_host_port(exclude=gw_exclude)
            # 2.1.9 T3b (R1): host-side artifacts root for the container
            # bridge mount (see the AISC_ARTIFACT_ROOT env above).
            from aisc.application.data_root import shared_root as _shared_root

            artifacts_root = _shared_root() / "artifacts"
            artifacts_root.mkdir(parents=True, exist_ok=True)
            argv.extend([
                "-v", f"{artifacts_root}:/root/.local/state/aisc-artifacts",
            ])
            # Stage 7 (DATA-01): project-scope agent config mounts from the
            # data root; dirs are created host-side so bind mounts are real.
            # Fail closed: resolver errors propagate — never copy agent state
            # into the workspace again.
            toolchain_storage = ""
            if scope not in ("temporary", "temp", "global"):
                from aisc.application.data_root import DataRootResolver
                from aisc.application.toolchain import (
                    prepare_toolchain,
                    toolchain_mount_argv,
                )

                ws_state_dir = DataRootResolver().resolve(
                    Path(canonical_workspace)
                ).workspace_dir
                for sub in ("claude", "codex", "cc-switch", "runtime"):
                    (ws_state_dir / sub).mkdir(parents=True, exist_ok=True)
                argv.extend([
                    "-v", f"{ws_state_dir / 'claude'}:/root/.claude",
                    "-v", f"{ws_state_dir / 'codex'}:/root/.codex",
                    "-v", f"{ws_state_dir / 'cc-switch'}:/root/.cc-switch",
                    "-v", f"{ws_state_dir / 'runtime'}:/root/.local/state/cc-switch",
                ])
                if image_info.codex_tmpfs or (ws_state_dir / "codex" / "config.toml").is_file():
                    argv.extend(["--tmpfs", "/root/.codex/tmp:mode=0700"])
                # runtime-lifecycle-ux 3a: project scope mounts the persistent
                # toolchain (host_bind per the Windows spike decision). Failures
                # to prepare propagate — a broken toolchain dir must not be
                # silently swallowed into a runtime without it.
                prepare_toolchain(ws_state_dir, image_id=image_id_at_start)
                argv.extend(toolchain_mount_argv(ws_state_dir))
                toolchain_storage = "host_bind"
            if host:
                # The forwarding supervisor stays PID 1. Existing scope wrappers
                # read /proc/1/environ, so entrypoint.sh's child exports alone
                # cannot supply these paths. Project mounts are created above.
                home = "/tmp/aisc-home" if scope == "temporary" else "/root"
                argv.extend(["-e", f"CLAUDE_CONFIG_DIR={home}/.claude",
                             "-e", f"CC_SWITCH_CONFIG_DIR={home}/.cc-switch",
                             "-e", f"CODEX_CONFIG_DIR={home}/.codex",
                             "-e", f"CODEX_HOME={home}/.codex"])
                # Old images must fail at exec, before their ordinary entrypoint.
                # The forwarding core owns DNS inside this network namespace.
                # No secondary resolver or Docker/host search suffix.
                argv.extend(["--entrypoint", _HOST_ENTRY, "--pull=never",
                             "--cap-add=NET_ADMIN", "--device", "/dev/net/tun",
                             "--dns", "127.0.0.1", "--dns-search", ".",
                             "--sysctl", "net.ipv6.conf.all.disable_ipv6=0",
                             "--tmpfs", "/run/aisc-forward:mode=0700"])
            if network == "proxy":
                argv.extend(["--cap-add=NET_ADMIN", "--device", "/dev/net/tun"])
                if resolved_proxy:
                    argv.extend(["-v", f"{resolved_proxy}:/etc/mihomo/config.yaml:ro"])
            argv.append(image)

            if _replacement:
                if _replacement.get("network") == "host_proxy":
                    _revoke_host(_replacement, _host_authority)
                stack.enter_context(_stage_replacement(
                    executor, container_name, _replacement["container_id"]
                ))

            base_argv = argv[:-1]  # everything except the image; publish goes last
            proc = None
            for _attempt in range(5):
                argv = base_argv + docker_publish_argv(gw_host_port) + [image]
                proc = executor.run_captured(argv, timeout=60.0)
                if proc.exit_code == 0 and (proc.stdout or "").strip():
                    break
                stderr = (proc.stderr or "").strip()
                bind_conflict = is_bind_conflict(stderr)
                if bind_conflict or _replacement:
                    # Docker may reserve the name before a port or OCI failure.
                    # Free it for a retry or restoration of the old runtime. Remove only
                    # the exact ID returned by THIS run, never a name lookup,
                    # and do not force-remove a container that became running.
                    created_id = (proc.stdout or "").strip()
                    cleaned = not created_id
                    if re.fullmatch(r"[0-9a-f]{64}", created_id):
                        try:
                            cleaned = executor.remove_container(
                                created_id, force=False).exit_code == 0
                        except Exception:
                            cleaned = False
                    if bind_conflict and cleaned and _attempt < 4:
                        gw_exclude.add(gw_host_port)
                        gw_host_port = allocate_gateway_host_port(
                            exclude=gw_exclude, start_hint=gw_host_port + 1)
                        continue
                raise CliError(
                    message=f"Failed to create runtime container: {stderr}",
                    exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                    error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
                    data={"container_name": container_name, "config_fingerprint": fingerprint},
                )
            container_id = proc.stdout.strip()

            from aisc.applog import append_event

            append_event("container_created", source="cli",
                         container=container_name, runtime_id=runtime_id, image=image)
            append_event("web_gateway_allocated", source="cli",
                         container=container_name, runtime_id=runtime_id,
                         container_port=45871, host_port=gw_host_port,
                         protocol="http")

            # No business startup until the owned core has confirmed a
            # challenge via this container. Never trust a generic ready file.
            target = container_id if host else container_name
            rollback = stack.enter_context(ExitStack())
            cleanup_ok = False

            def discard():
                nonlocal cleanup_ok
                cleanup_ok = _safe_remove(executor, target)

            if not host or re.fullmatch(r"[0-9a-f]{64}", container_id):
                rollback.callback(discard)
            if host:
                identity = dict(workspace_key=ws_key, runtime_id=runtime_id,
                                container_id=container_id)
                approved = False
                try:
                    if (_host_authority is not None
                            and _host_runtime_matches(executor, container_id, ws_key,
                                                      runtime_id, mount_docker_sock)):
                        # Even a failed handoff may already have opened a listener.
                        rollback.callback(_revoke_host, identity, _host_authority)
                        approved = _host_authority.authorize(identity.copy()) is True
                except Exception:
                    approved = False
                if not approved:
                    raise _restart_error(
                        "host_proxy authorization failed or Docker loopback is incompatible. "
                        "External traffic remains blocked."
                    )
            ctx = _wait_ready(executor, target, runtime_id, ready_timeout)
            if ctx is None:
                # Best-effort cleanup; report partial identity.
                rollback.close()
                append_event("container_ready_timeout", level="error", source="cli",
                             container=container_name, runtime_id=runtime_id)
                raise CliError(
                    message=f"Runtime container did not become ready within {ready_timeout}s",
                    exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                    error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
                    data={
                        "container_name": container_name,
                        "container_id": container_id,
                        "config_fingerprint": fingerprint,
                    },
                )
            if host and not _host_runtime_matches(executor, container_id, ws_key, runtime_id,
                                                  mount_docker_sock):
                raise _restart_error("host_proxy runtime changed during authorization")
            append_event("container_ready", source="cli",
                         container=container_name, runtime_id=runtime_id)
            append_event("web_gateway_ready", source="cli",
                         container=container_name, runtime_id=runtime_id,
                         container_port=45871, host_port=gw_host_port,
                         protocol="http")

            # A cancelled owner closes its private input. Keep rollback armed
            # through the last acknowledgment before persisting the runtime.
            if host and _host_authority.before_commit and not _host_authority.before_commit():
                raise _restart_error("No confirmation for host_proxy registration")
            # --- commit registry entry (registry lock acquired inside register) ---
            try:
                register(reg_root, container_name, {
                    "image": image,
                    "workspace": canonical_workspace,
                    "network": network,
                    "label": "",
                    "runtime_id": runtime_id,
                    "owner": owner,
                    "scope": scope,
                    "config_fingerprint": fingerprint,
                    "container_id": container_id,
                    "workspace_key": ws_key,
                    "image_id": image_id_at_start,
                    "web_gateway_host_port": gw_host_port,
                    # runtime-lifecycle-ux Stage 1 (02 §1): session-ephemeral by
                    # default; dependency_policy derives from scope (D-RUNTIME-09).
                    "lifecycle": "ephemeral",
                    "retention": "remove_on_close",
                    "dependency_policy": (
                        "persistent_toolchain" if scope == "project" else "ephemeral_toolchain"
                    ),
                    "toolchain_storage": toolchain_storage,
                    **{k: _replacement[k] for k in (
                        "label", "lifecycle", "retention", "workbench_instance_id",
                    ) if _replacement and k in _replacement},
                }, set_default=_replacement is None)
            except (ValueError, OSError) as exc:
                # Any other error unwinds the same stack, preserving its code.
                rollback.close()
                raise CliError(
                    message=(
                        f"Failed to commit registry: {exc}. "
                        f"Container cleanup {'succeeded' if cleanup_ok else 'FAILED - orphaned'}."
                    ),
                    exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                    error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
                    data={
                        "container_name": container_name,
                        "container_id": container_id,
                        "config_fingerprint": fingerprint,
                        "cleanup_ok": cleanup_ok,
                    },
                ) from exc

            rollback.pop_all()
            return _build_start_payload(
                runtime_id, canonical_workspace, image, network, scope,
                container_name, container_id,
                state="running", ready=True, reused=False, fingerprint=fingerprint,
            )


def _safe_remove(executor: Any, container_name: str) -> bool:
    """Best-effort ``docker rm -f``; returns True if it succeeded."""
    try:
        result = executor.remove_container(container_name, force=True)
        return result.exit_code == 0
    except Exception:
        return False


def _snapshot_from_registry(
    name: str,
    meta: Dict[str, Any],
    docker_state: Optional[str],
    observed_at: str,
    registry_state: str = "registered",
) -> RuntimeSnapshot:
    """Build a RuntimeSnapshot from a registry entry + observed Docker state.

    ``registry_state`` is "registered" when the meta came from the registry,
    or "missing" when the container was discovered via Docker labels only.
    runtime-lifecycle-ux 3a: project runtimes also carry the dependency
    policy + host-side toolchain health (advisory; stat-only, never gates).
    """
    state = docker_state or "not_found"
    snapshot = RuntimeSnapshot(
        runtime_id=meta.get("runtime_id", ""),
        state=state,
        workspace=meta.get("workspace", ""),
        image=meta.get("image", ""),
        network=meta.get("network", "direct"),
        scope=meta.get("scope", "project"),
        owner=meta.get("owner", ""),
        config_fingerprint=meta.get("config_fingerprint", ""),
        container_name=name,
        container_id=meta.get("container_id", ""),
        registry_state=registry_state,
        observed_at=observed_at,
    )
    policy = str(meta.get("dependency_policy") or "")
    if not policy:
        policy = "persistent_toolchain" if snapshot.scope == "project" else "ephemeral_toolchain"
    snapshot.dependency_policy = policy
    if meta.get("toolchain_storage") == "host_bind" and snapshot.workspace:
        try:
            from aisc.application.data_root import DataRootResolver
            from aisc.application.toolchain import toolchain_health

            ws_dir = DataRootResolver().resolve(Path(snapshot.workspace)).workspace_dir
            snapshot.toolchain = toolchain_health(ws_dir)
        except Exception:
            pass  # advisory only — an unresolvable data root is not a failure
    return snapshot


def list_runtimes(
    executor: Any,
    registry_root: Path,
    owner: Optional[str] = None,
    workspace: Optional[str] = None,
    machine: Optional[str] = None,
) -> List[RuntimeSnapshot]:
    """List runtimes with registry/Docker reconciliation per contract §5.3.

    Docker unavailable -> CliError(3); never disguises cached state as live.
    Containers present in Docker but absent from registry are marked
    ``registry_state: "missing"`` and never auto-deleted.
    """
    from aisc.adapters.container_registry import list_containers

    _require_docker(executor)

    canonical_workspace = str(Path(workspace).resolve()) if workspace else None
    ws_key = workspace_key_for(canonical_workspace, machine) if canonical_workspace else None
    observed_at = iso_now()

    reg_entries = list_containers(registry_root)

    # Docker-managed runtime containers for this workspace (or all if no ws).
    docker_containers = _list_docker_runtime_containers(executor, workspace_key=ws_key)
    docker_by_name = {dc["container_name"]: dc for dc in docker_containers}

    snapshots: List[RuntimeSnapshot] = []
    seen_names: set = set()

    for name, meta in reg_entries.items():
        if not isinstance(meta, dict):
            continue
        if owner is not None and meta.get("owner", "") != owner:
            continue
        if canonical_workspace is not None:
            try:
                if str(Path(meta.get("workspace", "")).resolve()) != canonical_workspace:
                    continue
            except Exception:
                continue
        dc = docker_by_name.get(name)
        docker_state = dc["state"] if dc else None
        snapshots.append(_snapshot_from_registry(name, meta, docker_state, observed_at))
        seen_names.add(name)

    # Docker-only (registry missing) containers for this workspace.
    for dc in docker_containers:
        name = dc["container_name"]
        if name in seen_names:
            continue
        if owner is not None and dc.get("owner", "") != owner:
            continue
        snapshots.append(RuntimeSnapshot(
            runtime_id=dc.get("runtime_id", ""),
            state=dc.get("state", "unknown"),
            workspace=canonical_workspace or "",
            image=dc.get("image", ""),
            network="",
            scope="",
            owner=dc.get("owner", ""),
            config_fingerprint="",
            container_name=name,
            container_id=dc.get("container_id", ""),
            registry_state="missing",
            observed_at=observed_at,
        ))

    return snapshots


def _web_access_for(executor: Any, container_name: str, docker_state: Optional[str],
                    meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """svc-2: snapshot_web_access wrapped for RuntimeSnapshot.web_access."""
    from aisc.application.web_gateway import snapshot_web_access

    return snapshot_web_access(
        executor, container_name, docker_state,
        registry_has_gateway=bool((meta or {}).get("web_gateway_host_port")),
    ).to_dict()


def inspect_runtime(
    runtime_id: str,
    executor: Any,
    registry_root: Path,
) -> RuntimeSnapshot:
    """Return a single runtime snapshot per contract §5.4.

    Distinguishes ``not_found`` (Docker & registry both absent), ``stopped``
    (container exists, not running) and ``unknown`` (Docker daemon/permission
    unavailable). svc-2: also carries ``web_access`` (gateway reachability;
    absent on the list path).
    """
    from aisc.adapters.container_registry import find_by_runtime_id
    from aisc.domain.web_services import web_access_unavailable

    if not validate_uuid_v4(runtime_id):
        raise CliError(
            message=f"Invalid runtime ID (must be UUID v4): {runtime_id}",
            exit_code=RuntimeExitCode.INVALID_RUNTIME_ID,
            error_code=RuntimeErrorCode.INVALID_RUNTIME_ID,
        )

    observed_at = iso_now()

    # Docker unavailable -> cannot confirm actual state.
    if not _check_docker(executor):
        return RuntimeSnapshot(
            runtime_id=runtime_id,
            state="unknown",
            registry_state="unknown",
            observed_at=observed_at,
            stale=True,
            web_access=web_access_unavailable("docker_unavailable").to_dict(),
        )

    found = find_by_runtime_id(registry_root, runtime_id)
    reg_name, reg_meta = (found if found else (None, None))
    dc = _find_docker_container_by_runtime_id(runtime_id, executor)

    if reg_name is None and dc is None:
        return RuntimeSnapshot(
            runtime_id=runtime_id,
            state="not_found",
            registry_state="not_found",
            observed_at=observed_at,
            web_access=web_access_unavailable("runtime_not_running").to_dict(),
        )

    if reg_name is not None and reg_meta is not None:
        docker_state = dc["state"] if dc else "not_found"
        snapshot = _snapshot_from_registry(reg_name, reg_meta, docker_state, observed_at)
        if snapshot.network == "host_proxy" and docker_state == "running":
            # A label lookup alone may describe a replacement. Never return
            # the registry's old container ID as a fresh, running observation.
            key = reg_meta.get("workspace_key")
            if (not dc or dc["container_name"] != reg_name or not dc["container_id"]
                    or not snapshot.container_id.startswith(dc["container_id"])
                    or not snapshot.workspace or snapshot.owner != "workbench" or reg_meta.get("machine")
                    or key != workspace_key_for(str(Path(snapshot.workspace).resolve()))
                    or not _local_docker(executor)
                    or not _host_runtime_matches(executor, snapshot.container_id, key, runtime_id, None)):
                snapshot.state = "unknown"
                snapshot.stale = True
                return snapshot
        snapshot.web_access = _web_access_for(executor, reg_name, docker_state, reg_meta)
        return snapshot

    # Docker-only (registry missing).
    docker_state = dc["state"] if dc else "not_found"
    container_name = dc["container_name"] if dc else ""
    return RuntimeSnapshot(
        runtime_id=runtime_id,
        state=docker_state,
        container_name=container_name,
        container_id=dc["container_id"] if dc else "",
        registry_state="missing",
        observed_at=observed_at,
        web_access=_web_access_for(executor, container_name, docker_state, None),
    )


class _MemoExecutor:
    """PERF P1: per-invocation result memo for the merged status path.

    The snapshot and services halves resolve the SAME runtime independently
    (label-filtered ps + container inspect each); identical read calls within
    one invocation return the cached result. Only wraps read-shaped use —
    the status path issues no mutations."""

    def __init__(self, inner: Any):
        self._inner = inner
        self._cache: dict = {}

    def __getattr__(self, name: str):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def wrapper(*args, **kwargs):
            key = (name, repr(args), tuple(sorted(kwargs.items())))
            if key not in self._cache:
                self._cache[key] = attr(*args, **kwargs)
            return self._cache[key]

        return wrapper


def runtime_status(
    runtime_id: str,
    executor: Any,
    registry_root: Path,
    services_deadline_s: float = 3.0,
) -> dict:
    """PERF P1: ``aisc runtime status`` — inspect + services in ONE CLI
    invocation (each spawn costs ~750ms of pure process overhead; the 5s
    poll tick used to pay it twice).

    The snapshot is authoritative; ``services`` is a best-effort NESTED
    field computed under a deadline — timeout/failure yields ``None`` and
    never drags the snapshot down (keeps the poll's stale/fresh semantics
    clean AND keeps a slow services half from polluting the backoff
    ladder's slow signal with foreign latency)."""
    import threading

    memo = _MemoExecutor(executor)
    snapshot = inspect_runtime(
        runtime_id=runtime_id, executor=memo, registry_root=registry_root
    ).to_dict()

    services: Any = None
    box: dict = {}

    def _collect():
        try:
            from aisc.application.web_gateway import runtime_services

            box["r"] = runtime_services(
                runtime_id=runtime_id,
                executor=memo,
                registry_root=registry_root,
            ).to_dict()
        except Exception:
            box["error"] = True  # best-effort: swallowed, services stays None

    t = threading.Thread(target=_collect, daemon=True)
    t.start()
    t.join(services_deadline_s)
    if "r" in box:
        services = box["r"]
    return {"snapshot": snapshot, "services": services}


def _resolve_container_for_lifecycle(
    runtime_id: str,
    executor: Any,
    registry_root: Path,
) -> Tuple[str, str, Dict[str, Any], str]:
    """Resolve (container_name, container_id, meta, registry_state) for
    stop/restart/remove.

    Prefers the registry entry (registry_state="registered"); falls back to
    Docker label discovery (registry_state="missing"). Raises
    CliError(RUNTIME_NOT_FOUND) if absent from both.
    """
    from aisc.adapters.container_registry import find_by_runtime_id

    if not validate_uuid_v4(runtime_id):
        raise CliError(
            message=f"Invalid runtime ID (must be UUID v4): {runtime_id}",
            exit_code=RuntimeExitCode.INVALID_RUNTIME_ID,
            error_code=RuntimeErrorCode.INVALID_RUNTIME_ID,
        )
    _require_docker(executor)

    found = find_by_runtime_id(registry_root, runtime_id)
    if found is not None:
        name, meta = found
        return name, meta.get("container_id", ""), meta, "registered"

    dc = _find_docker_container_by_runtime_id(runtime_id, executor)
    if dc is not None:
        return dc["container_name"], dc["container_id"], {
            "runtime_id": runtime_id,
            "container_id": dc["container_id"],
            "workspace": "",
            "image": "",
            "network": "",
            "scope": "",
            "owner": "",
            "config_fingerprint": "",
        }, "missing"

    raise CliError(
        message=f"Runtime not found: {runtime_id}",
        exit_code=RuntimeExitCode.GENERAL_ERROR,
        error_code=RuntimeErrorCode.RUNTIME_NOT_FOUND,
    )


def _lifecycle_target(name, meta, authority):
    if meta.get("network") != "host_proxy":
        return name
    _revoke_host(meta, authority)
    return meta["container_id"]


def stop_runtime(
    runtime_id: str,
    executor: Any,
    registry_root: Path,
    grace_seconds: int = 10,
    *, _host_authority: Optional[HostRuntimeAuthority] = None,
) -> RuntimeSnapshot:
    """Stop a runtime but keep container + registry metadata per §5.5.

    Idempotent for a stopped-but-present container: ``docker stop`` on an
    already-stopped container is a no-op success. A runtime whose container
    is gone raises RUNTIME_NOT_FOUND. ``grace_seconds`` is passed through to
    ``docker stop -t`` (CLI default 10; Workbench fast path 3).
    """
    name, container_id, meta, registry_state = _resolve_container_for_lifecycle(
        runtime_id, executor, registry_root
    )
    target = _lifecycle_target(name, meta, _host_authority)
    result = executor.stop_container(target, timeout=grace_seconds)
    if result.exit_code != 0:
        stderr = (result.stderr or "").lower()
        if any(kw in stderr for kw in ("no such", "not found")):
            raise CliError(
                message=f"Runtime container not found: {name}",
                exit_code=RuntimeExitCode.GENERAL_ERROR,
                error_code=RuntimeErrorCode.RUNTIME_NOT_FOUND,
            )
        raise CliError(
            message=f"Failed to stop runtime: {(result.stderr or '').strip()}",
            exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
            error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
        )
    return _snapshot_from_registry(
        name, meta, "stopped", iso_now(), registry_state=registry_state
    )


def _restart_error(message: str) -> CliError:
    return CliError(message=message,
                    exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                    error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED)


@contextmanager
def _stage_replacement(executor: Any, name: str, cid: str):
    """Keep the stopped container until create, ready and register succeed."""
    if _get_container_state(cid, executor) != "stopped":
        raise _restart_error("Stop the runtime before changing its Docker socket mount")
    if executor.run_captured(["rename", cid, f"{name}-old-{cid[:12]}"], timeout=30).exit_code:
        raise _restart_error("Could not stage stopped runtime for replacement")
    try:
        yield
    except BaseException:
        if executor.run_captured(["rename", cid, name], timeout=30).exit_code:
            raise _restart_error(f"Failed to restore stopped runtime {cid} as {name}")
        raise
    if executor.remove_container(cid, force=False).exit_code:
        raise _restart_error(f"Replacement running; failed to remove stopped runtime {cid}")


def resolve_mount_docker_sock(workspace: Optional[str | Path]) -> bool:
    """D-22: read ``defaults.mount_docker_sock`` for this workspace.

    Default-on: a missing or unreadable config never silently disables the
    socket mount; only an explicit ``false`` in the user/workspace layer does.
    """
    from aisc.application.config_service import effective_defaults

    value = effective_defaults(workspace=str(workspace) if workspace else None).get("mount_docker_sock")
    return value if isinstance(value, bool) else True


def inspect_socket_mount(executor: Any, name: str, runtime_id: str,
                         container_id: str) -> Tuple[Dict[str, Any], bool]:
    from aisc.domain.docker_ownership import LABEL_RUNTIME_ID

    inspected = executor.inspect_container(name)
    try:
        info, = json.loads(inspected.stdout) if not inspected.exit_code else []
        cid = info["Id"]
        labels = info["Config"]["Labels"]
        mounted = any(m["Destination"] == "/var/run/docker.sock" for m in info["Mounts"])
        if (not container_id or not cid.startswith(container_id)
                or labels.get(LABEL_RUNTIME_ID) != runtime_id):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):
        raise _restart_error("Cannot verify runtime identity and Docker socket mount") from None

    return info, mounted


def restart_runtime(
    runtime_id: str,
    executor: Any,
    registry_root: Path,
    ready_timeout: float = _READY_DEFAULT_TIMEOUT,
    workspace: Optional[str] = None,
    on_rebuild: Optional[Callable[[], None]] = None,
    *, _host_authority: Optional[HostRuntimeAuthority] = None,
    _network: Optional[str] = None,
) -> RuntimeSnapshot:
    """Reuse unchanged mounts; immutable Docker binds require replacement on drift."""
    from aisc.domain.docker_ownership import runtime_labels

    name, container_id, meta, registry_state = _resolve_container_for_lifecycle(
        runtime_id, executor, registry_root
    )
    ws = workspace or meta.get("workspace")
    if workspace and meta.get("workspace") and Path(workspace) != Path(meta["workspace"]):
        raise _restart_error("Runtime registry workspace mismatch")
    network = meta.get("network") if _network is None else _network
    managed = "host_proxy" in (meta.get("network"), network)
    if _network is not None and not managed:
        raise _restart_error("Expected a host_proxy network transition")
    if managed:
        if reason := _network_error("host_proxy", meta.get("machine"),
                                    managed=isinstance(_host_authority, HostRuntimeAuthority)):
            raise _restart_error(reason)
        if not _local_docker(executor) or meta.get("owner") != "workbench":
            raise _restart_error("Expected a local Workbench runtime")
    enabled = resolve_mount_docker_sock(ws)
    info, mounted = inspect_socket_mount(executor, name, runtime_id, container_id)
    cid = info["Id"]
    labels = info["Config"]["Labels"]

    # Reverify the stopped instance before deciding whether immutable settings changed.
    if mounted != enabled or managed:
        key = meta.get("workspace_key")
        owner = meta.get("owner")
        if (not re.fullmatch(r"[0-9a-f]{64}", key or "") or not owner or not ws
                or cid != container_id
                or name != container_name_for(runtime_id)
                or not runtime_labels(runtime_id, owner, key).items() <= labels.items()):
            raise _restart_error("Cannot safely replace an unverified runtime")
        if managed and (info["State"]["Running"] is not False
                        or workspace_key_for(str(Path(ws).resolve())) != key):
            raise _restart_error("Expected a stopped runtime in the same local workspace")
        if mounted == enabled and network == meta.get("network"):
            from aisc.adapters.container_registry import workspace_lock
            from aisc.adapters.maintenance_lock import docker_maintenance_lock_at_root
            from aisc.application.data_root import shared_root

            with docker_maintenance_lock_at_root(shared_root()), workspace_lock(
                registry_root, key, timeout=ready_timeout + 30.0
            ):
                _resume_stopped_host(executor, registry_root, meta, enabled, ready_timeout, _host_authority)
                return inspect_runtime(runtime_id, executor, registry_root)
        if on_rebuild:
            on_rebuild()
        # Recover creation-only options in memory. Never persist the MCP token.
        host = info["HostConfig"]
        mcp = next((v.partition("=")[2] for v in info["Config"]["Env"]
                    if v.startswith("AISC_HOST_MCP_URL=")), None)
        suffix = ":/etc/mihomo/config.yaml:ro"
        proxy = next((b.removesuffix(suffix) for b in host.get("Binds") or []
                      if b.endswith(suffix)), None)
        start_runtime(
            runtime_id, ws, meta["image"], network, meta["scope"], owner,
            executor, registry_root, ready_timeout, proxy_config=proxy,
            host_mcp_url=None if network == "host_proxy" else mcp,
            max_memory=str(host["Memory"]) if host["Memory"] else None,
            max_cpus=host["NanoCpus"] / 1e9 if host["NanoCpus"] else None,
            mount_docker_sock=enabled, _replacement=meta, _host_authority=_host_authority,
        )
        return inspect_runtime(runtime_id, executor, registry_root)

    result = executor.run_captured(["start", cid], timeout=30.0)
    if result.exit_code != 0:
        raise CliError(
            message=f"Failed to restart runtime: {(result.stderr or '').strip()}",
            exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
            error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
        )
    ctx = _wait_ready(executor, name, runtime_id, ready_timeout)
    if ctx is None:
        raise CliError(
            message=f"Restarted runtime did not become ready within {ready_timeout}s",
            exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
            error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
        )
    return _snapshot_from_registry(
        name, meta, "running", iso_now(), registry_state=registry_state
    )


def remove_runtime(
    runtime_id: str,
    executor: Any,
    registry_root: Path,
    force: bool = False,
    *, _host_authority: Optional[HostRuntimeAuthority] = None,
) -> RuntimeSnapshot:
    """Delete the container and unregister the runtime per §5.5.

    A running runtime is rejected unless ``force`` is set. Idempotent: removing
    an already-removed runtime returns a not_found snapshot (rc 0) per §十二.
    """
    from aisc.adapters.container_registry import unregister_by_runtime_id

    try:
        name, container_id, meta, _registry_state = _resolve_container_for_lifecycle(
            runtime_id, executor, registry_root
        )
    except CliError as exc:
        if exc.error_code == RuntimeErrorCode.RUNTIME_NOT_FOUND:
            # Idempotent: already removed -> not_found success (contract §十二).
            return RuntimeSnapshot(
                runtime_id=runtime_id,
                state="not_found",
                workspace="",
                image="",
                network="",
                scope="",
                owner="",
                config_fingerprint="",
                container_name="",
                container_id="",
                registry_state="not_found",
                observed_at=iso_now(),
            )
        raise

    # Refuse to remove a running runtime without --force.
    state = _get_container_state(name, executor)
    if state == "running" and not force:
        raise CliError(
            message=(
                f"Runtime {runtime_id} is running. "
                "Stop it first or pass --force to remove a running runtime."
            ),
            exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
            error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
            data={"runtime_id": runtime_id, "state": "running"},
        )

    target = _lifecycle_target(name, meta, _host_authority)
    result = executor.remove_container(target, force=force)
    if result.exit_code != 0:
        stderr = (result.stderr or "").lower()
        if not any(kw in stderr for kw in ("no such", "not found")):
            raise CliError(
                message=f"Failed to remove runtime: {(result.stderr or '').strip()}",
                exit_code=RuntimeExitCode.RUNTIME_OPERATION_FAILED,
                error_code=RuntimeErrorCode.RUNTIME_OPERATION_FAILED,
            )

    unregister_by_runtime_id(registry_root, runtime_id)

    from aisc.applog import append_event

    append_event("container_removed", source="cli",
                 container=name, runtime_id=runtime_id)

    return RuntimeSnapshot(
        runtime_id=runtime_id,
        state="not_found",
        workspace=meta.get("workspace", ""),
        image=meta.get("image", ""),
        network=meta.get("network", ""),
        scope=meta.get("scope", ""),
        owner=meta.get("owner", ""),
        config_fingerprint=meta.get("config_fingerprint", ""),
        container_name=name,
        container_id=container_id,
        registry_state="not_found",
        observed_at=iso_now(),
    )


