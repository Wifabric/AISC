"""Extensions (skills / MCP / plugins) host-side data plane (v2.1.16 b5).

Mirrors ``aisc.application.cc_switch_provider``: resolves the running
container for a runtime, then ``docker exec -i``s the in-container adapter
(``aisc-extensions-adapter``). The adapter speaks ``aisc.extensions/v1``;
this layer validates the envelope and maps adapter failures onto CliError
with the adapter's stable codes. No secret crosses argv — the MCP config
rides stdin (same channel discipline as the provider adapter).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from aisc.application.runtime import resolve_running_container
from aisc.domain.models import CliError, RuntimeExitCode

from aisc.application.cc_switch_provider import _SCOPE_WRAPPER

PROTOCOL = "aisc.extensions/v1"
ADAPTER_PATH = "/usr/local/bin/aisc-extensions-adapter"
UNSUPPORTED_OP = "AISC_ERR_EXTENSIONS_UNSUPPORTED_OP"

_OPS = (
    "list", "toggle", "delete", "skill-install", "mcp-add",
    "plugin-install", "plugin-uninstall", "plugin-update",
    "skill-install-group", "skill-search", "skill-describe", "deeplink", "skill-repo-add",
    "skill-repos-list", "skill-repo-remove", "skill-update-group",
    "skill-update", "plugin-market-list", "plugin-market-add",
    "plugin-market-remove", "plugin-search",
    "mcp-search", "mcp-market-install", "updates-check",
    "sync-management",
    "github-auth-status", "github-auth-save", "github-auth-check",
)
_KINDS = ("skills", "mcp", "plugins")
_AGENTS = ("claude", "codex")
_SOURCE_MAINTENANCE_OPS = frozenset({
    "skill-repos-list", "skill-repo-remove",
    "plugin-market-list", "plugin-market-add", "plugin-market-remove",
})


def _legacy_argparse_source_unsupported(op: str, stderr: str) -> bool:
    """Match only an old in-container adapter's exact argparse boundary.

    Old images reject R2 source ops before the JSON envelope exists. Keep
    database/network stderr and unrelated argparse failures retryable/visible
    rather than mislabeling them as an upgrade-only condition.
    """
    return (
        op in _SOURCE_MAINTENANCE_OPS
        and "usage: aisc-extensions-adapter" in stderr
        and f"invalid choice: '{op}'" in stderr
    )


def _group_timeout_seconds(specs: list[str]) -> float:
    """Cover probe + up to three clones + installs/enables in the adapter."""
    repos = len({spec.split(":", 1)[0] for spec in specs})
    return 30.0 + 450.0 * repos + 240.0 * len(specs)


def _validate(op: str, kind: Optional[str], agent: Optional[str]) -> None:
    if op not in _OPS:
        raise CliError(
            message=f"Invalid extensions op: {op}",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code="AISC_ERR_USAGE",
        )
    if kind is not None and kind not in _KINDS:
        raise CliError(
            message=f"Invalid extensions kind: {kind}",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code="AISC_ERR_USAGE",
        )
    if agent is not None and agent not in _AGENTS:
        raise CliError(
            message=f"Invalid extensions agent: {agent}",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code="AISC_ERR_USAGE",
        )


def _exec_adapter(runtime_id, registry_root, executor, op, **kwargs):
    from aisc.application.extension_operation_scope import mutation_scope, READ_OPS
    if op in READ_OPS:
        return _exec_adapter_body(runtime_id, registry_root, executor, op, **kwargs)
    with mutation_scope(registry_root, runtime_id):
        return _exec_adapter_body(runtime_id, registry_root, executor, op, **kwargs)


def _exec_adapter_body(
    runtime_id: str,
    registry_root: Any,
    executor: Any,
    op: str,
    *,
    kind: Optional[str] = None,
    item_id: Optional[str] = None,
    agent: Optional[str] = None,
    on: Optional[bool] = None,
    spec: Optional[str] = None,
    apps: Optional[str] = None,
    query: Optional[str] = None,
    url: Optional[str] = None,
    specs: Optional[list[str]] = None,
    ownership: bool = False,
    timeout: float = 600.0,
    stdin_text: str = "",
) -> Dict[str, Any]:
    from aisc.adapters.docker_ import RealDockerExecutor

    executor = executor or RealDockerExecutor()
    argv = ["exec", "-i"]
    container = resolve_running_container(runtime_id, executor, registry_root)
    from aisc.application.extension_operation_scope import expected_container, operation_marker, READ_OPS
    if expected_container.get():
        identity = executor.run_captured(['container', 'inspect', container, '--format', '{{.Id}}'], timeout=15.0)
        if identity.exit_code != 0 or identity.stdout.strip() != expected_container.get():
            raise CliError(message='Runtime container changed; prepare the module operation again',
                           exit_code=1, error_code='AISC_ERR_EXTENSIONS_TARGET_CHANGED')
    if operation_marker.get() and op not in READ_OPS:
        argv.extend(['-e', 'AISC_MODULE_OPERATION_ID=' + operation_marker.get()])
    argv.append(container)
    argv.extend([
        "bash", "-c",
        _SCOPE_WRAPPER,
        "aisc-scope", "/proc/1/environ", "--",
        ADAPTER_PATH, op,
    ])
    from aisc.application.extension_operation_scope import managed_download
    transfer = managed_download.get()
    if transfer is not None:
        if transfer[0] != op or stdin_text:
            raise CliError(message="Unexpected managed download destination", exit_code=2,
                           error_code="AISC_ERR_USAGE")
        argv.append("--managed-download")
        stdin_text = transfer[1]
    if ownership:
        argv.append('--ownership')
    if kind:
        argv.extend(["--kind", kind])
    if item_id:
        argv.extend(["--id", item_id])
    if agent:
        argv.extend(["--agent", agent])
    if on is not None:
        argv.extend(["--on", "true" if on else "false"])
    if spec:
        argv.extend(["--spec", spec])
    if apps:
        argv.extend(["--apps", apps])
    if query:
        argv.extend(["--query", query])
    if url:
        argv.extend(["--url", url])
    if specs is not None:
        argv.extend(["--specs", json.dumps(specs, ensure_ascii=False,
                                           separators=(",", ":"))])

    result = executor.run_captured(argv, timeout=timeout, input_text=stdin_text)
    if result.exit_code != 0 and not (result.stdout or "").strip():
        stderr = (result.stderr or "").strip()
        if transfer is not None:
            unsupported = "unrecognized arguments: --managed-download" in stderr
            raise CliError(message="Runtime adapter does not support managed downloads" if unsupported
                           else "Runtime could not receive the managed download",
                           exit_code=1, error_code=UNSUPPORTED_OP if unsupported
                           else "AISC_ERR_EXTENSIONS_EXEC_FAILED")
        if ownership and 'unrecognized arguments: --ownership' in stderr:
            raise CliError(message='Runtime adapter cannot provide ownership fingerprints',
                           exit_code=1, error_code=UNSUPPORTED_OP)
        if _legacy_argparse_source_unsupported(op, stderr):
            raise CliError(
                message="当前运行环境不支持扩展来源维护，请升级或重建运行时镜像",
                exit_code=1,
                error_code=UNSUPPORTED_OP,
            )
        raise CliError(
            message=f"extensions {op} failed: {stderr[:200]}",
            exit_code=1,
            error_code="AISC_ERR_EXTENSIONS_EXEC_FAILED",
        )
    try:
        envelope = json.loads((result.stdout or "").strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise CliError(
            message=f"invalid extensions adapter output for {op}: {exc}",
            exit_code=1,
            error_code="AISC_ERR_EXTENSIONS_EXEC_FAILED",
        ) from exc
    if not isinstance(envelope, dict) or envelope.get("schema") != PROTOCOL:
        raise CliError(
            message=f"extensions adapter envelope schema mismatch for {op}",
            exit_code=1,
            error_code="AISC_ERR_EXTENSIONS_EXEC_FAILED",
        )
    if not envelope.get("ok"):
        error = envelope.get("error") or {}
        code = str(error.get("code") or "AISC_ERR_EXTENSIONS_EXEC_FAILED")
        message = str(error.get("message") or f"extensions {op} failed")
        # R2 source maintenance must distinguish an old runtime from transient
        # database/network failures. Legacy adapters have no dedicated code, so
        # classify only their exact unknown-op and stale-schema responses.
        legacy_unsupported = (
            op in _SOURCE_MAINTENANCE_OPS
            and code == "AISC_ERR_USAGE"
            and message == f"unhandled op: {op}"
        )
        stale_schema = (
            op == "skill-repos-list"
            and code == "AISC_ERR_EXTENSIONS_SNAPSHOT_FAILED"
            and message == "skill repository table is unavailable; upgrade the runtime image"
        )
        raise CliError(
            message=message,
            exit_code=1,
            error_code=UNSUPPORTED_OP if legacy_unsupported or stale_schema else code,
        )
    return envelope


def _registry_root(workspace: Optional[str]) -> Path:
    from aisc.application.data_root import workspace_state_dir

    ws_path = Path(workspace).resolve() if workspace else Path.cwd()
    return workspace_state_dir(ws_path)


def extensions_github_auth(runtime_id, op, workspace, request, executor=None):
    _validate(op, None, None)
    envelope = _exec_adapter(runtime_id, _registry_root(workspace), executor, op,
                             stdin_text=json.dumps(request), timeout=60.0)
    return envelope.get('data') or {}


def extensions_list(runtime_id: str, kind: str, workspace: Optional[str],
                    executor: Any, *, ownership: bool = False) -> Dict[str, Any]:
    _validate("list", kind, None)
    envelope = _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "list", kind=kind, ownership=ownership
    )
    result = {"kind": kind, "items": envelope.get("items") or [],
              "operation_id": envelope.get("operation_id")}
    if isinstance(envelope.get('mutation_running'), bool):
        result['mutation_running'] = envelope['mutation_running']
    return result


def extensions_toggle(runtime_id: str, kind: str, item_id: str, agent: str,
                      on: bool, workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("toggle", kind, agent)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "toggle",
        kind=kind, item_id=item_id, agent=agent, on=on,
    )
    return {"kind": kind, "id": item_id, "agent": agent, "on": on}


def extensions_delete(runtime_id: str, kind: str, item_id: str,
                      workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("delete", kind, None)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "delete",
        kind=kind, item_id=item_id,
    )
    return {"kind": kind, "id": item_id}


def extensions_sync_management(runtime_id: str, workspace: Optional[str],
                               executor: Any, *, item_id: Optional[str] = None
                               ) -> Dict[str, Any]:
    """D-11: one-way reconcile of the cc-switch management folder."""
    _validate("sync-management", None, None)
    envelope = _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "sync-management",
        item_id=item_id,
    )
    detail: Dict[str, Any] = {}
    raw = envelope.get("detail")
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                detail = parsed
        except ValueError:
            detail = {}
    result = {"op": "sync-management", "operation_id": envelope.get("operation_id")}
    result.update(detail)
    return result


def extensions_skill_install(runtime_id: str, spec: str,
                             workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("skill-install", None, None)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "skill-install", spec=spec
    )
    return {"kind": "skills", "spec": spec}


def extensions_skill_install_group(
    runtime_id: str, specs: list[str], workspace: Optional[str], executor: Any,
) -> Dict[str, Any]:
    if not isinstance(specs, list) or not specs or not all(
        isinstance(spec, str) and spec.strip() for spec in specs
    ):
        raise CliError(
            message="Invalid extensions skill specs: expected a non-empty string array",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code="AISC_ERR_USAGE",
        )
    _validate("skill-install-group", None, None)
    envelope = _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "skill-install-group",
        specs=specs, timeout=_group_timeout_seconds(specs),
    )
    items = envelope.get("items") or []
    return {
        "kind": "skills",
        "total": envelope.get("total", len(items)),
        "completed": envelope.get("completed", 0),
        "items": items,
        "operation_id": envelope.get("operation_id"),
    }


def extensions_skill_update(runtime_id: str, spec: str,
                             workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("skill-update", None, None)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "skill-update", spec=spec
    )
    return {"kind": "skills", "spec": spec}


def extensions_skill_update_group(
    runtime_id: str, specs: list[str], workspace: Optional[str], executor: Any,
) -> Dict[str, Any]:
    if not isinstance(specs, list) or not specs or not all(
        isinstance(spec, str) and spec.strip() for spec in specs
    ):
        raise CliError(
            message="Invalid extensions skill specs: expected a non-empty string array",
            exit_code=RuntimeExitCode.USAGE_ERROR,
            error_code="AISC_ERR_USAGE",
        )
    _validate("skill-update-group", None, None)
    envelope = _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "skill-update-group",
        specs=specs, timeout=_group_timeout_seconds(specs),
    )
    items = envelope.get("items") or []
    return {
        "kind": "skills",
        "total": envelope.get("total", len(items)),
        "completed": envelope.get("completed", 0),
        "items": items,
        "operation_id": envelope.get("operation_id"),
    }


def extensions_mcp_add(runtime_id: str, config: Dict[str, Any], apps: str,
                       workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("mcp-add", None, None)
    envelope = _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "mcp-add",
        apps=apps, stdin_text=json.dumps(config, ensure_ascii=False),
    )
    return {"kind": "mcp", "apps": apps,
            "operation_id": envelope.get("operation_id")}


def extensions_plugin_install(runtime_id: str, plugin_id: str,
                              workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("plugin-install", None, None)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "plugin-install",
        item_id=plugin_id,
    )
    return {"kind": "plugins", "id": plugin_id}


def extensions_plugin_uninstall(runtime_id: str, plugin_id: str,
                                workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("plugin-uninstall", None, None)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "plugin-uninstall",
        kind="plugins", item_id=plugin_id,
    )
    return {"kind": "plugins", "id": plugin_id}


def extensions_plugin_update(runtime_id: str, plugin_id: str,
                             workspace: Optional[str], executor: Any) -> Dict[str, Any]:
    _validate("plugin-update", None, None)
    _exec_adapter(
        runtime_id, _registry_root(workspace), executor, "plugin-update",
        item_id=plugin_id,
    )
    return {"kind": "plugins", "id": plugin_id}

def extensions_call_raw(runtime_id: str, op: str, workspace: Optional[str],
                        executor: Any, *, kind: Optional[str] = None,
                        item_id: Optional[str] = None, query: Optional[str] = None,
                        url: Optional[str] = None) -> Dict[str, Any]:
    """b7 商城通用透传（skill-search / deeplink / repos / marketplaces）。"""
    _validate(op, kind, None)
    envelope = _exec_adapter(
        runtime_id, _registry_root(workspace), executor, op,
        kind=kind, item_id=item_id, query=query, url=url,
    )
    result = {"op": op, "items": envelope.get("items") or [],
              "operation_id": envelope.get("operation_id")}
    if isinstance(envelope.get("cache"), dict):
        result["cache"] = envelope["cache"]
    return result
