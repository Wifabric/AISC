"""D-223 single-use Workbench owner. Never share a reader with PTY or pooled Serve."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys

from aisc import __version__
from aisc.adapters.docker_ import RealDockerExecutor
from aisc.application.runtime import HostRuntimeAuthority, validate_uuid_v4
from aisc.cli.output import build_envelope
from aisc.cli.commands.serve import SERVE_PROTOCOL
from aisc.domain.models import CliError, WORKBENCH_CAPABILITIES


def _read(source):
    raw = source.readline(65537)
    if len(raw) > 65536 or not raw.endswith(b"\n"):
        raise ValueError
    frame = json.loads(raw)
    if not isinstance(frame, dict):
        raise ValueError
    return frame


def serve_owner(source, sink, *, executor=None):
    previous = sys.stdin
    try:
        # Anything below the command boundary sees EOF, never a grant.
        sys.stdin = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            bind = _read(source)
            rid = bind.get("id")
            if (not isinstance(rid, str) or not validate_uuid_v4(rid)
                    or bind != {"id": rid, "type": "bind", "serve_protocol": SERVE_PROTOCOL}):
                return 2

            def send(kind, **fields):
                sink.write((json.dumps(dict(type=kind, id=rid, **fields)) + "\n").encode("ascii"))
                sink.flush()

            send("ready", serve_protocol=SERVE_PROTOCOL, cli_version=__version__,
                 capabilities={**WORKBENCH_CAPABILITIES, "hostProxyForwarding": "aisc.host-proxy-forwarding/v1"})
            request = _read(source)
            if request.get("id") != rid or set(request) != {"id", "op", "args"}:
                return 2
            engine = executor or RealDockerExecutor()

            def confirmation(kind):
                return _read(source) == {"type": kind, "id": rid}

            def authorize(identity):
                forwarder = "/usr/local/bin/aisc-workspace-forward"
                support = engine.run_captured(
                    ["exec", identity["container_id"], forwarder, "supports-control"], timeout=8)
                control = "aisc.host-tools/v1" if (
                    support.exit_code == 0 and support.stdout.strip() == "aisc.host-tools/v1"
                ) else None
                send("authorize", identity=identity, control=control)
                grant = _read(source)
                if ("host_tools" in grant and not control):
                    return False
                if (grant.get("runtime_id") != identity["runtime_id"]
                        or grant.get("workspace_key") != identity["workspace_key"]):
                    return False
                result = engine.run_captured(
                    ["exec", "-i", identity["container_id"], forwarder, "authorize"],
                    input_text=json.dumps(grant) + "\n", timeout=30,
                )
                return result.exit_code == 0

            def revoke(identity):
                send("revoke", identity=identity)
                return confirmation("revoked")

            def before_commit():
                send("prepared")
                return confirmation("commit")

            owner = HostRuntimeAuthority(authorize, revoke, before_commit)
            try:
                data, code, errors = _operation(request["op"], request["args"], owner, engine)
            except CliError as exc:
                data, code = None, exc.exit_code
                errors = [{"code": exc.error_code, "message": "Workspace operation was refused."}]
            send("result", ok=True, envelope=build_envelope(
                "runtime", code, __version__, data, errors, run_id=rid,
            ))
            return 0
    except (Exception, SystemExit):
        # Private protocol errors must not reflect request text or credentials.
        return 2
    finally:
        sys.stdin = previous


def _verify_lifecycle_target(workspace, rid, engine):
    """Bind bare commands to this child's current local Workbench registry."""
    from aisc.adapters.container_registry import find_by_runtime_id
    from aisc.application.data_root import workspace_state_dir
    from aisc.application.runtime import _local_docker, container_name_for, workspace_key_for

    found = find_by_runtime_id(workspace_state_dir(workspace), rid)
    if not found or not _local_docker(engine):
        raise ValueError
    name, meta = found
    if (name != container_name_for(rid) or meta.get("owner") != "workbench"
            or meta.get("network") != "host_proxy" or meta.get("machine")
            or Path(meta["workspace"]).resolve() != workspace
            or meta.get("workspace_key") != workspace_key_for(str(workspace))):
        raise ValueError


def _operation(op, args, owner, engine):
    from aisc.cli.main import _build_parser, _cmd_runtime

    from aisc.application.data_root import workspace_state_dir
    from aisc.application.runtime import (
        discover_host_runtimes, reauthorize_host_runtime, resolve_mount_docker_sock, workspace_key_for,
    )

    if op == "discover" and args == {}:
        candidates = discover_host_runtimes(engine, mount_docker_sock=None, include_workspace=True)
        return [{"workspace": item.pop("workspace"), "identity": item} for item in candidates], 0, []
    if op == "renew" and set(args) == {"workspace", "identity"}:
        workspace = Path(args["workspace"]).resolve()
        identity = args["identity"]
        if (workspace_key_for(str(workspace)) != identity["workspace_key"]
                or not reauthorize_host_runtime(identity, engine, workspace_state_dir(workspace),
                                                owner, mount_docker_sock=resolve_mount_docker_sock(workspace))):
            raise ValueError
        return {"renewed": True}, 0, []

    if op != "cli" or set(args) != {"argv"}:
        raise ValueError
    argv = args["argv"]
    if (not isinstance(argv, list) or not all(isinstance(v, str) for v in argv)
            or len(argv) < 2 or argv[0] != "runtime"
            or argv[1] not in {"preflight", "start", "restart", "stop", "remove"}):
        raise ValueError
    parsed = _build_parser().parse_args(argv)
    if (getattr(parsed, "host_mcp_url", None) is not None
            or getattr(parsed, "machine", None) or not parsed.workspace
            or not Path(parsed.workspace).is_absolute()
            or Path(parsed.workspace).anchor.startswith('\\\\')
            or not validate_uuid_v4(parsed.runtime_id)
            or getattr(parsed, "network", "host_proxy") != "host_proxy"):
        raise ValueError
    if parsed.runtime_command in {"stop", "remove", "restart"}:
        _verify_lifecycle_target(Path(parsed.workspace).resolve(), parsed.runtime_id, engine)
    return _cmd_runtime(parsed, "json", _owner=owner, _executor=engine)
