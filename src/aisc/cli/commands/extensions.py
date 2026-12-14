"""``aisc extensions`` command layer (v2.1.16 b5).

Thin argv->application mapping for the extensions data plane
(``aisc.extensions/v1``): skills / MCP / plugins list + lifecycle ops.
All ops non-interactive, ``--format json`` machine-compatible.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict

from aisc.domain.models import CliError


def _runtime(args: argparse.Namespace):
    return args.runtime_id, args.workspace


def cmd_extensions_module(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extension_modules import module_plan, module_step, module_status
    try:
        # Rust writes UTF-8 bytes. Frozen Windows CLI stdin can instead use
        # a locale codec with surrogateescape; do not silently corrupt names.
        # Pooled serve supplies StringIO, whose text was already decoded.
        binary = getattr(sys.stdin, 'buffer', None)
        text = binary.read(1_000_001).decode('utf-8') if binary is not None else sys.stdin.read(1_000_001)
        if len(text) > 1_000_000:
            raise ValueError('request too large')
        request = json.loads(text)
        if not isinstance(request, dict):
            raise ValueError('request must be an object')
    except (ValueError, OSError) as exc:
        raise CliError(message='Invalid module request JSON', exit_code=2, error_code='AISC_ERR_USAGE') from exc
    operation = {'module-plan': module_plan, 'module-step': module_step, 'module-status': module_status}[args.extensions_command]
    return operation(args.runtime_id, args.workspace, request)


def cmd_extensions_github_auth(args):
    from aisc.application.extensions import extensions_github_auth
    try:
        text = sys.stdin.read(16385)
        if len(text) > 16384:
            raise ValueError()
        request = json.loads(text or '{}')
        if not isinstance(request, dict):
            raise ValueError()
    except Exception:
        raise CliError(message='Invalid GitHub MCP request', exit_code=2, error_code='AISC_ERR_USAGE') from None
    return extensions_github_auth(args.runtime_id, args.extensions_command, args.workspace, request)


def _group_specs(raw: str) -> list[str]:
    try:
        specs = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CliError(
            message=f"invalid extensions specs JSON: {exc}",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        ) from exc
    if not isinstance(specs, list):
        raise CliError(
            message="extensions specs must be a JSON string array",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        )
    return specs


def cmd_extensions_list(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_list

    runtime_id, workspace = _runtime(args)
    return extensions_list(runtime_id, args.kind, workspace, None)


def cmd_extensions_toggle(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_toggle

    runtime_id, workspace = _runtime(args)
    return extensions_toggle(
        runtime_id, args.kind, args.id, args.agent, args.enable,
        workspace, None,
    )


def cmd_extensions_delete(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_delete

    runtime_id, workspace = _runtime(args)
    return extensions_delete(runtime_id, args.kind, args.id, workspace, None)


def cmd_extensions_sync_management(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_sync_management

    runtime_id, workspace = _runtime(args)
    return extensions_sync_management(
        runtime_id, workspace, None, item_id=getattr(args, "id", None),
    )


def cmd_extensions_skill_install(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_skill_install

    runtime_id, workspace = _runtime(args)
    return extensions_skill_install(runtime_id, args.spec, workspace, None)


def cmd_extensions_skill_install_group(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_skill_install_group

    runtime_id, workspace = _runtime(args)
    specs = _group_specs(args.specs)
    return extensions_skill_install_group(runtime_id, specs, workspace, None)


def cmd_extensions_skill_update(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_skill_update

    runtime_id, workspace = _runtime(args)
    return extensions_skill_update(runtime_id, args.spec, workspace, None)


def cmd_extensions_skill_update_group(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_skill_update_group

    runtime_id, workspace = _runtime(args)
    specs = _group_specs(args.specs)
    return extensions_skill_update_group(runtime_id, specs, workspace, None)


def cmd_extensions_mcp_add(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_mcp_add

    runtime_id, workspace = _runtime(args)
    raw = sys.stdin.read().strip()
    if not raw:
        raise CliError(message="MCP config JSON required on stdin",
                       exit_code=2, error_code="AISC_ERR_USAGE")
    try:
        config = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CliError(message=f"invalid MCP config JSON: {exc}",
                       exit_code=2, error_code="AISC_ERR_USAGE") from exc
    return extensions_mcp_add(runtime_id, config, args.apps, workspace, None)


def cmd_extensions_plugin_install(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_plugin_install

    runtime_id, workspace = _runtime(args)
    return extensions_plugin_install(runtime_id, args.id, workspace, None)


def cmd_extensions_plugin_uninstall(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_plugin_uninstall

    runtime_id, workspace = _runtime(args)
    return extensions_plugin_uninstall(runtime_id, args.id, workspace, None)


def cmd_extensions_plugin_update(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_plugin_update

    runtime_id, workspace = _runtime(args)
    return extensions_plugin_update(runtime_id, args.id, workspace, None)


def print_extensions_text(data: Dict[str, Any]) -> None:
    items = data.get("items")
    if data.get("op") == "updates-check" and isinstance(items, list):
        print("kind\tid\tstatus\tcurrent\tlatest\tupdate\treason")
        for item in items:
            print(
                f"{item.get('kind', '')}\t{item.get('id', '')}\t"
                f"{item.get('status', '')}\t{item.get('current_version', '')}\t"
                f"{item.get('latest_version', '')}\t"
                f"{'YES' if item.get('update_available') else 'NO'}\t"
                f"{item.get('reason', '')}"
            )
        return
    if data.get("kind") == "skills" and isinstance(items, list) and items and \
            "total" in data and "spec" in items[0]:
        print(f"{data.get('completed', 0)}/{data.get('total', len(items))}")
        for item in items:
            error = str(item.get("error") or "").strip()
            suffix = f" | {error}" if error else ""
            print(f"{item.get('spec', '')}\t{item.get('status', '')}{suffix}")
        return
    if items is None:
        print(json.dumps(data, ensure_ascii=False))
        return
    kind = data.get("kind", "")
    for item in items:
        if kind == "skills":
            flags = ("claude" if item.get("enabled_claude") else "-") + \
                    ("/" if item.get("enabled_codex") else "")
            print(f"{item.get('name', '')}\t{flags}\t{item.get('repo', '')}\t{item.get('description', '')[:60]}")
        elif kind == "mcp":
            flags = ("claude" if item.get("enabled_claude") else "-") + \
                    ("/" if item.get("enabled_codex") else "")
            target = item.get("url") or item.get("command") or ""
            print(f"{item.get('id', '')}\t{item.get('name', '')}\t{item.get('transport', '')}\t{flags}\t{target}")
        else:
            print(f"{item.get('id', '')}\t{item.get('version', '')}\t{item.get('scope', '')}\t{item.get('last_updated', '')}")
    cache = data.get("cache")
    if isinstance(cache, dict):
        status = "cached" if cache.get("cached") else str(cache.get("source") or "remote")
        details = [f"cache={status}"]
        if cache.get("fetched_at"):
            details.append(f"fetched_at={cache.get('fetched_at')}")
        if cache.get("error"):
            details.append(str(cache["error"]))
        print(" · ".join(details))


def cmd_extensions_updates_check(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "updates-check", workspace, None)


def cmd_extensions_skill_describe(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "skill-describe", workspace, None,
                               item_id=args.id)


def cmd_extensions_skill_search(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "skill-search", workspace, None,
                               query=args.query)


def cmd_extensions_deeplink(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "deeplink", workspace, None,
                               url=args.url)


def cmd_extensions_skill_repo_add(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "skill-repo-add", workspace, None,
                               item_id=args.id)


def cmd_extensions_skill_repos_list(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "skill-repos-list", workspace, None)


def cmd_extensions_skill_repo_remove(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "skill-repo-remove", workspace, None,
                               item_id=args.id)


def cmd_extensions_plugin_market_list(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "plugin-market-list", workspace, None)


def cmd_extensions_plugin_market_add(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "plugin-market-add", workspace, None,
                               item_id=args.id)


def cmd_extensions_plugin_market_remove(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "plugin-market-remove", workspace, None,
                               item_id=args.id)


def cmd_extensions_plugin_search(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "plugin-search", workspace, None,
                               query=args.query)


def cmd_extensions_mcp_search(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "mcp-search", workspace, None,
                               query=args.query)


def cmd_extensions_mcp_market_install(args: argparse.Namespace) -> Dict[str, Any]:
    from aisc.application.extensions import extensions_call_raw

    runtime_id, workspace = _runtime(args)
    return extensions_call_raw(runtime_id, "mcp-market-install", workspace, None,
                               item_id=args.id)
