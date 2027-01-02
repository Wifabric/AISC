"""``aisc network subscription`` command layer (IDEA-2, 2b).

Thin wrappers over ``aisc.application.network_subscription``. The
subscription URL is a credential: it rides stdin (``import`` reads one URL
line; ``import-file`` reads the full subscription content), never argv.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

from aisc.domain.models import CliError


def cmd_proxy_nodes(args: Any) -> Dict[str, Any]:
    from aisc.adapters.docker_ import RealDockerExecutor
    from aisc.application.data_root import workspace_state_dir
    from aisc.application.runtime import resolve_running_container

    executor = RealDockerExecutor()
    workspace = Path(args.workspace).resolve()
    registry = workspace_state_dir(workspace)
    container = resolve_running_container(args.runtime_id, executor, registry, proxy_workspace=workspace)
    result = executor.run_captured(["exec", container, "aisc-proxy-nodes", args.action, args.group, args.node,
                                    args.value], timeout=20)
    if result.exit_code:
        # Inspect the running container, including older images whose helper
        # returns the same status for every failure. No subscription data leaves it.
        probe = executor.run_captured(["exec", container, "sh", "-c",
            "command -v aisc-proxy-nodes >/dev/null || exit 10; "
            "test -f /etc/mihomo/config.yaml || exit 11; "
            "test -S /run/aisc-mihomo/control.sock || exit 12; "
            "curl -fsS --max-time 3 --noproxy '*' --unix-socket /run/aisc-mihomo/control.sock "
            "http://localhost/version >/dev/null 2>&1 || exit 12"], timeout=5)
        code, message = {
            10: ("AISC_ERR_PROXY_IMAGE", "Rebuild the workspace image with the current AISC resources."),
            11: ("AISC_ERR_PROXY_CONFIG", "Reopen the workspace in proxy mode to apply the subscription."),
            12: ("AISC_ERR_PROXY_SOCKET", "The proxy control socket is not ready. Retry after startup or check the proxy log."),
        }.get(probe.exit_code, ("AISC_ERR_NETWORK_PROXY_CONTROL",
                               "Could not query the running proxy. Refresh the node list and retry."))
        raise CliError(message=message, exit_code=1, error_code=code)
    return json.loads(result.stdout)


def _read_stdin_text(*, what: str) -> str:
    raw = sys.stdin.read()
    if not raw.strip():
        raise CliError(
            message=f"{what} on stdin is required (secrets never ride argv)",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        )
    return raw


def cmd_network_subscription_import(args: Any) -> Dict[str, Any]:
    from aisc.application.network_subscription import import_subscription

    url = _read_stdin_text(what="a subscription URL").strip()
    return import_subscription(url)


def cmd_network_subscription_import_file(args: Any) -> Dict[str, Any]:
    from aisc.application.network_subscription import import_subscription_content

    content = sys.stdin.buffer.read()
    return import_subscription_content(content)


def cmd_network_subscription_store_downloaded(args: Any) -> Dict[str, Any]:
    """挂账①: stdin carries a JSON document {url, content_b64, userinfo} —
    the body of a Rust-side (reqwest) download. b64 keeps the payload
    byte-exact through the text stdin channel."""
    import base64
    import json

    from aisc.application.network_subscription import store_downloaded

    raw = sys.stdin.read()
    try:
        request = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        raise CliError(
            message=f"store-downloaded request is not valid JSON: {exc}",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        ) from exc
    if not isinstance(request, dict):
        raise CliError(
            message="store-downloaded request must be a JSON object",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        )
    b64 = str(request.get("content_b64") or "")
    try:
        content = base64.b64decode(b64, validate=True) if b64 else b""
    except Exception as exc:
        raise CliError(
            message=f"content_b64 is not valid base64: {exc}",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        ) from exc
    url = request.get("url")
    userinfo = request.get("userinfo")
    return store_downloaded(
        str(url) if isinstance(url, str) and url else None,
        content,
        str(userinfo) if isinstance(userinfo, str) else "",
    )


def cmd_network_subscription_refresh(args: Any) -> Dict[str, Any]:
    from aisc.application.network_subscription import refresh_subscription

    return refresh_subscription()


def cmd_network_subscription_show(args: Any) -> Dict[str, Any]:
    from aisc.application.network_subscription import show_subscription

    return show_subscription()


def cmd_network_subscription_clear(args: Any) -> Dict[str, Any]:
    from aisc.application.network_subscription import clear_subscription

    if not getattr(args, "confirm", False):
        raise CliError(
            message="clear requires --confirm",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        )
    return clear_subscription()


def print_network_subscription_text(data: Dict[str, Any]) -> None:
    """Human-readable output (secret-free: masked URL only)."""
    if not isinstance(data, dict):
        return
    if not data.get("configured"):
        print("No subscription configured.")
        print("Import one:  aisc network subscription import   (URL on stdin)")
        print("       or:    aisc network subscription import-file (content on stdin)")
        return
    print(f"Source:      {data.get('source') or 'manual'}")
    print(f"URL:         {data.get('url_masked') or '(manually imported)'}")
    print(f"Updated:     {data.get('fetched_at') or '(unknown)'}")
    print(f"Config:      {data.get('config_path') or ''} ({data.get('config_sha256') or '?'})")
    userinfo = data.get("userinfo")
    if isinstance(userinfo, dict) and userinfo:
        total = userinfo.get("total")
        used = userinfo.get("upload", 0) + userinfo.get("download", 0)
        if total:
            pct = min(100.0, used * 100.0 / total)
            print(f"Usage:       {used} / {total} bytes ({pct:.1f}%)")
        else:
            print(f"Usage:       {used} bytes (unlimited plan)")
        if "expire" in userinfo:
            print(f"Expires:     epoch {userinfo['expire']}")
    else:
        print("Usage:       (subscription provided no usage header)")
