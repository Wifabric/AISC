"""Main CLI entry point — argument parsing, command dispatch, output formatting.

``aisc version``, ``aisc doctor``, ``aisc build``, and ``aisc run`` commands.
``python -m aisc`` and console_script ``aisc`` are both supported.

All docker operations are injected through a ``DockerExecutor``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from aisc import __version__
from aisc.cli.output import (
    JsonlEmitter,
    build_envelope,
    build_error,
    emit_json,
    emit_json_usage_error,
    print_doctor_text,
)
from aisc.domain.models import CheckStatus, CliError, DoctorReport, VersionInfo
from aisc.domain.models import SessionAgent
from aisc.domain.models import RuntimeErrorCode
from aisc.domain.artifacts import ArtifactAction, ArtifactKind, ArtifactOpenWith


# ---------------------------------------------------------------------------
# Custom argument parser — JSON-aware error handling
# ---------------------------------------------------------------------------

class _AiscArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that respects ``--format json`` when reporting errors."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)
        self._aisc_format: Optional[str] = None
        self._aisc_command: str = "aisc"

    def error(self, message: str) -> None:  # type: ignore[override]
        if self._aisc_format == "json":
            emit_json_usage_error(
                command=self._aisc_command or "aisc",
                version=__version__,
                message=message,
            )
            sys.exit(2)
        else:
            super().error(message)


# ---------------------------------------------------------------------------
# Parser setup
# ---------------------------------------------------------------------------

def _add_global_args(p: argparse.ArgumentParser, *, is_subparser: bool = False) -> None:
    """Add global options."""
    default_val = argparse.SUPPRESS if is_subparser else "text"
    p.add_argument(
        "--format",
        choices=["text", "json"],
        default=default_val,
        help="Output format (default: text)",
    )
    p.add_argument(
        "--no-color",
        action="store_true",
        default=argparse.SUPPRESS if is_subparser else False,
        help="Disable ANSI color output",
    )
    p.add_argument(
        "--aisc-root",
        type=str,
        default=argparse.SUPPRESS if is_subparser else None,
        help="Path to AISC repository root",
    )
    p.add_argument(
        "--events",
        action="store_true",
        default=argparse.SUPPRESS if is_subparser else False,
        help="Enable JSONL event stream output (build/run commands)",
    )


def _build_parser() -> _AiscArgumentParser:
    """Build the top-level argument parser."""
    parser = _AiscArgumentParser(
        prog="aisc",
        description="AISC CLI — Super Claude workstation management",
    )
    _add_global_args(parser)

    sub = parser.add_subparsers(dest="command", title="commands")

    # --- version ---
    vp = sub.add_parser("version", help="Show version information", allow_abbrev=False)
    _add_global_args(vp, is_subparser=True)

    # --- doctor ---
    dp = sub.add_parser("doctor", help="Run environment diagnostics", allow_abbrev=False)
    _add_global_args(dp, is_subparser=True)

    # --- serve (2.1.10 R1): long-lived remote channel on stdio ---
    svp = sub.add_parser(
        "serve",
        help="Serve remote callers: newline-delimited JSON frames on stdio",
        allow_abbrev=False,
    )
    svp.add_argument(
        "--stdio",
        action="store_true",
        help="speak the frame protocol on stdin/stdout (the only transport in this version)",
    )
    _add_global_args(svp, is_subparser=True)

    # --- build ---
    bp = sub.add_parser("build", help="Build Docker image", allow_abbrev=False)
    _add_global_args(bp, is_subparser=True)
    bp.add_argument("--tag", "-t", type=str, default="super-claude:latest",
                    help="Image tag (default: super-claude:latest)")
    bp.add_argument("--no-cache", action="store_true", default=False,
                    help="Disable Docker build cache")
    bp.add_argument("--pull", action="store_true", default=False,
                    help="Always pull the base image")
    bp.add_argument("--dry-run", action="store_true", default=False,
                    help="Plan the build without executing")
    # Stage 8b (CS-01/CS-02): cc-switch release resolution. `latest` resolves
    # the newest stable upstream release live (fail closed, never a silent
    # pin); an explicit vX.Y.Z is reproducible; --cc-switch-manifest builds
    # fully offline from a previously written resolution receipt.
    bp.add_argument("--cc-switch-version", type=str, default=argparse.SUPPRESS,
                    help="cc-switch version: 'latest' (default) or vX.Y.Z "
                         "(env: CC_SWITCH_VERSION)")
    bp.add_argument("--cc-switch-channel", type=str, default=argparse.SUPPRESS,
                    choices=["stable"],
                    help="cc-switch release channel (default: stable; "
                         "env: CC_SWITCH_CHANNEL)")
    bp.add_argument("--cc-switch-manifest", type=str, default=None, metavar="PATH",
                    help="Build from a resolver manifest file (offline / "
                         "reproducible; skips the live resolve)")
    bp.add_argument("--require-pin", action="store_true", default=False,
                    help="Fail the build when the cc-switch version cannot be "
                         "resolved (default: an offline build continues WITHOUT "
                         "the pin — unverified, CN-mirror download)")

    # --- run ---
    # F2-C: run ACTIVATES a workspace (detached, then exit). Interactive
    # surfaces live on their own verbs: shell / claude / codex.
    rp = sub.add_parser("run", help="Activate a workspace (detached container)",
                        allow_abbrev=False)
    _add_global_args(rp, is_subparser=True)
    rp.add_argument("path", type=str, nargs="?", default=None,
                    help="Workspace directory to activate (e.g. ./ or /home/user/proj)")
    rp.add_argument("--resume", type=str, default=None, metavar="N|PATH",
                    help="Re-activate from history (see `aisc runs`); explicit flags win")
    rp.add_argument("--image", "-i", type=str, default="super-claude:latest",
                    help="Docker image (default: super-claude:latest)")
    rp.add_argument("--name", type=str, default="super-claude-station",
                    help="Workspace alias — also the container name prefix; "
                         "resume later by it (aisc run --resume <别名>)")
    rp.add_argument("--network", type=str, choices=["direct", "proxy"],
                    default=argparse.SUPPRESS,
                    help="Network mode: direct or proxy (default: direct)")
    rp.add_argument("--profile", type=str, choices=["proxy"],
                    default=None,
                    help="Compatibility alias for --network proxy (prefer --network proxy)")
    rp.add_argument("--dry-run", action="store_true", default=False,
                    help="Plan the activation without executing")
    rp.add_argument("--label", type=str, default="",
                    help="Container label for multi-container addressing (optional)")

    # --- F2-C: agent sugar + activation history ---
    for _agent in ("claude", "codex"):
        _ap = sub.add_parser(_agent, help=f"Open {_agent} in the active workspace",
                             allow_abbrev=False)
        _add_global_args(_ap, is_subparser=True)
        _ap.add_argument("--workspace", type=str, default=None,
                         help="Target a registered workspace instead of the active one")
        _ap.add_argument("--name", type=str, default=None,
                         help="Container name (overrides registry discovery)")
        _ap.add_argument("rest", nargs=argparse.REMAINDER, default=[],
                         help=f"Args passed to {_agent} verbatim (use -- first: aisc {_agent} -- -c)")

    rsp = sub.add_parser("runs", help="Activation history (aisc run records)",
                         allow_abbrev=False)
    _add_global_args(rsp, is_subparser=True)

    wsp = sub.add_parser("workspaces", help="Manage running CLI workspaces",
                         allow_abbrev=False)
    _add_global_args(wsp, is_subparser=True)
    wsp.add_argument("--stop", action="store_true", default=False,
                     help="Stop & remove every RUNNING CLI-owned workspace")

    # --- config ---
    cp = sub.add_parser("config", help="Config management", allow_abbrev=False)
    _add_global_args(cp, is_subparser=True)
    csub = cp.add_subparsers(dest="config_command", title="config commands",
                              parser_class=_AiscArgumentParser)

    cv = csub.add_parser("validate", help="Validate config files", allow_abbrev=False)
    _add_global_args(cv, is_subparser=True)
    cv.add_argument("--config", type=str, default=None,
                    help="Explicit user config file path")
    cv.add_argument("--workspace", type=str, default=None,
                    help="Workspace root path")

    ce = csub.add_parser("effective", help="Show effective config", allow_abbrev=False)
    _add_global_args(ce, is_subparser=True)
    ce.add_argument("--config", type=str, default=None,
                    help="Explicit user config file path")
    ce.add_argument("--workspace", type=str, default=None,
                    help="Workspace root path")

    cshow = csub.add_parser("show", help="Alias for 'config effective' (compatibility name)",
                            allow_abbrev=False)
    _add_global_args(cshow, is_subparser=True)
    cshow.add_argument("--config", type=str, default=None,
                       help="Explicit user config file path")
    cshow.add_argument("--workspace", type=str, default=None,
                       help="Workspace root path")

    # --- profile ---
    prp = sub.add_parser("profile", help="Profile management", allow_abbrev=False)
    _add_global_args(prp, is_subparser=True)
    prsub = prp.add_subparsers(dest="profile_command", title="profile commands",
                                parser_class=_AiscArgumentParser)

    prl = prsub.add_parser("list", help="List available profiles", allow_abbrev=False)
    _add_global_args(prl, is_subparser=True)

    prs = prsub.add_parser("show", help="Show profile details", allow_abbrev=False)
    _add_global_args(prs, is_subparser=True)
    prs.add_argument("name", type=str, nargs="?", default=None,
                      help="Profile name (default: safe)")

    # --- status ---
    stp = sub.add_parser("status", help="Show container status", allow_abbrev=False)
    _add_global_args(stp, is_subparser=True)
    stp.add_argument("--name", type=str, default=None,
                     help="Container name (overrides registry discovery)")
    stp.add_argument("--label", type=str, default=None,
                     help="Target container by label")

    # --- stop ---
    spp = sub.add_parser("stop", help="Stop & remove the active workspace container",
                         allow_abbrev=False)
    _add_global_args(spp, is_subparser=True)
    spp.add_argument("--name", type=str, default=None,
                     help="Container name (overrides registry discovery)")
    spp.add_argument("--label", type=str, default=None,
                     help="Target container by label")
    spp.add_argument("--all", action="store_true", default=False,
                     help="Stop & remove EVERY CLI-owned container (Workbench runtimes untouched)")

    # --- restart ---
    rsp = sub.add_parser("restart", help="Restart the container", allow_abbrev=False)
    _add_global_args(rsp, is_subparser=True)
    rsp.add_argument("--name", type=str, default=None,
                     help="Container name (overrides registry discovery)")
    rsp.add_argument("--label", type=str, default=None,
                     help="Target container by label")

    # --- shell ---
    shp = sub.add_parser("shell", help="Open a bash shell in the container", allow_abbrev=False)
    _add_global_args(shp, is_subparser=True)
    shp.add_argument("--name", type=str, default=None,
                     help="Container name (overrides registry discovery)")
    shp.add_argument("--label", type=str, default=None,
                     help="Target container by label")
    shp.add_argument("rest", nargs=argparse.REMAINDER, default=[],
                     help="One-shot command in the container (use -- first: aisc shell -- ls -la)")

    # --- switch ---
    swp = sub.add_parser("switch", help="Switch AI provider in the container", allow_abbrev=False)
    _add_global_args(swp, is_subparser=True)
    swp.add_argument("--name", type=str, default=None,
                     help="Container name (overrides registry discovery)")
    swp.add_argument("--label", type=str, default=None,
                     help="Target container by label")
    swp.add_argument("--quick", type=str, default=None,
                     help="Provider id or alias for quick switch (e.g. deepseek)")

    # --- provider ---
    prp = sub.add_parser("provider", help="Manage AI provider configuration", allow_abbrev=False)
    _add_global_args(prp, is_subparser=True)
    prsub = prp.add_subparsers(dest="provider_command", title="provider commands",
                                parser_class=_AiscArgumentParser)

    prsk = prsub.add_parser(
        "set-key",
        help="Open the secure interactive editor for a provider",
        allow_abbrev=False,
    )
    _add_global_args(prsk, is_subparser=True)
    prsk.add_argument("provider_id", type=str,
                      help="Provider ID (e.g., deepseek, zhipu, kimi)")
    prsk.add_argument("--name", type=str, default=None,
                      help="Container name (overrides registry discovery)")
    prsk.add_argument("--label", type=str, default=None,
                      help="Target container by label")
    prsk.add_argument("--agent", type=str, default="claude",
                      help="Target agent (default: claude)")

    # provider current (Workbench S0.4): non-interactive, --format json
    prpc = prsub.add_parser(
        "current",
        help="Show the current provider status for an agent (Workbench)",
        allow_abbrev=False,
    )
    _add_global_args(prpc, is_subparser=True)
    prpc.add_argument("--runtime-id", type=str, required=True,
                      help="Runtime ID (UUID v4)")
    prpc.add_argument("--agent", type=str, required=True,
                      choices=["claude", "codex"],
                      help="Agent (claude|codex)")
    prpc.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")

    # --- extensions (v2.1.16 b5: skills/MCP/plugins data plane, aisc.extensions/v1) ---
    extp = sub.add_parser(
        "extensions", help="Manage skills, MCP servers and Claude plugins",
        allow_abbrev=False,
    )
    _add_global_args(extp, is_subparser=True)
    extsub = extp.add_subparsers(dest="extensions_command", title="extensions commands",
                                 parser_class=_AiscArgumentParser)

    def _extensions_common(p):
        _add_global_args(p, is_subparser=True)
        p.add_argument("--runtime-id", type=str, required=True,
                       help="Runtime ID (UUID v4)")
        p.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    extl = extsub.add_parser("list", help="List items (secret-free snapshot)",
                             allow_abbrev=False)
    _extensions_common(extl)
    extl.add_argument("--kind", required=True, choices=["skills", "mcp", "plugins"])

    for module_op in ("module-plan", "module-step", "module-status"):
        module_parser = extsub.add_parser(module_op, help="Durable module operation (request JSON on stdin)", allow_abbrev=False)
        _extensions_common(module_parser)

    for auth_op in ('github-auth-status', 'github-auth-save', 'github-auth-check'):
        _extensions_common(extsub.add_parser(auth_op, help='GitHub MCP authentication (JSON on stdin)', allow_abbrev=False))

    extt = extsub.add_parser("toggle", help="Enable/disable a skill or MCP server",
                             allow_abbrev=False)
    _extensions_common(extt)
    extt.add_argument("--kind", required=True, choices=["skills", "mcp"])
    extt.add_argument("--id", required=True)
    extt.add_argument("--agent", required=True, choices=["claude", "codex"])
    extt.add_argument("--enable", dest="enable", action="store_true", default=True)
    extt.add_argument("--disable", dest="enable", action="store_false")

    extd = extsub.add_parser("delete", help="Uninstall/delete an item",
                             allow_abbrev=False)
    _extensions_common(extd)
    extd.add_argument("--kind", required=True, choices=["skills", "mcp", "plugins"])
    extd.add_argument("--id", required=True)

    extsm = extsub.add_parser("sync-management",
                              help="Reconcile the cc-switch management folder into Claude/Codex",
                              allow_abbrev=False)
    _extensions_common(extsm)
    extsm.add_argument("--id", default=None,
                       help="Only reconcile this skill folder (default: all)")

    extsi = extsub.add_parser("skill-install",
                              help="Install a skill (owner/name:directory)",
                              allow_abbrev=False)
    _extensions_common(extsi)
    extsi.add_argument("--spec", required=True)

    extsig = extsub.add_parser("skill-install-group",
                               help="Install a skill group with preflight and itemized results",
                               allow_abbrev=False)
    _extensions_common(extsig)
    extsig.add_argument("--specs", required=True,
                        help="JSON array of owner/name:directory specs")

    extma = extsub.add_parser("mcp-add",
                              help="Add MCP servers (config JSON on stdin)",
                              allow_abbrev=False)
    _extensions_common(extma)
    extma.add_argument("--apps", default="claude,codex",
                       help="Comma-separated agent list (claude,codex)")

    extpi = extsub.add_parser("plugin-install",
                              help="Install a Claude plugin (name@marketplace)",
                              allow_abbrev=False)
    _extensions_common(extpi)
    extpi.add_argument("--id", required=True)
    extpi.add_argument("--kind", choices=["skills", "mcp", "plugins"])

    extpu = extsub.add_parser("plugin-uninstall",
                              help="Uninstall a Claude plugin",
                              allow_abbrev=False)
    _extensions_common(extpu)
    extpu.add_argument("--id", required=True)
    extpu.add_argument("--kind", choices=["skills", "mcp", "plugins"])

    extup = extsub.add_parser("plugin-update",
                              help="Update a Claude plugin",
                              allow_abbrev=False)
    _extensions_common(extup)
    extup.add_argument("--id", required=True)
    extup.add_argument("--kind", choices=["skills", "mcp", "plugins"])

    extss = extsub.add_parser("skill-search",
                              help="Search the public skills.sh marketplace",
                              allow_abbrev=False)
    _extensions_common(extss)
    extss.add_argument("--query", required=True)

    extsd = extsub.add_parser("skill-describe", help="Read upstream skill description", allow_abbrev=False)
    _extensions_common(extsd)
    extsd.add_argument("--id", required=True)

    extsu = extsub.add_parser("skill-update",
                              help="Update a skill while preserving enable/disable choices",
                              allow_abbrev=False)
    _extensions_common(extsu)
    extsu.add_argument("--spec", required=True)

    extsug = extsub.add_parser("skill-update-group",
                               help="Update a skill group while preserving enable choices",
                               allow_abbrev=False)
    _extensions_common(extsug)
    extsug.add_argument("--specs", required=True,
                        help="JSON array of owner/name:directory specs")

    extuc = extsub.add_parser("updates-check",
                              help="Check extension updates with reliable version metadata",
                              allow_abbrev=False)
    _extensions_common(extuc)

    extdl = extsub.add_parser("deeplink",
                              help="Import a resource from a ccswitch:// link",
                              allow_abbrev=False)
    _extensions_common(extdl)
    extdl.add_argument("--url", required=True)

    extsr = extsub.add_parser("skill-repo-add",
                              help="Add a skill repository (URL or owner/name[@branch])",
                              allow_abbrev=False)
    _extensions_common(extsr)
    extsr.add_argument("--id", required=True)

    extsrl = extsub.add_parser("skill-repos-list",
                               help="List configured skill repositories",
                               allow_abbrev=False)
    _extensions_common(extsrl)

    extsrr = extsub.add_parser("skill-repo-remove",
                               help="Remove a configured skill repository",
                               allow_abbrev=False)
    _extensions_common(extsrr)
    extsrr.add_argument("--id", required=True)

    extms = extsub.add_parser("mcp-search",
                              help="Search the Smithery MCP marketplace",
                              allow_abbrev=False)
    _extensions_common(extms)
    extms.add_argument("--query", required=True)

    extmi = extsub.add_parser("mcp-market-install",
                              help="Install an MCP server from Smithery",
                              allow_abbrev=False)
    _extensions_common(extmi)
    extmi.add_argument("--id", required=True)
    extml = extsub.add_parser("plugin-market-list",
                              help="List configured Claude plugin marketplaces",
                              allow_abbrev=False)
    _extensions_common(extml)

    extps = extsub.add_parser("plugin-search",
                              help="Search configured Claude plugin marketplaces",
                              allow_abbrev=False)
    _extensions_common(extps)
    extps.add_argument("--query", required=True)

    extma = extsub.add_parser("plugin-market-add",
                              help="Add a Claude plugin marketplace (URL/GitHub repo)",
                              allow_abbrev=False)
    _extensions_common(extma)
    extma.add_argument("--id", required=True)

    extmr = extsub.add_parser("plugin-market-remove",
                              help="Remove a configured Claude plugin marketplace",
                              allow_abbrev=False)
    _extensions_common(extmr)
    extmr.add_argument("--id", required=True)

    # D-220. Old CLIs reject the unknown flag before dispatch. Do not
    # advertise it as a user option or infer it from the presence of stdin.
    for download in (extsi, extsig, extsu, extsug, extss, extsd, extms, extmi):
        download.add_argument("--managed-download", action="store_true", help=argparse.SUPPRESS)

    # --- cc-switch (Stage 8d: provider data plane, aisc.cc-switch-provider/v1) ---
    csp = sub.add_parser(
        "cc-switch", help="Manage cc-switch providers (list/add/edit/delete)",
        allow_abbrev=False,
    )
    _add_global_args(csp, is_subparser=True)
    cssub = csp.add_subparsers(dest="cc_switch_command", title="cc-switch commands",
                               parser_class=_AiscArgumentParser)

    def _cc_switch_common(p):
        _add_global_args(p, is_subparser=True)
        p.add_argument("--runtime-id", type=str, required=True,
                       help="Runtime ID (UUID v4)")
        p.add_argument("--agent", type=str, required=True,
                       choices=["claude", "codex"], help="Agent (claude|codex)")
        p.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    csl = cssub.add_parser("list", help="List providers (secret-free snapshot)",
                           allow_abbrev=False)
    _cc_switch_common(csl)
    csl.add_argument("--reveal-id", type=str, default=None, metavar="ID",
                     help="Additionally emit the FULL api_key of this provider "
                          "(edit-time explicit view, 2.1.11 P1)")

    # D-6.8 (2.1.12): the add-provider template manifest (agent-less op;
    # --agent stays required for transport uniformity and is ignored).
    cst = cssub.add_parser("templates",
                           help="Emit the add-provider template manifest",
                           allow_abbrev=False)
    _cc_switch_common(cst)
    _cc_switch_common(cssub.add_parser("routing", help="Model routing settings and request confirmations (JSON on stdin)"))
    _cc_switch_common(cssub.add_parser("new-thread", help="Create a native Codex thread with selected text (JSON on stdin)"))

    csa = cssub.add_parser("add", help="Add a provider (request JSON on stdin)",
                           allow_abbrev=False)
    _cc_switch_common(csa)
    # KI-7①: default None, NOT "simple" — the Workbench never passes --mode,
    # and a truthy argparse default unconditionally clobbered the stdin
    # document's "mode":"custom" (observed as "unknown preset provider").
    csa.add_argument("--mode", choices=["simple", "custom"], default=None,
                     help="simple = preset provider + api key; custom = full "
                          "fields (the stdin request's mode wins unless set)")
    csa.add_argument("--provider", type=str, default=None,
                     help="Preset provider id (simple mode, e.g. deepseek)")
    csa.add_argument("--id", dest="new_id", type=str, default=None,
                     help="Provider id to create (default: preset id / name slug)")

    cse = cssub.add_parser("edit", help="Edit a provider (patch JSON on stdin)",
                           allow_abbrev=False)
    _cc_switch_common(cse)
    cse.add_argument("provider_id", type=str, help="Provider ID to edit")

    css = cssub.add_parser("switch", help="Activate a provider (make it current)",
                           allow_abbrev=False)
    _cc_switch_common(css)
    css.add_argument("provider_id", type=str, help="Provider ID to activate")

    csd = cssub.add_parser("delete", help="Delete a provider", allow_abbrev=False)
    _cc_switch_common(csd)
    csd.add_argument("provider_id", type=str, help="Provider ID to delete")
    csd.add_argument("--confirm", action="store_true", default=False,
                     help="Required confirmation flag")

    # IDEA-5 (5c): remote model list for the mapping dropdown.
    csf = cssub.add_parser("fetch-models",
                           help="Fetch the remote model list for a provider",
                           allow_abbrev=False)
    _cc_switch_common(csf)
    csf.add_argument("provider_id", type=str, nargs="?", default="",
                    help="Provider ID to query (empty = add-mode inline probe; "
                         "the stdin document then carries base_url)")

    # --- network (IDEA-2: mihomo subscription data plane) ---
    nwp = sub.add_parser(
        "network", help="Network management (mihomo subscription for container TUN)",
        allow_abbrev=False,
    )
    _add_global_args(nwp, is_subparser=True)
    nwsub = nwp.add_subparsers(dest="network_command", title="network commands",
                               parser_class=_AiscArgumentParser, required=True)

    nodes = nwsub.add_parser("nodes", help="List, select or measure live proxy nodes")
    _add_global_args(nodes, is_subparser=True)
    nodes.add_argument("action", choices=("list", "select", "delay", "delay-all", "mode", "tun", "system-proxy", "probe"))
    nodes.add_argument("--workspace", required=True)
    nodes.add_argument("--runtime-id", required=True)
    nodes.add_argument("--group", default="")
    nodes.add_argument("--node", default="")
    nodes.add_argument("--value", default="")
    nws = nwsub.add_parser(
        "subscription", help="Manage the proxy subscription (IDEA-2)",
        allow_abbrev=False,
    )
    _add_global_args(nws, is_subparser=True)
    nwssub = nws.add_subparsers(dest="subscription_command",
                                title="subscription commands",
                                parser_class=_AiscArgumentParser, required=True)

    nwi = nwssub.add_parser(
        "import", help="Import a subscription (URL on stdin — a credential, "
                       "never argv)", allow_abbrev=False)
    _add_global_args(nwi, is_subparser=True)

    nwif = nwssub.add_parser(
        "import-file", help="Import manually supplied subscription content "
                            "(full content on stdin; fallback for sources "
                            "that reject automated downloads)", allow_abbrev=False)
    _add_global_args(nwif, is_subparser=True)

    nwr = nwssub.add_parser(
        "refresh", help="Re-fetch the stored subscription URL", allow_abbrev=False)
    _add_global_args(nwr, is_subparser=True)

    # 挂账①: persistence endpoint for the Rust (reqwest) downloader.
    nwsd = nwssub.add_parser(
        "store-downloaded",
        help="Persist a Rust-side download ({url, content_b64, userinfo} JSON "
             "on stdin — the fingerprint-wall-safe transport)",
        allow_abbrev=False)
    _add_global_args(nwsd, is_subparser=True)

    nww = nwssub.add_parser(
        "show", help="Show subscription status (secret-free)", allow_abbrev=False)
    _add_global_args(nww, is_subparser=True)

    nwc = nwssub.add_parser("clear", help="Remove the stored subscription",
                            allow_abbrev=False)
    _add_global_args(nwc, is_subparser=True)
    nwc.add_argument("--confirm", action="store_true", default=False,
                     help="Required confirmation flag")

    # --- usage (IDEA-2: provider token usage aggregation) ---
    usp = sub.add_parser(
        "usage", help="Provider token usage statistics (all workspaces)",
        allow_abbrev=False,
    )
    _add_global_args(usp, is_subparser=True)
    ussub = usp.add_subparsers(dest="usage_command", title="usage commands",
                               parser_class=_AiscArgumentParser, required=True)
    uso = ussub.add_parser(
        "overview", help="Subscription status + per-provider token usage",
        allow_abbrev=False)
    _add_global_args(uso, is_subparser=True)
    uso.add_argument("--range", dest="range", type=str, default="7d",
                     choices=["today", "7d", "30d"],
                     help="Time window (default: 7d)")
    uso.add_argument("--workspace", type=str, default=None,
                     help="Limit to one workspace path (default: all)")

    # --- logs (lifecycle-logging: the shared JSONL timeline) ---
    lgp = sub.add_parser(
        "logs", help="Lifecycle event log (full-flow debugging timeline)",
        allow_abbrev=False,
    )
    _add_global_args(lgp, is_subparser=True)
    lgsub = lgp.add_subparsers(dest="logs_command", title="logs commands",
                               parser_class=_AiscArgumentParser, required=True)
    lgs = lgsub.add_parser(
        "show", help="Show recent lifecycle events (secret-free by construction)",
        allow_abbrev=False)
    _add_global_args(lgs, is_subparser=True)
    lgs.add_argument("--lines", type=int, default=200, metavar="N",
                     help="Number of recent events (default: 200; current file only)")
    lgs.add_argument("--source", choices=["app", "cli", "ui", "all"],
                     default="all",
                     help="Filter by writer (default: all)")
    lgt = lgsub.add_parser(
        "path", help="Print the log file path (for scripts and the Workbench)",
        allow_abbrev=False)
    _add_global_args(lgt, is_subparser=True)

    # --- ps ---
    psp = sub.add_parser("ps", help="List all registered containers", allow_abbrev=False)
    _add_global_args(psp, is_subparser=True)

    # --- maintenance (docker-resource-lifecycle B) ---
    mtp = sub.add_parser("maintenance", help="Installer-facing Docker lifecycle ops",
                         allow_abbrev=False)
    _add_global_args(mtp, is_subparser=True)
    mtsub = mtp.add_subparsers(dest="maintenance_command", title="maintenance commands",
                               parser_class=_AiscArgumentParser)

    cleanup = mtsub.add_parser("uninstall-data", help="Confirm selected NSIS data removal",
                               allow_abbrev=False)
    cleanup.add_argument("--docker", action="store_true")
    cleanup.add_argument("--personal", action="store_true")
    cleanup.add_argument("--toolchains", action="store_true")

    install = mtsub.add_parser("upgrade-install", help="Install a verified NSIS payload",
                               allow_abbrev=False)
    _add_global_args(install, is_subparser=True)
    for option in ("--install-dir", "--stage"):
        install.add_argument(option, type=Path, required=True)

    install.add_argument("--fresh", action="store_true", help="Refuse existing program files")
    install.add_argument("--register", nargs=3, metavar=("VERSION", "PATH_ACTION", "SIZE_KB"))

    preflight = mtsub.add_parser("upgrade-preflight", help="Check installed offline packages",
                                 allow_abbrev=False)
    _add_global_args(preflight, is_subparser=True)
    for option in ("--install-dir", "--manifest", "--report"):
        preflight.add_argument(option, type=Path, required=True)

    mts = mtsub.add_parser("docker-scan", help="Read-only ownership classification",
                           allow_abbrev=False)
    _add_global_args(mts, is_subparser=True)
    mts.add_argument("--context", choices=["first_install", "upgrade", "uninstall"],
                     default="upgrade",
                     help="Install context drives legacy-image evidence rules")
    mts.add_argument("--old-image-id", action="append", default=[],
                     help="Upgrade-captured old image ID (temporary evidence; repeatable)")

    mtc = mtsub.add_parser("docker-cleanup", help="Remove owned/legacy containers+images",
                           allow_abbrev=False)
    _add_global_args(mtc, is_subparser=True)
    mtc.add_argument("--context", choices=["first_install", "upgrade", "uninstall"],
                     default="uninstall")
    mtc.add_argument("--old-image-id", action="append", default=[])

    mtr = mtsub.add_parser("docker-rebuild", help="No-cache rebuild with old-ID handoff",
                           allow_abbrev=False)
    _add_global_args(mtr, is_subparser=True)
    mtr.add_argument("--root", required=True, help="Bundle root (contains Dockerfile)")
    mtr.add_argument("--tag", default="super-claude:latest")
    mtr.add_argument("--old-image-id", default="")
    cache_mode = mtr.add_mutually_exclusive_group()
    cache_mode.add_argument("--no-cache", dest="no_cache", action="store_true", default=True)
    cache_mode.add_argument("--use-cache", dest="no_cache", action="store_false")
    mtr.add_argument("--pull", action="store_true", default=False)
    mtr.add_argument("--guarded", action="store_true", help="Rebuild a verified image without replacing it until success")
    mtr.add_argument("--expected-image-id", default=None, help="Confirmed image ID, or empty for a missing image")

    mtrc = mtsub.add_parser("docker-rebuild-check", help="Read-only selected image rebuild precheck", allow_abbrev=False)
    _add_global_args(mtrc, is_subparser=True)
    mtrc.add_argument("--tag", required=True)
    mtrc.add_argument("--expected-image-id", default=None)

    mtrclean = mtsub.add_parser("docker-rebuild-cleanup", help="Recover one interrupted rebuild temporary tag", allow_abbrev=False)
    _add_global_args(mtrclean, is_subparser=True)
    mtrclean.add_argument("--tag", required=True)

    mtu = mtsub.add_parser("cache-usage", help="Read-only docker system df summary",
                           allow_abbrev=False)
    _add_global_args(mtu, is_subparser=True)
    mtci = mtsub.add_parser("cache-inspect",
                            help="Read-only per-item Docker resource inspection (D-2)",
                            allow_abbrev=False)
    _add_global_args(mtci, is_subparser=True)
    mtma = mtsub.add_parser("container-action",
                            help="Start/stop/remove ONE aisc-owned container (D-12)",
                            allow_abbrev=False)
    _add_global_args(mtma, is_subparser=True)
    mtma.add_argument("--name", required=True,
                      help="Container name (from maintenance docker-scan)")
    mtma.add_argument("--action", required=True, choices=["start", "stop", "rm"])
    mtmr = mtsub.add_parser("image-rm",
                            help="Remove ONE unreferenced aisc-owned image (D-12)",
                            allow_abbrev=False)
    _add_global_args(mtmr, is_subparser=True)
    mtmr.add_argument("--id", required=True,
                      help="Image ID (from maintenance docker-scan)")
    mtmt = mtsub.add_parser("image-tag",
                            help="Retag ONE aisc-owned image (D-12 rename)",
                            allow_abbrev=False)
    _add_global_args(mtmt, is_subparser=True)
    mtmt.add_argument("--id", required=True, help="Image ID")
    mtmt.add_argument("--repository", required=True, help="New repository name")
    mtmt.add_argument("--tag", required=True, help="New tag")
    mtmt.add_argument("--old-ref", help="Remove only this old tag after verifying the new tag")

    mtcc = mtsub.add_parser("cache-cleanup",
                            help="Prune builder cache + dangling images (until-filtered)",
                            allow_abbrev=False)
    _add_global_args(mtcc, is_subparser=True)
    mtcc.add_argument("--min-age-hours", type=int, default=24,
                      help="Only clear cache entries older than this (default 24)")

    # --- worklog (v2.1.13 D-12 批 1: history-worklog data layer) ---
    wlp = sub.add_parser("worklog",
                         help="Per-workspace PTY session ledger (history-worklog)",
                         allow_abbrev=False)
    _add_global_args(wlp, is_subparser=True)
    wlsub = wlp.add_subparsers(dest="worklog_command",
                               title="worklog commands",
                               parser_class=_AiscArgumentParser)

    wl_list = wlsub.add_parser("list", help="List worklogs (newest first)",
                               allow_abbrev=False)
    _add_global_args(wl_list, is_subparser=True)
    wl_list.add_argument("--workspace", type=str, default=None,
                         help="Workspace path (default: current directory)")

    wl_ren = wlsub.add_parser("rename", help="Rename a worklog", allow_abbrev=False)
    _add_global_args(wl_ren, is_subparser=True)
    wl_ren.add_argument("--workspace", type=str, default=None)
    wl_ren.add_argument("--id", required=True, help="worklog_id")
    wl_ren.add_argument("--title", required=True, help="New title")

    wl_arc = wlsub.add_parser("archive", help="Archive (or restore) a worklog",
                              allow_abbrev=False)
    _add_global_args(wl_arc, is_subparser=True)
    wl_arc.add_argument("--workspace", type=str, default=None)
    wl_arc.add_argument("--id", required=True, help="worklog_id")
    wl_arc.add_argument("--restore", action="store_true", default=False,
                        help="Restore an archived worklog to active")

    wl_del = wlsub.add_parser("delete", help="Delete a worklog entry", allow_abbrev=False)
    _add_global_args(wl_del, is_subparser=True)
    wl_del.add_argument("--workspace", type=str, default=None)
    wl_del.add_argument("--id", required=True, help="worklog_id")

    wl_rec = wlsub.add_parser("reconcile",
                              help="Attach unfiled provider sessions to the ledger",
                              allow_abbrev=False)
    _add_global_args(wl_rec, is_subparser=True)
    wl_rec.add_argument("--workspace", type=str, default=None)
    # --- topic (v2.1.16 b7: persistent topic-workshop) ---
    topicp = sub.add_parser("topic", help="Create and continue topic practice", allow_abbrev=False)
    _add_global_args(topicp, is_subparser=True)
    topicsub = topicp.add_subparsers(dest="topic_command", required=True,
                                     parser_class=_AiscArgumentParser)
    for operation in ("list", "create", "show", "prepare", "check", "activate", "deactivate", "sync", "personal-list", "personal-save", "bind-session", "session-action"):
        tp = topicsub.add_parser(operation, allow_abbrev=False)
        _add_global_args(tp, is_subparser=True)
        tp.add_argument("--workspace", required=True)
        if operation in {"personal-save", "bind-session", "session-action"}:
            tp.add_argument("--input-json", choices=("-",), required=True, help="Read form JSON from stdin")
        if operation in {"show", "prepare", "check", "activate", "bind-session", "session-action"}:
            tp.add_argument("--id", required=True)
        if operation == "create":
            tp.add_argument("--title", default="")
            tp.add_argument("--text", default="")
            tp.add_argument("--sources-json", default="[]")
            tp.add_argument("--input-json", choices=("-",), help="Read form JSON from stdin")
        if operation == "prepare":
            tp.add_argument("--action", choices=("continue", "feedback", "guide", "improve"), default="continue")
            tp.add_argument("--text", default="")
            tp.add_argument("--input-json", choices=("-",), help="Read form JSON from stdin")

    # --- work-record (v2.1.15 b6: Work Record / Collection) ---
    wrp = sub.add_parser("work-record",
                         help="Provider conversation Work Record collections",
                         allow_abbrev=False)
    _add_global_args(wrp, is_subparser=True)
    wrsub = wrp.add_subparsers(dest="work_record_command",
                               title="work-record commands",
                               parser_class=_AiscArgumentParser)
    wr_list = wrsub.add_parser("list", help="List work records and unfiled sessions",
                               allow_abbrev=False)
    _add_global_args(wr_list, is_subparser=True)
    wr_list.add_argument("--workspace", type=str, default=None)
    wr_create = wrsub.add_parser("create", help="Create a work record", allow_abbrev=False)
    _add_global_args(wr_create, is_subparser=True)
    wr_create.add_argument("--workspace", type=str, default=None)
    wr_create.add_argument("--title", required=True)
    wr_rename = wrsub.add_parser("rename", help="Rename a work record", allow_abbrev=False)
    _add_global_args(wr_rename, is_subparser=True)
    wr_rename.add_argument("--workspace", type=str, default=None)
    wr_rename.add_argument("--id", required=True)
    wr_rename.add_argument("--title", required=True)
    wr_act = wrsub.add_parser("activate", help="Set the active work record", allow_abbrev=False)
    _add_global_args(wr_act, is_subparser=True)
    wr_act.add_argument("--workspace", type=str, default=None)
    wr_act.add_argument("--id", required=True)
    wr_deact = wrsub.add_parser("deactivate", help="Clear the active work record",
                                allow_abbrev=False)
    _add_global_args(wr_deact, is_subparser=True)
    wr_deact.add_argument("--workspace", type=str, default=None)
    wr_arc = wrsub.add_parser("archive", help="Archive a work record", allow_abbrev=False)
    _add_global_args(wr_arc, is_subparser=True)
    wr_arc.add_argument("--workspace", type=str, default=None)
    wr_arc.add_argument("--id", required=True)
    wr_res = wrsub.add_parser("restore", help="Restore an archived work record",
                              allow_abbrev=False)
    _add_global_args(wr_res, is_subparser=True)
    wr_res.add_argument("--workspace", type=str, default=None)
    wr_res.add_argument("--id", required=True)
    wr_add = wrsub.add_parser("add", help="Add a provider conversation", allow_abbrev=False)
    _add_global_args(wr_add, is_subparser=True)
    wr_add.add_argument("--workspace", type=str, default=None)
    wr_add.add_argument("--id", required=True)
    wr_add.add_argument("--agent", required=True, choices=["claude", "codex"])
    wr_add.add_argument("--conversation-id", required=True)
    wr_add.add_argument("--runtime-id", default=None)
    wr_rem = wrsub.add_parser("remove", help="Remove a provider conversation",
                              allow_abbrev=False)
    _add_global_args(wr_rem, is_subparser=True)
    wr_rem.add_argument("--workspace", type=str, default=None)
    wr_rem.add_argument("--id", required=True)
    wr_rem.add_argument("--agent", required=True, choices=["claude", "codex"])
    wr_rem.add_argument("--conversation-id", required=True)
    wr_reorder_collections = wrsub.add_parser(
        "reorder-collections", help="Reorder work records", allow_abbrev=False)
    _add_global_args(wr_reorder_collections, is_subparser=True)
    wr_reorder_collections.add_argument("--workspace", type=str, default=None)
    wr_reorder_collections.add_argument("--ids", required=True, nargs="+")
    wr_reorder_members = wrsub.add_parser(
        "reorder-members", help="Reorder members in a work record", allow_abbrev=False)
    _add_global_args(wr_reorder_members, is_subparser=True)
    wr_reorder_members.add_argument("--workspace", type=str, default=None)
    wr_reorder_members.add_argument("--id", required=True)
    wr_reorder_members.add_argument("--member-keys", required=True, nargs="+")
    wr_reorder_unfiled = wrsub.add_parser(
        "reorder-unfiled", help="Reorder unfiled provider conversations", allow_abbrev=False)
    _add_global_args(wr_reorder_unfiled, is_subparser=True)
    wr_reorder_unfiled.add_argument("--workspace", type=str, default=None)
    wr_reorder_unfiled.add_argument("--member-keys", required=True, nargs="+")
    wr_move = wrsub.add_parser(
        "move", help="Move a member between work record and unfiled", allow_abbrev=False)
    _add_global_args(wr_move, is_subparser=True)
    wr_move.add_argument("--workspace", type=str, default=None)
    wr_move.add_argument("--from-id", required=True)
    wr_move.add_argument("--to-id", default=None)
    wr_move.add_argument("--member-key", required=True)
    wr_move.add_argument("--destination-order", default=None, nargs="+")
    wr_del = wrsub.add_parser("delete", help="Delete a work record and member transcripts",
                              allow_abbrev=False)
    _add_global_args(wr_del, is_subparser=True)
    wr_del.add_argument("--workspace", type=str, default=None)
    wr_del.add_argument("--id", required=True)
    wr_rec = wrsub.add_parser("reconcile", help="Auto-file new provider conversations",
                              allow_abbrev=False)
    _add_global_args(wr_rec, is_subparser=True)
    wr_rec.add_argument("--workspace", type=str, default=None)

    # --- bundle (0.1.0 A3, guide 3.3.3) ---
    bp = sub.add_parser("bundle", help="Runtime bundle store (fetch from GitHub Releases)",
                        allow_abbrev=False)
    _add_global_args(bp, is_subparser=True)
    bsub = bp.add_subparsers(dest="bundle_command", title="bundle commands",
                             parser_class=_AiscArgumentParser)
    bf = bsub.add_parser("fetch", help="Download+verify+install the bundle for a version",
                         allow_abbrev=False)
    _add_global_args(bf, is_subparser=True)
    bf.add_argument("--version", default=None,
                    help="Version to fetch (default: this CLI's version; exact match)")
    bf.add_argument("--from-file", default=None,
                    help="Offline path: install from a local release archive (requires --sha256)")
    bf.add_argument("--sha256", default=None,
                    help="Expected sha256 of --from-file (same strength as the online API digest)")
    bf.add_argument("--allow-mismatch", action="store_true", default=False,
                    help="Escape hatch: install even if the manifest gate rejects this CLI")
    bl = bsub.add_parser("list", help="List installed bundles", allow_abbrev=False)
    _add_global_args(bl, is_subparser=True)
    brm = bsub.add_parser("remove", help="Remove an installed bundle (refuses the active one)",
                          allow_abbrev=False)
    _add_global_args(brm, is_subparser=True)
    brm.add_argument("version", help="Bundle version to remove")
    bpth = bsub.add_parser("path", help="Print the bundles directory", allow_abbrev=False)
    _add_global_args(bpth, is_subparser=True)

    # --- update (0.1.0 A4, D-7) ---
    up = sub.add_parser("update", help="Self-update the aisc CLI (frozen forms)",
                        allow_abbrev=False)
    _add_global_args(up, is_subparser=True)
    up.add_argument("--check", action="store_true", default=False,
                    help="Show the update plan without touching anything")
    up.add_argument("--version", default=None,
                    help="Target version (default: latest final release)")
    up.add_argument("--from-file", default=None,
                    help="Offline path: update from a local release archive (requires --sha256)")
    up.add_argument("--sha256", default=None,
                    help="Expected sha256 of --from-file")
    up.add_argument("--rebuild", action="store_true", default=False,
                    help="After replacing, run the installer-style no-cache image rebuild")
    up.add_argument("--pin-tool", action="append", default=None, metavar="KEY=VALUE",
                    help="Pin a container tool version in the data-root user layer "
                         "(repeatable; CLAUDE_CODE_VERSION / CODEX_VERSION / CC_SWITCH_VERSION); "
                         "applies at the next image build and survives updates")

    # --- runtime ---
    rtp = sub.add_parser("runtime", help="Runtime control plane (Workbench Phase 0)", allow_abbrev=False)
    _add_global_args(rtp, is_subparser=True)
    rtsub = rtp.add_subparsers(dest="runtime_command", title="runtime commands",
                                parser_class=_AiscArgumentParser)

    rtpf = rtsub.add_parser("preflight", help="Preflight checks for runtime start", allow_abbrev=False)
    _add_global_args(rtpf, is_subparser=True)
    rtpf.add_argument("--runtime-id", type=str, required=True,
                      help="Runtime ID (UUID v4, provided by Workbench)")
    rtpf.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    rtpf.add_argument("--image", type=str, default="super-claude:latest",
                      help="Docker image (default: super-claude:latest)")
    rtpf.add_argument("--network", type=str, choices=["direct", "proxy", "host_proxy"],
                      default="direct",
                      help="Network mode (default: direct)")
    rtpf.add_argument("--scope", type=str, choices=["project", "temporary"],
                      default="project",
                      help="Runtime scope (default: project)")
    rtpf.add_argument("--owner", type=str, default="workbench",
                      help="Owner identifier (default: workbench)")

    # --- runtime start ---
    rts = rtsub.add_parser("start", help="Start a Workbench runtime", allow_abbrev=False)
    _add_global_args(rts, is_subparser=True)
    rts.add_argument("--runtime-id", type=str, required=True,
                     help="Runtime ID (UUID v4, provided by Workbench)")
    rts.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    rts.add_argument("--machine", type=str, default=None,
                     help="Machine profile identity (remoteMachines name/host); omit for local")
    rts.add_argument("--image", type=str, default="super-claude:latest",
                     help="Docker image (default: super-claude:latest)")
    rts.add_argument("--network", type=str, choices=["direct", "proxy", "host_proxy"],
                     default="direct", help="Network mode (default: direct)")
    rts.add_argument("--scope", type=str, choices=["project", "temporary"],
                     default="project", help="Runtime scope (default: project)")
    rts.add_argument("--owner", type=str, default="workbench",
                     help="Owner identifier (default: workbench)")
    rts.add_argument("--proxy-config", type=str, default=None,
                     help="Host path to mihomo config.yaml to mount for --network proxy "
                          "(S0.2: proxy caps/device are set; without this, TUN runs without a config)")
    rts.add_argument("--host-mcp-url", type=str, default=None,
                     help="F2 (D-10): full host-tools MCP URL incl. token query; forwarded "
                          "into the container as AISC_HOST_MCP_URL for agent registration")
    rts.add_argument("--max-memory", type=str, default=None,
                     help="PERF P8 (D-13): container memory limit (docker --memory, e.g. 3g)")
    rts.add_argument("--max-cpus", type=float, default=None,
                     help="PERF P8 (D-13): container CPU limit (docker --cpus, e.g. 1.5)")

    # --- runtime list ---
    rtl = rtsub.add_parser("list", help="List runtimes with Docker reconciliation",
                           allow_abbrev=False)
    _add_global_args(rtl, is_subparser=True)
    rtl.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    rtl.add_argument("--machine", type=str, default=None,
                     help="Machine profile identity (remoteMachines name/host); omit for local")
    rtl.add_argument("--owner", type=str, default=None,
                     help="Filter by owner (e.g. workbench)")

    # --- runtime inspect ---
    rti = rtsub.add_parser("inspect", help="Show a single runtime", allow_abbrev=False)
    _add_global_args(rti, is_subparser=True)
    rti.add_argument("--runtime-id", type=str, required=True,
                     help="Runtime ID (UUID v4)")
    rti.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")

    # --- runtime status (PERF P1: merged inspect+services, one invocation) ---
    rtstt = rtsub.add_parser("status", help="Snapshot + services in one call (poll path)",
                             allow_abbrev=False)
    _add_global_args(rtstt, is_subparser=True)
    rtstt.add_argument("--runtime-id", type=str, required=True,
                       help="Runtime ID (UUID v4)")
    rtstt.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    # --- runtime stop ---
    rtst = rtsub.add_parser("stop", help="Stop a runtime (keep container + metadata)",
                            allow_abbrev=False)
    _add_global_args(rtst, is_subparser=True)
    rtst.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    rtst.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    rtst.add_argument("--grace", type=int, default=10,
                      help="docker stop grace period in seconds (1..600; default 10)")

    # --- runtime restart ---
    rtr = rtsub.add_parser("restart", help="Restart a runtime with original config",
                           allow_abbrev=False)
    _add_global_args(rtr, is_subparser=True)
    rtr.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    rtr.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")

    # --- runtime remove ---
    rtrm = rtsub.add_parser("remove", help="Remove a runtime (container + registry)",
                            allow_abbrev=False)
    _add_global_args(rtrm, is_subparser=True)
    rtrm.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    rtrm.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    rtrm.add_argument("--force", action="store_true", default=False,
                      help="Remove even if the runtime is running")

    # --- runtime services (svc-2, aisc.runtime-services/v1) ---
    # NOTE: the parent keeps --runtime-id/--workspace OPTIONAL and each
    # subcommand redefines them required — Python 3.14 argparse rejects
    # "services list --runtime-id X" when the parent marks the same option
    # required (the subparser's parse no longer satisfies the parent's
    # required check). The bare form is validated in _cmd_runtime dispatch.
    rtsv = rtsub.add_parser("services", help="Web service gateway info + registered services",
                            allow_abbrev=False)
    _add_global_args(rtsv, is_subparser=True)
    rtsv.add_argument("--runtime-id", type=str, default=None,
                      help="Runtime ID (UUID v4)")
    rtsv.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    rtsvsub = rtsv.add_subparsers(dest="runtime_services_command",
                                  title="runtime services commands",
                                  parser_class=_AiscArgumentParser)

    rtsvl = rtsvsub.add_parser("list", help="List registered services (default)",
                               allow_abbrev=False)
    _add_global_args(rtsvl, is_subparser=True)
    rtsvl.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    rtsvl.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")

    rtsve = rtsvsub.add_parser("expose", help="Register a service port (ops/test entry)",
                               allow_abbrev=False)
    _add_global_args(rtsve, is_subparser=True)
    rtsve.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    rtsve.add_argument("--port", type=str, required=True,
                       help="Container service port (1024..65535)")
    rtsve.add_argument("--name", type=str, default="",
                       help="Display label (safe short text)")
    rtsve.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    rtsvu = rtsvsub.add_parser("unexpose", help="Unregister a service port",
                               allow_abbrev=False)
    _add_global_args(rtsvu, is_subparser=True)
    rtsvu.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    rtsvu.add_argument("--port", type=str, required=True,
                       help="Container service port (1024..65535)")
    rtsvu.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    # --- runtime reconcile (runtime-lifecycle-ux Stage 1, 02 §3) ---
    rtrc = rtsub.add_parser("reconcile",
                            help="Classify + auto-recycle stale runtimes for a workspace",
                            allow_abbrev=False)
    _add_global_args(rtrc, is_subparser=True)
    rtrc.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    rtrc.add_argument("--instance-id", type=str, required=True,
                      help="This Workbench instance's UUID v4")
    rtrc.add_argument("--machine", type=str, default=None,
                      help="Machine profile identity (remoteMachines name/host); omit for local")
    rtrc.add_argument("--workspace-key", type=str, default=None,
                      help="Optional cross-check: expected sha256 workspace key")

    # --- runtime lease (runtime-lifecycle-ux Stage 1, 02 §2) ---
    # Same py3.14 pattern as `services`: shared options on the group are
    # optional, children re-require them; the bare form is usage-rejected
    # in dispatch.
    rtlg = rtsub.add_parser("lease", help="Workspace lease claim/heartbeat/release/inspect",
                            allow_abbrev=False)
    _add_global_args(rtlg, is_subparser=True)
    rtlg.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    rtlg.add_argument("--instance-id", type=str, default=None,
                      help="This Workbench instance's UUID v4")
    rtlg.add_argument("--machine", type=str, default=None,
                      help="Machine profile identity (remoteMachines name/host); omit for local")
    rtlgsub = rtlg.add_subparsers(dest="runtime_lease_command",
                                  title="runtime lease commands",
                                  parser_class=_AiscArgumentParser)
    for _name, _help in (
        ("claim", "Claim the workspace lease"),
        ("heartbeat", "Refresh the lease last-seen timestamp"),
        ("release", "Release the workspace lease"),
        ("inspect", "Show the current lease"),
    ):
        _p = rtlgsub.add_parser(_name, help=_help, allow_abbrev=False)
        _add_global_args(_p, is_subparser=True)
        _req = _name in ("claim", "heartbeat", "release")
        _p.add_argument("--workspace", type=str, default=None,
                        help="Workspace path (default: current directory)")
        _p.add_argument("--instance-id", type=str, required=_req,
                        help="This Workbench instance's UUID v4")
        _p.add_argument("--machine", type=str, default=None,
                        help="Machine profile identity (remoteMachines name/host); omit for local")
        _p.add_argument("--lease-id", type=str, default=None,
                        help="Lease ID (heartbeat/release match guard)")

    # --- session ---
    ssp = sub.add_parser("session", help="Session data plane (Workbench Phase 0)", allow_abbrev=False)
    _add_global_args(ssp, is_subparser=True)
    ssub = ssp.add_subparsers(dest="session_command", title="session commands",
                              parser_class=_AiscArgumentParser)

    # session open
    sso = ssub.add_parser("open", help="Open an interactive agent session", allow_abbrev=False)
    _add_global_args(sso, is_subparser=True)
    sso.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    sso.add_argument("--session-id", type=str, required=True, help="Session ID (UUID v4)")
    sso.add_argument("--agent", type=str, required=True,
                     choices=list(SessionAgent.ALL),
                     help="Agent type (claude|codex|bash|cc-switch)")
    sso.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    sso.add_argument("--working-directory", help="Subdirectory relative to the workspace")
    sso.add_argument("--resume-id", type=str, default=None,
                     help="Provider conversation ID to resume (claude|codex only, v2.1.8 T4)")
    sso.add_argument("--fork-session", action="store_true",
                     help="Fork while resuming (Claude only, b8 R2)")

    # session list
    ssl = ssub.add_parser("list", help="List sessions in a runtime", allow_abbrev=False)
    _add_global_args(ssl, is_subparser=True)
    ssl.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    ssl.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")

    # session terminate
    sst = ssub.add_parser("terminate", help="Terminate a session", allow_abbrev=False)
    _add_global_args(sst, is_subparser=True)
    sst.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    sst.add_argument("--session-id", type=str, required=True, help="Session ID (UUID v4)")
    sst.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    sst.add_argument("--grace", type=float, default=5.0,
                     help="Grace period in seconds before SIGKILL (default: 5.0)")

    # --- conversation (v2.1.8 T3) ---
    cvp = sub.add_parser("conversation",
                         help="Agent conversation discovery (Workbench v2.1.8)",
                         allow_abbrev=False)
    _add_global_args(cvp, is_subparser=True)
    cvsub = cvp.add_subparsers(dest="conversation_command",
                               title="conversation commands",
                               parser_class=_AiscArgumentParser)

    # conversation list
    cvl = cvsub.add_parser("list", help="List agent history conversations in a workspace",
                           allow_abbrev=False)
    _add_global_args(cvl, is_subparser=True)
    cvl.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")

    # conversation preflight
    cvp2 = cvsub.add_parser("preflight",
                            help="Validate a conversation is resumable (captured, JSON)",
                            allow_abbrev=False)
    _add_global_args(cvp2, is_subparser=True)
    cvp2.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    cvp2.add_argument("--conversation-id", type=str, required=True,
                      help="Provider-native conversation ID (UUID)")
    # No argparse choices: an unsupported agent must surface as
    # AISC_ERR_CONVERSATION_INVALID_AGENT in the JSON envelope (design §2),
    # not as an argparse usage error.
    cvp2.add_argument("--agent", type=str, required=True,
                      help="Agent type (claude|codex)")

    # conversation delete (v2.1.8 T4 手测反馈 #4)
    cvd = cvsub.add_parser("delete", help="Delete a conversation's session file",
                           allow_abbrev=False)
    _add_global_args(cvd, is_subparser=True)
    cvd.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    cvd.add_argument("--conversation-id", type=str, required=True,
                     help="Provider-native conversation ID (UUID)")
    cvd.add_argument("--agent", type=str, required=True,
                     help="Agent type (claude|codex)")

    # conversation rename (v2.1.8 T4 手测反馈 #2): Workbench display title
    cvr = cvsub.add_parser("rename", help="Set a conversation's display title",
                           allow_abbrev=False)
    _add_global_args(cvr, is_subparser=True)
    cvr.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    cvr.add_argument("--conversation-id", type=str, required=True,
                     help="Provider-native conversation ID (UUID)")
    cvr.add_argument("--agent", type=str, required=True,
                     help="Agent type (claude|codex)")
    cvr.add_argument("--title", type=str, required=True,
                     help="New display title (sanitized, ≤80 chars)")

    # conversation read (批 2 聊天式 UI): normalized read-only message stream
    # conversation import (b17 T5): external Markdown work record → new unfiled
    # conversation. Markdown rides stdin (never argv).
    cvi = cvsub.add_parser("import", help="Import a Markdown work record as a conversation",
                           allow_abbrev=False)
    _add_global_args(cvi, is_subparser=True)
    cvi.add_argument("--workspace", type=str, default=None,
                     help="Workspace path (default: current directory)")
    cvi.add_argument("--agent", type=str, default="claude",
                     help="Agent type (claude|codex; default claude)")
    cvi.add_argument("--title", type=str, default="",
                     help="Display title (default: derived from markdown)")

    cvrd = cvsub.add_parser("read", help="Read a conversation as a normalized "
                                         "message stream (read-only)",
                            allow_abbrev=False)
    _add_global_args(cvrd, is_subparser=True)
    cvrd.add_argument("--workspace", type=str, default=None,
                      help="Workspace path (default: current directory)")
    cvrd.add_argument("--conversation-id", type=str, required=True,
                      help="Provider-native conversation ID (UUID)")
    cvrd.add_argument("--agent", type=str, required=True,
                      help="Agent type (claude|codex)")
    cvrd.add_argument("--tail", type=int, default=None,
                      help="Return only the LAST N messages (lazy paging)")
    cvrd.add_argument("--markdown", action="store_true", help="Export the complete readable transcript as Markdown")
    cvrd.add_argument("--markdown-cursor", help="Read one Markdown export page, starting with 'start'")
    cvrd.add_argument("--cursor", help="Read a bounded history page, starting with 'latest'")
    cvrd.add_argument("--before", type=int, default=None,
                      help="Return messages with ordinal < N (with --tail "
                           "for backwards paging)")

    # --- artifact (Stage 3, ART-02) ---
    arp = sub.add_parser("artifact", help="Agent Artifact fact protocol (Stage 3)",
                         allow_abbrev=False)
    _add_global_args(arp, is_subparser=True)
    arsub = arp.add_subparsers(dest="artifact_command", title="artifact commands",
                               parser_class=_AiscArgumentParser)

    arrec = arsub.add_parser("record", help="Record an agent artifact fact",
                             allow_abbrev=False)
    _add_global_args(arrec, is_subparser=True)
    # v2.1.9 T3a (R2): the Workbench injects AISC_RUNTIME_ID (docker create)
    # and AISC_TERMINAL_SESSION_ID (session wrapper) into every agent
    # process — use them as argparse defaults so agents don't need to know
    # their IDs. Flag still wins when both are present; explicit check in
    # the command layer reports a stable usage error when neither is given
    # (instead of argparse's bare "required" wall of text).
    arrec.add_argument("--runtime-id", type=str,
                       default=os.environ.get("AISC_RUNTIME_ID"),
                       help="Runtime ID (UUID v4; default: env AISC_RUNTIME_ID)")
    arrec.add_argument("--session-id", type=str,
                       default=os.environ.get("AISC_TERMINAL_SESSION_ID"),
                       help="Session ID (UUID v4; default: env AISC_TERMINAL_SESSION_ID)")
    arrec.add_argument("--agent", type=str,
                       default=os.environ.get("AISC_AGENT"),
                       required=os.environ.get("AISC_AGENT") is None,
                       choices=["claude", "codex", "bash", "cc-switch"],
                       help="Producer agent (default: env AISC_AGENT)")
    arrec.add_argument("--path", type=str, required=True,
                       help="Workspace-relative path of the artifact")
    arrec.add_argument("--action", type=str, choices=ArtifactAction.ALL, default="created",
                       help="created|modified|deleted|renamed")
    arrec.add_argument("--kind", type=str, choices=ArtifactKind.ALL, default="deliverable",
                       help="deliverable|source_change|generated_output")
    arrec.add_argument("--media-type", type=str, default=None,
                       help="media type, e.g. text/markdown")
    arrec.add_argument("--label", type=str, default="", help="Human label (<=256 chars)")
    arrec.add_argument("--open-with", type=str, choices=ArtifactOpenWith.ALL,
                       default="preview", help="preview|system|reveal|none")
    arrec.add_argument("--previous-path", type=str, default=None,
                       help="previous relative path (required for renamed)")
    arrec.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    arlist = arsub.add_parser("list", help="List artifact records", allow_abbrev=False)
    _add_global_args(arlist, is_subparser=True)
    arlist.add_argument("--workspace", type=str, default=None,
                        help="Workspace path (default: current directory)")
    arlist.add_argument("--session-id", type=str, default=None,
                        help="Filter by session id")
    arlist.add_argument("--kind", type=str, choices=ArtifactKind.ALL, default=None,
                        help="Filter by kind")

    arinsp = arsub.add_parser("inspect", help="Inspect one artifact by id",
                              allow_abbrev=False)
    _add_global_args(arinsp, is_subparser=True)
    arinsp.add_argument("--artifact-id", type=str, required=True, help="Artifact ID (UUID)")
    arinsp.add_argument("--workspace", type=str, default=None,
                        help="Workspace path (default: current directory)")

    arclear = arsub.add_parser("clear-session", help="Remove a session's registry",
                               allow_abbrev=False)
    _add_global_args(arclear, is_subparser=True)
    arclear.add_argument("--runtime-id", type=str, required=True, help="Runtime ID (UUID v4)")
    arclear.add_argument("--session-id", type=str, required=True, help="Session ID (UUID v4)")
    arclear.add_argument("--workspace", type=str, default=None,
                         help="Workspace path (default: current directory)")

    # --- data-root (Stage 7, 7d) ---
    drp = sub.add_parser("data-root", help="Data root diagnostics and legacy migration",
                         allow_abbrev=False)
    _add_global_args(drp, is_subparser=True)
    drsub = drp.add_subparsers(dest="data_root_command", title="data-root commands",
                               parser_class=_AiscArgumentParser)

    drdoc = drsub.add_parser("doctor", help="Resolve + legacy findings + manifest state",
                             allow_abbrev=False)
    _add_global_args(drdoc, is_subparser=True)
    drdoc.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")

    drmig = drsub.add_parser("migrate", help="Migrate legacy layout into the data root",
                             allow_abbrev=False)
    _add_global_args(drmig, is_subparser=True)
    drmig.add_argument("--workspace", type=str, default=None,
                       help="Workspace path (default: current directory)")
    drmig.add_argument("--dry-run", action="store_true", default=False,
                       help="Report the plan without touching anything")
    drmig.add_argument("--apply", action="store_true", default=False,
                       help="Execute the migration (default when --dry-run is absent)")
    drmig.add_argument("--quarantine-unknown", action="store_true", default=False,
                       help="Move unknown files to the migration quarantine "
                            "(explicit consent; sources kept)")

    drroll = drsub.add_parser("rollback", help="Undo one migration via its manifest",
                              allow_abbrev=False)
    _add_global_args(drroll, is_subparser=True)
    drroll.add_argument("--workspace", type=str, default=None,
                        help="Workspace path (default: current directory)")
    drroll.add_argument("manifest", nargs="?", default=None,
                        help="Manifest path (default: this workspace's manifest)")

    return parser


# ---------------------------------------------------------------------------
# JSON format / events detection from raw argv
# ---------------------------------------------------------------------------

def _detect_json_format(argv: List[str]) -> bool:
    for i, arg in enumerate(argv):
        if arg == "--format" and i + 1 < len(argv) and argv[i + 1] == "json":
            return True
        if arg == "--format=json":
            return True
    return False


def _detect_events(argv: List[str]) -> bool:
    return "--events" in argv


def _detect_command(argv: List[str]) -> Optional[str]:
    known = {"version", "doctor", "build", "run", "config", "profile",
             "status", "stop", "restart", "shell", "switch", "provider",
             "extensions", "cc-switch", "network", "usage", "logs", "ps", "runtime", "session",
             "artifact", "data-root", "maintenance", "topic"}
    for arg in argv:
        if arg in known:
            return arg
    return None


def _resolve_aisc_root_from_argv(argv: List[str]) -> Optional[str]:
    """Resolve ``--aisc-root`` from raw *argv* with last-wins semantics.

    Returns the last ``--aisc-root VALUE`` or ``--aisc-root=VALUE``,
    or ``None`` if the flag is absent.
    """
    last = None
    for i, arg in enumerate(argv):
        if arg == "--aisc-root" and i + 1 < len(argv):
            last = argv[i + 1]
        elif arg.startswith("--aisc-root="):
            last = arg.split("=", 1)[1]
    return last


# ---------------------------------------------------------------------------
# Arg post-processing: resolve last-wins --format
# ---------------------------------------------------------------------------

def _resolve_format(args: argparse.Namespace, argv: List[str]) -> str:
    last = "text"
    for i, arg in enumerate(argv):
        if arg == "--format" and i + 1 < len(argv):
            val = argv[i + 1]
            if val in ("text", "json"):
                last = val
        elif arg.startswith("--format="):
            val = arg.split("=", 1)[1]
            if val in ("text", "json"):
                last = val
    return last


# ---------------------------------------------------------------------------
# Command implementations (existing, unchanged)
# ---------------------------------------------------------------------------

def _cmd_version(args: argparse.Namespace) -> VersionInfo:
    from aisc.application.version import gather_version_info
    from aisc.application.resources import _RootSourceError
    try:
        info = gather_version_info(explicit_root=args.aisc_root, cwd=Path.cwd())
    except _RootSourceError as exc:
        raise CliError(message=str(exc), exit_code=1,
                       error_code="AISC_ERR_GENERAL") from exc
    except Exception as exc:
        raise CliError(message=str(exc), exit_code=1,
                       error_code="AISC_ERR_GENERAL") from exc
    return info


def _cmd_doctor(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], DoctorReport]:
    from aisc.application.doctor import run_doctor
    from aisc.application.resources import locate_aisc_root, _RootSourceError
    root = None
    root_error: Optional[str] = None
    try:
        root = locate_aisc_root(explicit_root=args.aisc_root)
    except _RootSourceError as exc:
        root_error = str(exc)
    except Exception as exc:
        root_error = str(exc)

    report = run_doctor(root=root, root_error=root_error)

    # Check if Docker is missing and offer to install (interactive mode only)
    docker_missing = any(
        c.name == "docker-cli"
        and c.status == CheckStatus.FAIL
        and c.message == "Docker CLI not found"
        for c in report.checks
    )

    interactive_text = (
        effective_format == "text"
        and sys.stdin.isatty()
        and sys.stdout.isatty()
    )
    if docker_missing and interactive_text:
        # Interactive mode - offer to install Docker
        from aisc.application.repair import install_docker_interactive

        print("\n" + "=" * 60)
        print("Docker is required but not installed.")
        print("=" * 60)

        success = install_docker_interactive()

        if success:
            print("\n\nRe-running diagnostics...\n")
            # Re-run doctor to check if Docker is now available
            report = run_doctor(root=root, root_error=root_error)

    data: Dict[str, Any] = {"host": report.to_dict(), "container": None}
    return data, report


def _cmd_profile(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Dispatch profile list/show."""
    from aisc.cli.commands.profile import cmd_profile_list, cmd_profile_show

    sub = getattr(args, "profile_command", None)
    if sub not in ("list", "show"):
        if effective_format == "json":
            emit_json_usage_error(
                command="profile", version=__version__,
                message="Unknown profile subcommand",
            )
        else:
            print("Error: Unknown profile subcommand", file=sys.stderr)
        sys.exit(2)

    if sub == "list":
        result = cmd_profile_list()
    else:
        # show — optional NAME defaults to "safe"
        name = getattr(args, "name", None) or "safe"
        result = cmd_profile_show(name)

    errors: List[Dict[str, Any]] = []
    if result.exit_code != 0:
        errors.append(build_error(result.error_code or "AISC_ERR_GENERAL",
                                   result.error_message))

    return result.data, result.exit_code, errors




# ---------------------------------------------------------------------------
# Build / Run command dispatch — all docker through injected executor
# ---------------------------------------------------------------------------

def _write_cc_switch_manifest(root: Path, resolved: Any) -> Optional[Path]:
    """Write the resolution receipt next to the build outputs (Stage 8b).

    Best-effort: an unwritable cache warns and builds on (the receipt also
    lives in the image labels + BuildResult). Patched in tests to avoid
    touching the real filesystem.

    Location: the shared data-root cache (NOT the aisc bundle dir — a file
    created inside the installed bundle survives the uninstaller's file list
    and trips the NSIS clean-uninstall gate; resolver artifacts belong with
    the resolver's metadata cache anyway)."""
    from aisc.application.data_root import shared_root

    manifest_path = shared_root() / "cache" / "cc-switch" / "last-resolved.json"
    try:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        from aisc.application.cc_switch_resolver import resolved_at_now

        manifest_path.write_text(
            json.dumps(resolved.to_manifest(resolved_at=resolved_at_now()), indent=2),
            encoding="utf-8",
        )
        return manifest_path
    except OSError as exc:
        sys.stderr.write(f"⚠️  could not write cc-switch manifest ({exc}); "
                         f"build continues\n")
        return None


def _cmd_build(
    args: argparse.Namespace,
    emitter: Optional[JsonlEmitter],
    effective_format: str,
) -> Tuple[Optional[Dict[str, Any]], int, List[Dict[str, Any]]]:
    """Execute ``aisc build``. Returns (data, exit_code, errors)."""
    from aisc.cli.commands.build import plan_build, run_build, BuildResult
    from aisc.application.resources import locate_aisc_root, _RootSourceError

    root = None
    try:
        root = locate_aisc_root(explicit_root=args.aisc_root)
    except _RootSourceError as exc:
        raise CliError(message=str(exc), exit_code=1,
                       error_code="AISC_ERR_GENERAL") from exc
    if root is None:
        # A3 (guide 3.3.4): the pip install form has no repo and no frozen
        # bundle — its build needs `aisc bundle fetch` first. Keep the
        # source/frozen wording intact (repo users still get their hint).
        import aisc as _aisc_pkg

        pip_form = (
            not getattr(sys, "frozen", False)
            and _aisc_pkg.__file__ is not None
            and "site-packages" in str(Path(_aisc_pkg.__file__).resolve())
        )
        if pip_form:
            raise CliError(
                message="AISC root not found: a pip/pipx install ships no build "
                        "resources. Run `aisc bundle fetch` to download this "
                        "version's bundle, or point --aisc-root at an extracted "
                        "bundle directory.",
                exit_code=1, error_code="AISC_ERR_GENERAL",
            )
        raise CliError(
            message="AISC root not found. Use --aisc-root to specify a path, "
                    "or run from within an AISC repository.",
            exit_code=1, error_code="AISC_ERR_GENERAL",
        )

    # v2.1.7 hotfix (2026-08-28 field report): failures BEFORE the event
    # stream starts (root location, cc-switch resolution — a network-blocked
    # machine fails here in seconds) used to print a bare error envelope to
    # stdout. The Workbench stream parser saw no terminal event and showed a
    # generic "AISC CLI 返回错误" with zero diagnosis. In --events mode a
    # pre-run CliError now emits a TERMINAL build.failed carrying the real
    # code + message, then re-raises for the normal exit path.
    def _emit_prerun_failure(exc: CliError) -> None:
        if emitter is None:
            return
        emitter.emit_terminal("build.failed", exc.exit_code, extra_data={
            "image_tag": getattr(args, "tag", "super-claude:latest"),
            "docker_exit_code": None,
            "error_code": exc.error_code,
            "message": exc.message,
            "phase": "prerun",
        })

    def _warn_unpinned_build(exc: ResolveError, emitter_: Optional[JsonlEmitter]) -> None:
        """S8b: announce the degraded unpinned build (fail-visible, never
        silent) — stderr for text mode, a build.warning event for the
        Workbench stream (additive event type; older frontends ignore it)."""
        warning = (
            "cc-switch 版本解析失败（网络受限）：本次构建不带解析钉版，"
            "Dockerfile 将从国内镜像源下载 cc-switch（无 sha256 校验，"
            "不保证可复现）。配好网络后重试可恢复钉版；--require-pin 可将"
            "此情况设为致命错误。原因: " + exc.message
        )
        sys.stderr.write(f"⚠️  {warning}\n")
        sys.stderr.flush()
        if emitter_ is not None:
            emitter_.emit("build.warning", data={"message": warning})


    # Run wizard if in interactive text mode and no explicit flags provided
    tag = getattr(args, "tag", "super-claude:latest")
    no_cache = getattr(args, "no_cache", False)
    pull = getattr(args, "pull", False)
    dry_run = getattr(args, "dry_run", False)

    # Check if user provided explicit build options
    tag_provided = any(arg in sys.argv for arg in ["--tag", "-t"])
    cache_provided = "--no-cache" in sys.argv
    pull_provided = "--pull" in sys.argv

    # Run wizard if: text mode + interactive + no explicit options
    if (effective_format == "text" and emitter is None and
        not dry_run and not tag_provided and not cache_provided and not pull_provided):
        from aisc.cli.commands.wizard import run_build_wizard
        try:
            tag, no_cache, pull, proxy_config = run_build_wizard(
                default_tag=tag, aisc_root=root
            )
        except KeyboardInterrupt:
            raise CliError(message="Build cancelled by user", exit_code=130,
                           error_code="AISC_ERR_CANCELLED")

    # Stage 8b: resolve the cc-switch release BEFORE planning (D8-02 — the
    # Dockerfile only consumes resolved facts, never resolves on its own).
    import platform as _platform
    from aisc.domain.cc_switch_release import (
        CC_SWITCH_ERROR_NETWORK,
        CC_SWITCH_ERROR_RATE_LIMITED,
        ResolveError,
        normalize_arch,
    )
    from aisc.application.cc_switch_resolver import CcSwitchResolver

    cs_version = getattr(args, "cc_switch_version", None) or os.environ.get("CC_SWITCH_VERSION", "latest")
    cs_channel = getattr(args, "cc_switch_channel", None) or os.environ.get("CC_SWITCH_CHANNEL", "stable")
    cs_manifest = getattr(args, "cc_switch_manifest", None)
    require_pin = bool(getattr(args, "require_pin", False)) or (
        os.environ.get("AISC_REQUIRE_PIN", "").strip().lower() not in ("", "0", "false")
    )
    try:
        cs_arch = normalize_arch(_platform.machine())
    except ResolveError:
        cs_arch = "x64"  # validated again inside the Dockerfile (arch assert)
    resolver = CcSwitchResolver()
    resolved: Any = None
    try:
        resolved = resolver.resolve(
            channel=cs_channel,
            version=cs_version,
            arch=cs_arch,
            libc="musl",
            manifest_path=Path(cs_manifest) if cs_manifest else None,
        )
    except ResolveError as exc:
        # S8b (2026-08-28 user ruling): a NETWORK-SHAPED failure degrades to
        # an UNPINNED build instead of a fatal error — the Dockerfile's
        # no-pin branch downloads cc-switch from CN mirrors (unverified,
        # explicitly warned), the same semantics docker_rebuild has had
        # since v2.1.6. Everything else (bad manifest, version not found on
        # a LIVE api, invalid channel) and --require-pin stay fail-closed.
        unpinned = (
            exc.code in (CC_SWITCH_ERROR_NETWORK, CC_SWITCH_ERROR_RATE_LIMITED)
            and not require_pin
        )
        cli_error = CliError(
            message=f"cc-switch release resolution failed: {exc.message}",
            exit_code=1, error_code=exc.code,
        )
        if not unpinned:
            _emit_prerun_failure(cli_error)
            raise cli_error from exc
        _warn_unpinned_build(exc, emitter)

    # Reproducibility receipt: always written next to the build outputs.
    manifest_path = (
        _write_cc_switch_manifest(root, resolved) if resolved is not None else None
    )

    if resolved is not None and effective_format == "text" and emitter is None:
        sys.stderr.write(
            f"cc-switch: {resolved.tag} ({resolved.asset_name}, "
            f"sha256 {resolved.asset_sha256[:12]}…, source {resolved.source})\n"
        )
        sys.stderr.flush()

    plan = plan_build(
        root=root,
        tag=tag,
        no_cache=no_cache,
        pull=pull,
        dry_run=dry_run,
        cc_switch=resolved,
    )

    # text mode → streaming (real-time build log); json/events → captured
    is_streaming = (effective_format == "text" and emitter is None)
    result = run_build(
        plan,
        emitter=emitter,
        streaming=is_streaming,
        cc_switch_summary=resolved.to_manifest() if resolved is not None else None,
        cc_switch_manifest_path=str(manifest_path) if manifest_path else "",
    )
    return result.to_dict(), 0, []


def _cmd_run(
    args: argparse.Namespace,
    emitter: Optional[JsonlEmitter],
    effective_format: str,
    aisc_root_arg: Optional[str],
) -> Tuple[Optional[Dict[str, Any]], int, List[Dict[str, Any]]]:
    """Execute ``aisc run`` — F2-C activation semantics: detached start,
    registry default pointer, history record, activation summary."""
    from aisc.cli.commands.run import plan_run, run_container
    from aisc.cli.commands import runs as cli_runs
    from aisc.application.resources import locate_aisc_root, _RootSourceError

    aisc_root = None
    try:
        aisc_root = locate_aisc_root(explicit_root=aisc_root_arg)
    except _RootSourceError as exc:
        raise CliError(message=str(exc), exit_code=1,
                       error_code="AISC_ERR_GENERAL") from exc

    # --resume: adopt the record's config; explicit flags win
    resume = getattr(args, "resume", None)
    rec = None
    if resume:
        rec = cli_runs.require_resume(resume)

    path = getattr(args, "path", None)
    if not path:
        if rec:
            path = rec["path"]
        else:
            raise CliError(
                message="aisc run needs a workspace path (e.g. `aisc run ./`) — "
                        "or --resume N|PATH from `aisc runs`",
                exit_code=2, error_code="AISC_ERR_USAGE",
            )
    ws = Path(path).expanduser()

    profile = getattr(args, "profile", None)
    network = getattr(args, "network", argparse.SUPPRESS)
    network_explicit = network is not argparse.SUPPRESS
    if network is argparse.SUPPRESS:
        network = (rec or {}).get("network", "direct") if rec else "direct"
        network_explicit = False
    if profile == "proxy":
        if network_explicit and network == "direct":
            raise CliError(
                message="--profile proxy conflicts with --network direct",
                exit_code=2, error_code="AISC_ERR_USAGE",
            )
        network = "proxy"

    image = getattr(args, "image", "super-claude:latest")
    if rec and image == "super-claude:latest" and rec.get("image"):
        image = rec["image"]
    label = getattr(args, "label", "")
    if rec and not label and rec.get("label"):
        label = rec["label"]

    raw_name = getattr(args, "name", "super-claude-station") or "super-claude-station"
    if rec and raw_name == "super-claude-station" and rec.get("alias"):
        raw_name = rec["alias"]  # resume keeps the alias-named containers
    plan = plan_run(
        image=image,
        workspace=str(ws),
        name=raw_name,
        network=network,
        dry_run=getattr(args, "dry_run", False),
        interactive=False,   # F2-C: activation is always detached (-d)
        non_interactive=False,
        label=label,
        keep_alive=True,     # F2-C: no --rm — the workspace STAYS activated
        aisc_root=aisc_root,
    )

    result = run_container(plan, emitter=emitter, capture=True,
                           aisc_root=aisc_root)

    if not plan.dry_run:
        abs_ws = str(Path(plan.workspace).resolve())
        alias = "" if raw_name == "super-claude-station" else raw_name
        if rec and not alias and rec.get("alias"):
            alias = rec["alias"]  # --resume without a fresh --name keeps it
        cli_runs.record(abs_ws, plan.image, plan.network, plan.label, alias)
        cli_runs.set_active(abs_ws)

    out = result.to_dict()
    out["workspace"] = plan.workspace
    out["commands"] = [
        "aisc claude", "aisc codex", "aisc switch", "aisc shell",
        "aisc status", "aisc stop", "aisc runs",
    ]

    if effective_format == "text" and emitter is None:
        print(f"💯 工作区已激活: {plan.workspace}")
        print(f"  容器 {plan.name}（detached） · 镜像 {plan.image} · 网络 {plan.network}")
        if out.get("replaced"):
            names = ", ".join(out["replaced"])
            print(f"  ♻ 已替换同工作区旧容器: {names}")
        if plan.web_gateway_host_port and not plan.dry_run:
            print(f"  🌐 Web 服务网关: http://p<端口>.localhost:{plan.web_gateway_host_port}/ "
                  f"（容器内: aisc-web-expose <端口>）")
        print("  进入方式: aisc claude | aisc codex | aisc switch | aisc shell")
        print("  停止: aisc stop · 历史: aisc runs")

    return out, 0, []


def _cmd_agent(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Optional[Dict[str, Any]], int, List[Dict[str, Any]]]:
    """Execute ``aisc claude`` / ``aisc codex`` (F2-C agent sugar)."""
    from aisc.cli.commands.agents import cmd_agent

    rest = [a for a in (getattr(args, "rest", None) or [])]
    if rest and rest[0] == "--":
        rest = rest[1:]

    capture = effective_format != "text"
    outcome = cmd_agent(
        str(args.command),
        rest,
        workspace=getattr(args, "workspace", None),
        name_override=getattr(args, "name", None),
        explicit_root=getattr(args, "aisc_root", None),
        capture=capture,
    )
    if capture:
        return dict(outcome), int(outcome.get("exit_code", 0) or 0), []
    # Text mode: the TTY was live; report the exit like shell does.
    return {"container": None, "agent": str(args.command), "args": rest,
            "exit_code": outcome.exit_code}, 0, []


def _cmd_runs(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Optional[Dict[str, Any]], int, List[Dict[str, Any]]]:
    """Execute ``aisc runs`` — the CLI activation history."""
    from aisc.cli.commands import runs as cli_runs

    items = cli_runs.list_runs()
    if effective_format == "text":
        if not items:
            print("暂无激活历史 — aisc run <路径> 开始")
        for i, r in enumerate(items, 1):
            alias = f"  @{r['alias']}" if r.get("alias") else ""
            print(f"  {i}. {r.get('path')}  [{r.get('image', '')} · {r.get('network', '')}]"
                  f"  {r.get('last_used_at', '')}{alias}")
        if items:
            print("恢复: aisc run --resume <别名|序号|路径>（别名最稳，序号随列表变动）")
        return None, 0, []
    return {"runs": items}, 0, []


def _cmd_workspaces(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Optional[Dict[str, Any]], int, List[Dict[str, Any]]]:
    """Execute ``aisc workspaces`` — the machine-wide management view."""
    from aisc.cli.commands.workspaces import (
        cmd_workspaces, cmd_workspaces_stop, print_workspaces_text,
    )

    if getattr(args, "stop", False):
        out = cmd_workspaces_stop()
        if effective_format == "text":
            def _short(s):
                if s.get("alias"):
                    return s["alias"]
                ws = s.get("workspace", "")
                return Path(ws).name or ws
            names = ", ".join(_short(s) for s in out["stopped"]) or "无"
            print(f"已批量停止 {len(out['stopped'])} 个运行中的工作区: {names}")
        return out, 0, []

    rows = cmd_workspaces()
    if effective_format == "text":
        print_workspaces_text(rows)
    return {"workspaces": rows}, 0, []


def _cmd_config(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Dispatch config validate/effective.  ServiceResult owns exit codes."""
    from aisc.cli.commands.config import (
        cmd_config_validate, cmd_config_effective,
    )

    sub = getattr(args, "config_command", None)
    if sub not in ("validate", "effective", "show"):
        if effective_format == "json":
            emit_json_usage_error(
                command="config", version=__version__,
                message="Unknown config subcommand",
            )
        else:
            print("Error: Unknown config subcommand", file=sys.stderr)
        sys.exit(2)

    explicit_config = getattr(args, "config", None)
    workspace = getattr(args, "workspace", None)

    if sub == "validate":
        result = cmd_config_validate(
            explicit_config=explicit_config, workspace=workspace,
        )
    else:
        # effective / show — same handler
        result = cmd_config_effective(
            explicit_config=explicit_config, workspace=workspace,
        )

    # Build errors list — exactly one top-level error on failure
    errors: List[Dict[str, Any]] = []
    if result.exit_code != 0:
        errors.append(build_error(result.error_code or "AISC_ERR_GENERAL",
                                   result.error_message))

    return result.data, result.exit_code, errors


# ---------------------------------------------------------------------------
# Container lifecycle command handlers
# ---------------------------------------------------------------------------

def _cmd_status(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc status``.  Supports --format json."""
    from aisc.cli.commands.container import cmd_status

    result = cmd_status(
        name_override=getattr(args, "name", None),
        explicit_root=getattr(args, "aisc_root", None),
        label_override=getattr(args, "label", None),
    )
    return result.to_dict(), 0, []


def _cmd_stop(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc stop`` (F2-C: stop+remove; --all sweeps CLI-owned)."""
    from aisc.cli.commands.container import cmd_stop, cmd_stop_all

    if getattr(args, "all", False):
        data = cmd_stop_all(explicit_root=getattr(args, "aisc_root", None))
        if effective_format == "text":
            names = ", ".join(s["name"] for s in data.get("stopped", [])) or "无"
            print(f"已停止并移除: {names}（跳过 Workbench 管理的 {data.get('skipped', 0)} 个）")
        return data, 0, []
    data = cmd_stop(
        name_override=getattr(args, "name", None),
        explicit_root=getattr(args, "aisc_root", None),
        label_override=getattr(args, "label", None),
    )
    return data, 0, []


def _cmd_restart(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc restart``.  Supports --format json."""
    from aisc.cli.commands.container import cmd_restart

    data = cmd_restart(
        name_override=getattr(args, "name", None),
        explicit_root=getattr(args, "aisc_root", None),
        label_override=getattr(args, "label", None),
    )
    return data, 0, []


def _cmd_shell(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc shell``.  Text-only interactive."""
    from aisc.cli.commands.container import cmd_shell, discover_container

    if effective_format == "json":
        emit_json_usage_error(
            command="shell", version=__version__,
            message="shell 仅支持 text 输出——不支持 --format json",
        )
        sys.exit(2)

    # Discover name once for use in returned data
    name_override = getattr(args, "name", None)
    label_override = getattr(args, "label", None)
    try:
        discovered_name = name_override or discover_container(
            name_override=None,
            explicit_root=getattr(args, "aisc_root", None),
            label_override=label_override,
        )
    except Exception:
        discovered_name = name_override or ""

    proc = cmd_shell(
        name_override=name_override,
        explicit_root=getattr(args, "aisc_root", None),
        label_override=label_override,
        rest=getattr(args, "rest", None) or [],
    )

    exit_code = proc.exit_code if proc.exit_code >= 0 else 1
    errors: List[Dict[str, Any]] = []
    if exit_code != 0:
        errors.append(build_error(
            "AISC_ERR_GENERAL",
            proc.stderr or f"docker exec exited with code {exit_code}",
        ))

    return {"name": discovered_name, "exit_code": exit_code}, exit_code, errors


def _cmd_switch(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc switch``.  Text-only interactive."""
    from aisc.cli.commands.container import cmd_switch, discover_container

    if effective_format == "json":
        emit_json_usage_error(
            command="switch", version=__version__,
            message="switch 仅支持 text 输出——不支持 --format json",
        )
        sys.exit(2)

    # Discover name once for use in returned data
    name_override = getattr(args, "name", None)
    label_override = getattr(args, "label", None)
    try:
        discovered_name = name_override or discover_container(
            name_override=None,
            explicit_root=getattr(args, "aisc_root", None),
            label_override=label_override,
        )
    except Exception:
        discovered_name = name_override or ""

    quick = getattr(args, "quick", None)

    proc = cmd_switch(
        name_override=name_override,
        explicit_root=getattr(args, "aisc_root", None),
        quick=quick,
        label_override=label_override,
    )

    exit_code = proc.exit_code if proc.exit_code >= 0 else 1
    errors: List[Dict[str, Any]] = []
    if exit_code != 0:
        errors.append(build_error(
            "AISC_ERR_GENERAL",
            proc.stderr or f"docker exec exited with code {exit_code}",
        ))

    data: Dict[str, Any] = {
        "name": discovered_name,
        "exit_code": exit_code,
    }
    if quick:
        data["provider"] = quick
        data["quick"] = True
    return data, exit_code, errors


def _cmd_extensions(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc extensions`` subcommands (b5 data plane)."""
    if getattr(args, "managed_download", False):
        from aisc.application.extension_operation_scope import managed_download
        try:
            stream = getattr(sys.stdin, "buffer", sys.stdin)
            body = stream.read(48 * 1024 * 1024 + 1)
            if isinstance(body, bytes):
                body = body.decode("utf-8")
            if not body or len(body) > 48 * 1024 * 1024 or not isinstance(json.loads(body), dict):
                raise ValueError()
        except (ValueError, OSError, RecursionError):
            raise CliError(message="Invalid managed extension download", exit_code=2,
                           error_code="AISC_ERR_USAGE") from None
        token = managed_download.set((args.extensions_command, body))
        try:
            return _dispatch_extensions(args, effective_format)
        finally:
            managed_download.reset(token)
    return _dispatch_extensions(args, effective_format)


def _dispatch_extensions(args: argparse.Namespace, effective_format: str):
    from aisc.cli.commands import extensions as ext_cmd

    sub = getattr(args, "extensions_command", None)
    if sub in ('github-auth-status', 'github-auth-save', 'github-auth-check'):
        data = ext_cmd.cmd_extensions_github_auth(args)
    elif sub in ("module-plan", "module-step", "module-status"):
        data = ext_cmd.cmd_extensions_module(args)
    elif sub == "list":
        data = ext_cmd.cmd_extensions_list(args)
    elif sub == "toggle":
        data = ext_cmd.cmd_extensions_toggle(args)
    elif sub == "delete":
        data = ext_cmd.cmd_extensions_delete(args)
    elif sub == "sync-management":
        data = ext_cmd.cmd_extensions_sync_management(args)
    elif sub == "skill-install":
        data = ext_cmd.cmd_extensions_skill_install(args)
    elif sub == "skill-install-group":
        data = ext_cmd.cmd_extensions_skill_install_group(args)
    elif sub == "skill-update":
        data = ext_cmd.cmd_extensions_skill_update(args)
    elif sub == "skill-update-group":
        data = ext_cmd.cmd_extensions_skill_update_group(args)
    elif sub == "mcp-add":
        data = ext_cmd.cmd_extensions_mcp_add(args)
    elif sub == "plugin-install":
        data = ext_cmd.cmd_extensions_plugin_install(args)
    elif sub == "plugin-uninstall":
        data = ext_cmd.cmd_extensions_plugin_uninstall(args)
    elif sub == "plugin-update":
        data = ext_cmd.cmd_extensions_plugin_update(args)
    elif sub == "skill-describe":
        data = ext_cmd.cmd_extensions_skill_describe(args)
    elif sub == "skill-search":
        data = ext_cmd.cmd_extensions_skill_search(args)
    elif sub == "deeplink":
        data = ext_cmd.cmd_extensions_deeplink(args)
    elif sub == "skill-repo-add":
        data = ext_cmd.cmd_extensions_skill_repo_add(args)
    elif sub == "plugin-market-list":
        data = ext_cmd.cmd_extensions_plugin_market_list(args)
    elif sub == "skill-repos-list":
        data = ext_cmd.cmd_extensions_skill_repos_list(args)
    elif sub == "skill-repo-remove":
        data = ext_cmd.cmd_extensions_skill_repo_remove(args)
    elif sub == "plugin-market-add":
        data = ext_cmd.cmd_extensions_plugin_market_add(args)
    elif sub == "plugin-market-remove":
        data = ext_cmd.cmd_extensions_plugin_market_remove(args)
    elif sub == "plugin-search":
        data = ext_cmd.cmd_extensions_plugin_search(args)
    elif sub == "updates-check":
        data = ext_cmd.cmd_extensions_updates_check(args)
    elif sub == "mcp-search":
        data = ext_cmd.cmd_extensions_mcp_search(args)
    elif sub == "mcp-market-install":
        data = ext_cmd.cmd_extensions_mcp_market_install(args)
    else:
        raise CliError(message="unknown extensions subcommand",
                       exit_code=2, error_code="AISC_ERR_USAGE")

    if effective_format == "text":
        ext_cmd.print_extensions_text(data)
        return {}, 0, []
    return data, 0, []


def _cmd_cc_switch(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc cc-switch`` subcommands (Stage 8d data plane).

    All four ops are non-interactive and support ``--format json``; secrets
    ride the stdin request document, never argv.
    """
    from aisc.cli.commands import cc_switch as cs_cmd

    sub = getattr(args, "cc_switch_command", None)
    if sub == "list":
        data = cs_cmd.cmd_cc_switch_list(args)
    elif sub == "templates":
        data = cs_cmd.cmd_cc_switch_templates(args)
    elif sub == "routing":
        data = cs_cmd.cmd_cc_switch_routing(args)
    elif sub == "new-thread":
        data = cs_cmd.cmd_new_codex_thread(args)
    elif sub == "add":
        data = cs_cmd.cmd_cc_switch_add(args)
    elif sub == "edit":
        data = cs_cmd.cmd_cc_switch_edit(args)
    elif sub == "switch":
        data = cs_cmd.cmd_cc_switch_switch(args)
    elif sub == "delete":
        data = cs_cmd.cmd_cc_switch_delete(args)
    elif sub == "fetch-models":
        data = cs_cmd.cmd_cc_switch_fetch_models(args)
    else:
        raise CliError(message="unknown cc-switch subcommand",
                       exit_code=2, error_code="AISC_ERR_USAGE")

    if effective_format == "text":
        if sub in ("routing", "new-thread"):
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            cs_cmd.print_cc_switch_text(data)
    return data, 0, []


def _cmd_network(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc network`` subcommands (IDEA-2 subscription data plane).

    Non-interactive, ``--format json`` throughout; the subscription URL rides
    stdin for ``import`` (secrets never ride argv).
    """
    from aisc.cli.commands import network as nw_cmd

    if args.network_command == "nodes":
        data = nw_cmd.cmd_proxy_nodes(args)
        if effective_format == "text":
            import json
            print(json.dumps(data, ensure_ascii=False, indent=2))
        return data, 0, []
    if getattr(args, "network_command", None) != "subscription":
        raise CliError(message="unknown network subcommand",
                       exit_code=2, error_code="AISC_ERR_USAGE")

    sub = getattr(args, "subscription_command", None)
    if sub == "import":
        data = nw_cmd.cmd_network_subscription_import(args)
    elif sub == "import-file":
        data = nw_cmd.cmd_network_subscription_import_file(args)
    elif sub == "store-downloaded":
        data = nw_cmd.cmd_network_subscription_store_downloaded(args)
    elif sub == "refresh":
        data = nw_cmd.cmd_network_subscription_refresh(args)
    elif sub == "show":
        data = nw_cmd.cmd_network_subscription_show(args)
    elif sub == "clear":
        data = nw_cmd.cmd_network_subscription_clear(args)
    else:
        raise CliError(message="unknown network subscription subcommand",
                       exit_code=2, error_code="AISC_ERR_USAGE")

    if effective_format == "text":
        nw_cmd.print_network_subscription_text(data)
    return data, 0, []


def _cmd_usage(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc usage`` subcommands (IDEA-2 usage data plane)."""
    from aisc.cli.commands import usage as usage_cmd

    if getattr(args, "usage_command", None) != "overview":
        raise CliError(message="unknown usage subcommand",
                       exit_code=2, error_code="AISC_ERR_USAGE")
    data = usage_cmd.cmd_usage_overview(args)
    if effective_format == "text":
        usage_cmd.print_usage_overview_text(data)
    return data, 0, []


def _cmd_logs(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc logs`` subcommands (lifecycle-logging P2)."""
    from aisc.cli.commands import logs as logs_cmd

    sub = getattr(args, "logs_command", None)
    if sub == "show":
        data = logs_cmd.cmd_logs_show(args)
        is_show = True
    elif sub == "path":
        data = logs_cmd.cmd_logs_path(args)
        is_show = False
    else:
        raise CliError(message="unknown logs subcommand",
                       exit_code=2, error_code="AISC_ERR_USAGE")
    if effective_format == "text":
        logs_cmd.print_logs_text(data, is_show=is_show)
    return data, 0, []


def _cmd_provider(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Dict[str, Any], int, List[Dict[str, Any]]]:
    """Execute ``aisc provider`` subcommands.

    ``current`` is non-interactive and supports ``--format json`` (S0.4).
    ``set-key`` is text-only interactive.
    """
    sub = getattr(args, "provider_command", None)

    if sub == "current":
        from aisc.cli.commands.provider import cmd_provider_current
        data = cmd_provider_current(
            runtime_id=args.runtime_id,
            agent=args.agent,
            workspace=args.workspace,
        )
        return data, 0, []

    # All other provider subcommands are text-only interactive.
    if effective_format == "json":
        emit_json_usage_error(
            command="provider", version=__version__,
            message="provider set-key 仅支持 text 输出——不支持 --format json",
        )
        sys.exit(2)

    from aisc.cli.commands.container import cmd_provider_set_key, discover_container

    if sub != "set-key":
        print("Error: Unknown provider subcommand. Use 'aisc provider set-key' "
              "or 'aisc provider current'.", file=sys.stderr)
        sys.exit(2)

    # Discover name once for use in returned data
    name_override = getattr(args, "name", None)
    label_override = getattr(args, "label", None)
    try:
        discovered_name = name_override or discover_container(
            name_override=None,
            explicit_root=getattr(args, "aisc_root", None),
            label_override=label_override,
        )
    except Exception:
        discovered_name = name_override or ""

    provider_id = getattr(args, "provider_id", None)
    agent = getattr(args, "agent", "claude")

    proc = cmd_provider_set_key(
        name_override=name_override,
        explicit_root=getattr(args, "aisc_root", None),
        provider_id=provider_id,
        agent=agent,
        label_override=label_override,
    )

    exit_code = proc.exit_code if proc.exit_code >= 0 else 1
    errors: List[Dict[str, Any]] = []
    if exit_code != 0:
        errors.append(build_error(
            "AISC_ERR_GENERAL",
            proc.stderr or f"docker exec exited with code {exit_code}",
        ))

    data: Dict[str, Any] = {
        "name": discovered_name,
        "exit_code": exit_code,
        "provider_id": provider_id,
        "agent": agent,
    }
    return data, exit_code, errors


def _cmd_ps(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[List[Dict[str, Any]], int, List[Dict[str, Any]]]:
    """Execute ``aisc ps``.  Supports --format json."""
    from aisc.cli.commands.container import cmd_ps

    rows = cmd_ps(
        explicit_root=getattr(args, "aisc_root", None),
    )
    data = [{"name": r.name, "label": r.label, "status": r.status,
             "running": r.running, "image": r.image, "workspace": r.workspace,
             "active": r.active}
            for r in rows]
    return data, 0, []


def _cmd_maintenance(
    args: argparse.Namespace,
    effective_format: str,
    emitter: Optional[JsonlEmitter] = None,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc maintenance`` subcommands (docker-resource-lifecycle B).

    Exit codes (02 §3): 0 all-ok/absent · 3 docker unavailable · 1 partial
    resource failures · 2 usage. stdout carries ONLY the JSON envelope;
    Docker noise rides stderr via run_captured.
    """
    from aisc.adapters.docker_ import RealDockerExecutor
    from aisc.application.docker_lifecycle import (
        docker_cleanup, docker_rebuild, docker_scan,
    )
    from aisc.domain.models import CliError

    sub = args.maintenance_command
    if sub == "uninstall-data":
        from aisc.application.uninstall_data import clean_user_data
        import ctypes

        def confirm(message):
            # YES/NO, warning, default NO, foreground. Any dialog error cancels.
            return ctypes.windll.user32.MessageBoxW(None, message, "AISC Workbench", 0x10134) == 6

        def notify(message):
            ctypes.windll.user32.MessageBoxW(None, message, "AISC Workbench", 0x10030)

        if sys.platform != "win32" or not (args.personal or args.toolchains or args.docker):
            return {}, 2, []
        try:
            accepted = clean_user_data(args.personal, args.toolchains, confirm,
                                       docker=RealDockerExecutor() if args.docker else None, notify=notify)
        except (OSError, ValueError, CliError, TypeError):
            return {}, 1, []
        return {}, 0 if accepted else 2, []
    if sub == "upgrade-install":
        from aisc.application.upgrade_install import CLEANUP_PENDING, install_payload
        from aisc.application.upgrade_registration import Registration, UserRegistry
        registration = Registration(UserRegistry(), *args.register) if args.register else None
        result, code, warnings = install_payload(args.stage, args.install_dir, registration, fresh=args.fresh)
        if code and effective_format != "json":
            # NSIS reads only this fixed stage identifier, never host details.
            print(result["failed_step"], end="")
        if result.get("cleanup_pending"):
            code = CLEANUP_PENDING
        return result, code, warnings
    if sub == "upgrade-preflight":
        from aisc.application.upgrade_preflight import check_downloads
        result = check_downloads(args.install_dir, args.manifest)
        args.report.write_text(json.dumps(result), encoding="utf-8")
        if result["conflicts"]:
            # One relative path per NSIS FileReadUTF16LE, without ANSI conversion.
            Path(str(args.report) + ".txt").write_text(
                "\n".join(result["conflicts"]), encoding="utf-16-le")
        return result, int(bool(result["conflicts"])), []
    executor = RealDockerExecutor()
    if sub == "docker-scan":
        data = docker_scan(executor, context=args.context,
                           old_image_ids=args.old_image_id)
        if effective_format != "json":
            from aisc.application.docker_lifecycle import render_scan_text
            print(render_scan_text(data))
            return None, 0, []
        return data, 0, []
    if sub == "docker-cleanup":
        try:
            data = docker_cleanup(executor, context=args.context,
                                  old_image_ids=args.old_image_id)
        except CliError as exc:
            raise
        failed = bool(data["containers"]["failed"] or data["images"]["failed"])
        return data, (1 if failed else 0), []
    if sub == "docker-rebuild-check":
        from aisc.application.image_rebuild import rebuild_check
        return rebuild_check(executor, tag=args.tag, expected_image_id=args.expected_image_id), 0, []
    if sub == "docker-rebuild-cleanup":
        from aisc.application.image_rebuild import cleanup_rebuild_tag
        return cleanup_rebuild_tag(executor, tag=args.tag), 0, []
    if sub == "docker-rebuild" and args.guarded:
        from aisc.application.image_rebuild import guarded_rebuild
        if args.expected_image_id is None:
            raise CliError(message="--guarded requires --expected-image-id from the precheck", exit_code=2, error_code="AISC_ERR_USAGE")
        data = guarded_rebuild(executor, root=args.root, tag=args.tag,
            expected_image_id=args.expected_image_id, no_cache=args.no_cache,
            pull=args.pull, emitter=emitter)
        return data, 0, []
    if sub == "docker-rebuild":
        data = docker_rebuild(executor, root=args.root, tag=args.tag,
                              old_image_id=args.old_image_id,
                              no_cache=args.no_cache, pull=args.pull)
        return data, (1 if data.get("failed") else 0), []
    if sub == "cache-usage":
        from aisc.application.docker_lifecycle import cache_usage
        return cache_usage(executor), 0, []
    if sub == "cache-inspect":
        # D-2 read-only per-item inspection — never chained into cleanup
        from aisc.application.docker_lifecycle import cache_inspect
        return cache_inspect(executor), 0, []
    if sub == "container-action":
        from aisc.application.docker_lifecycle import container_management_action
        return container_management_action(
            executor, name=args.name, action=args.action), 0, []
    if sub == "image-rm":
        from aisc.application.docker_lifecycle import image_management_rm
        return image_management_rm(executor, image_id=args.id), 0, []
    if sub == "image-tag":
        from aisc.application.docker_lifecycle import image_management_tag
        return image_management_tag(
            executor, image_id=args.id,
            repository=args.repository, tag=args.tag,
            old_ref=getattr(args, "old_ref", None)), 0, []
    if sub == "cache-cleanup":
        from aisc.application.docker_lifecycle import docker_cache_cleanup
        data = docker_cache_cleanup(executor, min_age_hours=args.min_age_hours)
        return data, (1 if data.get("warnings") else 0), []
    return None, 2, [build_error("AISC_ERR_USAGE", f"Unknown maintenance subcommand: {sub}")]


def _cmd_worklog(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """``aisc worklog`` — per-workspace PTY session ledger (D-12 批 1).

    All subcommands are captured/read-only-or-ledger-local and return
    JSON-serializable data under the aisc.cli/v1 envelope."""
    from aisc.cli.commands.worklog import (
        cmd_worklog_archive,
        cmd_worklog_delete,
        cmd_worklog_list,
        cmd_worklog_reconcile,
        cmd_worklog_rename,
    )

    sub = args.worklog_command
    workspace = args.workspace or os.getcwd()

    if sub == "list":
        data = cmd_worklog_list(workspace)
        if effective_format != "json":
            from aisc.cli.commands.worklog import print_worklog_list
            print_worklog_list(data)
            return None, 0, []
        return data, 0, []
    if sub == "rename":
        ok = cmd_worklog_rename(workspace, args.id, args.title)
        if effective_format != "json":
            print("已重命名" if ok else "未找到该 worklog")
            return None, 0 if ok else 1, []
        return {"renamed": ok}, 0 if ok else 1, []
    if sub == "archive":
        ok = cmd_worklog_archive(workspace, args.id, restore=args.restore)
        label = "已恢复" if args.restore else "已归档"
        if effective_format != "json":
            print(label if ok else "未找到该 worklog")
            return None, 0 if ok else 1, []
        return {"archived": ok and not args.restore}, 0 if ok else 1, []
    if sub == "delete":
        ok = cmd_worklog_delete(workspace, args.id)
        if effective_format != "json":
            print("已删除" if ok else "未找到该 worklog")
            return None, 0 if ok else 1, []
        return {"deleted": ok}, 0 if ok else 1, []
    if sub == "reconcile":
        data = cmd_worklog_reconcile(workspace)
        if effective_format != "json":
            print(f"补录 {data.get('attached', 0)} 个未归档会话")
            return None, 0, []
        return data, 0, []
    return None, 2, [build_error("AISC_ERR_USAGE",
                                 f"Unknown worklog subcommand: {sub}")]


def _cmd_work_record(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """``aisc work-record`` — collection CRUD and provider cascade delete."""
    from aisc.cli.commands.work_record import (
        cmd_work_record_activate,
        cmd_work_record_add,
        cmd_work_record_archive,
        cmd_work_record_create,
        cmd_work_record_deactivate,
        cmd_work_record_delete,
        cmd_work_record_list,
        cmd_work_record_move,
        cmd_work_record_reconcile,
        cmd_work_record_remove,
        cmd_work_record_rename,
        cmd_work_record_restore,
        print_work_record_delete,
        print_work_record_list,
        cmd_work_record_reorder_collections,
        cmd_work_record_reorder_members,
        cmd_work_record_reorder_unfiled,
    )

    sub = args.work_record_command
    workspace = args.workspace or os.getcwd()
    if sub == "list":
        data = cmd_work_record_list(workspace)
        if effective_format != "json":
            print_work_record_list(data)
            return None, 0, []
        return data, 0, []
    if sub == "create":
        return cmd_work_record_create(workspace, args.title), 0, []
    if sub == "rename":
        return cmd_work_record_rename(workspace, args.id, args.title), 0, []
    if sub == "activate":
        return cmd_work_record_activate(workspace, args.id), 0, []
    if sub == "deactivate":
        return cmd_work_record_deactivate(workspace), 0, []
    if sub == "archive":
        return cmd_work_record_archive(workspace, args.id), 0, []
    if sub == "restore":
        return cmd_work_record_restore(workspace, args.id), 0, []
    if sub == "add":
        return cmd_work_record_add(
            workspace, args.id, args.agent, args.conversation_id,
            runtime_id=args.runtime_id,
        ), 0, []
    if sub == "remove":
        return cmd_work_record_remove(
            workspace, args.id, args.agent, args.conversation_id
        ), 0, []
    if sub == "reorder-collections":
        return cmd_work_record_reorder_collections(workspace, args.ids), 0, []
    if sub == "reorder-members":
        return cmd_work_record_reorder_members(workspace, args.id, args.member_keys), 0, []
    if sub == "reorder-unfiled":
        return cmd_work_record_reorder_unfiled(workspace, args.member_keys), 0, []
    if sub == "move":
        return cmd_work_record_move(
            workspace,
            args.from_id,
            args.member_key,
            to_collection_id=args.to_id,
            destination_order=args.destination_order,
        ), 0, []
    if sub == "delete":
        data = cmd_work_record_delete(workspace, args.id)
        if effective_format != "json":
            print_work_record_delete(data)
            return None, 0, []
        return data, 0, []
    if sub == "reconcile":
        return cmd_work_record_reconcile(workspace), 0, []
    return None, 2, [build_error(
        "AISC_ERR_USAGE", f"Unknown work-record subcommand: {sub}"
    )]


def _cmd_bundle(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc bundle`` subcommands. Supports --format json."""
    from aisc.cli.commands.bundle import (
        cmd_bundle_fetch,
        cmd_bundle_list,
        cmd_bundle_path,
        cmd_bundle_remove,
        print_bundle_text,
    )

    sub = args.bundle_command
    if sub == "fetch":
        data = cmd_bundle_fetch(version=args.version, from_file=args.from_file,
                                sha256=args.sha256, allow_mismatch=args.allow_mismatch)
    elif sub == "list":
        data = cmd_bundle_list()
    elif sub == "remove":
        data = cmd_bundle_remove(args.version)
    elif sub == "path":
        data = cmd_bundle_path()
    else:
        return None, 2, [build_error("AISC_ERR_USAGE", f"Unknown bundle subcommand: {sub}")]
    if effective_format != "json":
        print_bundle_text(sub, data)
        return None, 0, []
    return data, 0, []


def _cmd_update(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc update``. Supports --format json."""
    from aisc.cli.commands.update import cmd_update, cmd_update_check, print_update_text

    if args.check:
        data = cmd_update_check(version=args.version)
        print_update_text("check", data) if effective_format != "json" else None
        return (data, 0, []) if effective_format == "json" else (None, 0, [])
    data = cmd_update(version=args.version, from_file=args.from_file,
                      sha256=args.sha256, rebuild=args.rebuild,
                      pin_tool=args.pin_tool)
    if effective_format != "json":
        print_update_text("update", data)
        return None, 0, []
    exit_code = 0 if data.get("status") in ("updated", "up-to-date") else 1
    return data, exit_code, []


def _cmd_runtime(
    args: argparse.Namespace,
    effective_format: str,
    *, _owner=None, _executor=None,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc runtime`` subcommands.  Supports --format json."""
    from aisc.cli.commands.runtime import (
        cmd_runtime_preflight,
        cmd_runtime_start,
        cmd_runtime_list,
        cmd_runtime_inspect,
        cmd_runtime_status,
        cmd_runtime_stop,
        cmd_runtime_restart,
        cmd_runtime_remove,
        cmd_runtime_services,
        cmd_runtime_services_expose,
        cmd_runtime_services_unexpose,
        cmd_runtime_reconcile,
        cmd_runtime_lease,
    )

    sub = args.runtime_command
    private = {"_host_authority": _owner, "executor": _executor} if _owner is not None else {}

    if sub == "preflight":
        result = cmd_runtime_preflight(
            **private,
            runtime_id=args.runtime_id,
            workspace=args.workspace,
            image=args.image,
            network=args.network,
            scope=args.scope,
            owner=args.owner,
            format=effective_format,
        )
        if "error" in result:
            return None, result["exit_code"], [result["error"]]
        return result, 0, []
    elif sub == "start":
        data = cmd_runtime_start(
            **private,
            runtime_id=args.runtime_id,
            workspace=args.workspace,
            image=args.image,
            network=args.network,
            scope=args.scope,
            owner=args.owner,
            proxy_config=args.proxy_config,
            host_mcp_url=getattr(args, "host_mcp_url", None),
            max_memory=getattr(args, "max_memory", None),
            max_cpus=getattr(args, "max_cpus", None),
            machine=getattr(args, "machine", None),
        )
        return data, 0, []
    elif sub == "list":
        data = cmd_runtime_list(
            workspace=args.workspace,
            owner=args.owner,
            machine=getattr(args, "machine", None),
        )
        return data, 0, []
    elif sub == "inspect":
        data = cmd_runtime_inspect(
            runtime_id=args.runtime_id,
            workspace=args.workspace,
        )
        return data, 0, []
    elif sub == "status":
        data = cmd_runtime_status(
            runtime_id=args.runtime_id,
            workspace=args.workspace,
        )
        return data, 0, []
    elif sub == "stop":
        data = cmd_runtime_stop(
            **private,
            runtime_id=args.runtime_id,
            workspace=args.workspace,
            grace_seconds=args.grace,
        )
        return data, 0, []
    elif sub == "restart":
        data = cmd_runtime_restart(
            **private,
            runtime_id=args.runtime_id,
            workspace=args.workspace,
        )
        return data, 0, []
    elif sub == "remove":
        data = cmd_runtime_remove(
            **private,
            runtime_id=args.runtime_id,
            workspace=args.workspace,
            force=args.force,
        )
        return data, 0, []
    elif sub == "services":
        sub2 = getattr(args, "runtime_services_command", None)
        if not getattr(args, "runtime_id", None):
            return None, 2, [build_error(
                "AISC_ERR_USAGE",
                "runtime services requires --runtime-id",
            )]
        if sub2 == "expose":
            data = cmd_runtime_services_expose(
                runtime_id=args.runtime_id,
                port=args.port,
                name=args.name,
                workspace=args.workspace,
            )
        elif sub2 == "unexpose":
            data = cmd_runtime_services_unexpose(
                runtime_id=args.runtime_id,
                port=args.port,
                workspace=args.workspace,
            )
        else:  # none or "list"
            data = cmd_runtime_services(
                runtime_id=args.runtime_id,
                workspace=args.workspace,
            )
        return data, 0, []
    elif sub == "reconcile":
        data = cmd_runtime_reconcile(
            workspace=args.workspace,
            instance_id=args.instance_id,
            workspace_key=args.workspace_key,
            machine=getattr(args, "machine", None),
        )
        return data, 0, []
    elif sub == "lease":
        action = getattr(args, "runtime_lease_command", None) or "inspect"
        if action != "inspect" and not getattr(args, "instance_id", None):
            return None, 2, [build_error(
                "AISC_ERR_USAGE",
                f"runtime lease {action} requires --instance-id",
            )]
        data = cmd_runtime_lease(
            action=action,
            workspace=args.workspace,
            instance_id=getattr(args, "instance_id", "") or "",
            lease_id=getattr(args, "lease_id", None),
            machine=getattr(args, "machine", None),
        )
        return data, 0, []
    else:
        # Unknown runtime subcommand
        return None, 2, [build_error(
            "AISC_ERR_USAGE",
            f"Unknown runtime subcommand: {sub}"
        )]




def _cmd_session(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc session`` subcommands.  Supports --format json.

    ``session open`` is interactive: it inherits stdio via ``docker exec -it``
    and returns the agent exit code.  ``session list`` and ``session terminate``
    are non-interactive and return JSON-serializable data.
    """
    from aisc.cli.commands.session import (
        cmd_session_open,
        cmd_session_list,
        cmd_session_terminate,
    )

    sub = args.session_command

    if sub == "open":
        if effective_format == "json":
            emit_json_usage_error(
                command="session", version=__version__,
                message="session open 仅支持 text 输出——不支持 --format json",
            )
            sys.exit(2)
        data, exit_code = cmd_session_open(
            runtime_id=args.runtime_id,
            session_id=args.session_id,
            agent=args.agent,
            workspace=args.workspace,
            resume_conversation_id=args.resume_id,
            working_directory=getattr(args, "working_directory", None),
            fork_session=args.fork_session,
        )
        errors: List[Dict[str, Any]] = []
        if exit_code != 0 and data.get("error"):
            errors.append(build_error(
                RuntimeErrorCode.SESSION_FAILED,
                data["error"],
            ))
        return data, exit_code, errors
    elif sub == "list":
        data = cmd_session_list(
            runtime_id=args.runtime_id,
            workspace=args.workspace,
        )
        return data, 0, []
    elif sub == "terminate":
        data = cmd_session_terminate(
            runtime_id=args.runtime_id,
            session_id=args.session_id,
            workspace=args.workspace,
            grace_seconds=args.grace,
        )
        return data, 0, []
    else:
        return None, 2, [build_error(
            "AISC_ERR_USAGE",
            f"Unknown session subcommand: {sub}"
        )]


def _cmd_conversation(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc conversation`` subcommands (v2.1.8 T3).

    Both subcommands are captured/read-only and return JSON-serializable
    data under the aisc.cli/v1 envelope. CliErrors from the application
    layer (AISC_ERR_CONVERSATION_*) propagate to the unified terminal.
    """
    from aisc.cli.commands.conversation import (
        cmd_conversation_delete,
        cmd_conversation_import,
        cmd_conversation_list,
        cmd_conversation_preflight,
        cmd_conversation_read,
        cmd_conversation_rename,
    )

    sub = args.conversation_command

    if sub == "import":
        data = cmd_conversation_import(
            workspace=args.workspace,
            agent=args.agent,
            title=args.title,
        )
        return data, 0, []
    elif sub == "list":
        data = cmd_conversation_list(workspace=args.workspace)
        return data, 0, []
    elif sub == "preflight":
        data = cmd_conversation_preflight(
            workspace=args.workspace,
            conversation_id=args.conversation_id,
            agent=args.agent,
        )
        return data, 0, []
    elif sub == "read":
        if getattr(args, "markdown", False) or getattr(args, "markdown_cursor", None):
            from aisc.application.conversation import conversation_markdown
            return conversation_markdown(args.workspace, args.conversation_id, args.agent, args.markdown_cursor), 0, []
        data = cmd_conversation_read(
            workspace=args.workspace,
            conversation_id=args.conversation_id,
            agent=args.agent,
            tail=getattr(args, "tail", None),
            before=getattr(args, "before", None),
            cursor=getattr(args, "cursor", None),
        )
        return data, 0, []
    elif sub == "delete":
        data = cmd_conversation_delete(
            workspace=args.workspace,
            conversation_id=args.conversation_id,
            agent=args.agent,
        )
        return data, 0, []
    elif sub == "rename":
        data = cmd_conversation_rename(
            workspace=args.workspace,
            conversation_id=args.conversation_id,
            agent=args.agent,
            title=args.title,
        )
        return data, 0, []
    else:
        return None, 2, [build_error(
            "AISC_ERR_USAGE",
            f"Unknown conversation subcommand: {sub}"
        )]


def _cmd_artifact(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc artifact`` subcommands.  Supports --format json.

    ``record``/``list``/``inspect``/``clear-session`` are non-interactive and
    return JSON-serializable data under the aisc.cli/v1 envelope.
    """
    from aisc.cli.commands.artifact import (
        cmd_artifact_record,
        cmd_artifact_list,
        cmd_artifact_inspect,
        cmd_artifact_clear_session,
    )

    sub = args.artifact_command

    if sub == "record":
        # T3a: env defaults mean argparse no longer enforces these — report
        # a stable usage error when neither flag nor env provided them.
        missing = [n for n, v in (
            ("--runtime-id", args.runtime_id),
            ("--session-id", args.session_id),
        ) if not v]
        if missing:
            raise CliError(
                message=(
                    "missing required arguments: "
                    + ", ".join(missing)
                    + " (or set AISC_RUNTIME_ID / AISC_TERMINAL_SESSION_ID — "
                      "the Workbench injects both into agent sessions)"
                ),
                exit_code=2,
                error_code="AISC_ERR_USAGE",
            )
        data = cmd_artifact_record(
            runtime_id=args.runtime_id,
            session_id=args.session_id,
            agent=args.agent,
            path=args.path,
            action=args.action,
            kind=args.kind,
            media_type=args.media_type,
            label=args.label,
            open_with=args.open_with,
            previous_path=args.previous_path,
            workspace=args.workspace,
        )
        return data, 0, []
    elif sub == "list":
        data = cmd_artifact_list(
            workspace=args.workspace,
            session_id=args.session_id,
            kind=args.kind,
        )
        return data, 0, []
    elif sub == "inspect":
        data = cmd_artifact_inspect(
            artifact_id=args.artifact_id,
            workspace=args.workspace,
        )
        return data, 0, []
    elif sub == "clear-session":
        data = cmd_artifact_clear_session(
            runtime_id=args.runtime_id,
            session_id=args.session_id,
            workspace=args.workspace,
        )
        return data, 0, []
    else:
        return None, 2, [build_error(
            "AISC_ERR_USAGE",
            f"Unknown artifact subcommand: {sub}"
        )]


def _cmd_data_root(
    args: argparse.Namespace,
    effective_format: str,
) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """Execute ``aisc data-root`` subcommands (Stage 7, 7d).

    doctor/migrate --dry-run/migrate --apply/rollback are non-interactive;
    conflicts and unconsented unknowns raise CliError (stable code, non-zero
    exit) instead of guessing.
    """
    from aisc.cli.commands.data_root import (
        cmd_data_root_doctor,
        cmd_data_root_migrate,
        cmd_data_root_rollback,
    )

    sub = args.data_root_command
    if sub == "doctor":
        return cmd_data_root_doctor(workspace=args.workspace), 0, []
    elif sub == "migrate":
        return cmd_data_root_migrate(
            workspace=args.workspace,
            dry_run=args.dry_run,
            quarantine_unknown=args.quarantine_unknown,
        ), 0, []
    # --apply is accepted for explicitness; applying is the default action
    # when --dry-run is absent (03-ux-flow contract spelling).
    elif sub == "rollback":
        return cmd_data_root_rollback(
            workspace=args.workspace, manifest=args.manifest,
        ), 0, []
    return None, 2, [build_error(
        "AISC_ERR_USAGE",
        f"Unknown data-root subcommand: {sub}"
    )]

# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def _log_cli_exit(
    args: argparse.Namespace,
    exit_code: int,
    started: float,
    run_id: Optional[str],
    *,
    error_code: Optional[str] = None,
) -> None:
    """Lifecycle log line for a CLI invocation (lifecycle-logging P1).

    One line per process exit at the three main() terminals — the same
    ``run_id`` the envelope carries (env-injected by the Workbench), so
    app-side op events and cli exits align on one timeline. Best-effort:
    applog never raises.
    """
    import time as _time

    # NSIS probes and transactions must preserve user snapshots, including
    # failures, and must never recreate a just-removed personal data root.
    command = args.command
    if command == "maintenance" and args.maintenance_command in (
        "upgrade-preflight", "upgrade-install", "uninstall-data",
    ):
        return

    from aisc.applog import append_event

    level = "info" if exit_code == 0 else ("warn" if exit_code == 130 else "error")
    append_event(
        "cli_exit", level=level, source="cli", run_id=run_id,
        command=command or "aisc", exit_code=exit_code,
        duration_ms=int((_time.monotonic() - started) * 1000),
        error_code=error_code,
    )


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Main CLI entry point."""
    # Private one-operation child. No route through the public parser, Serve
    # dispatcher, or terminal/interactive input.
    if argv is None and sys.argv[1:] == ["serve", "--stdio", "--workspace-owner"]:
        from aisc.cli.commands.workspace_owner import serve_owner

        raise SystemExit(serve_owner(sys.stdin.buffer, sys.stdout.buffer))

    import time as _time

    started = _time.monotonic()
    # Same id the envelope will carry (env-injected by the Workbench;
    # self-generated for standalone CLI use) — keeps the log timeline and
    # envelope.meta.run_id identical.
    _run_id = os.environ.get("AISC_RUN_ID") or str(__import__("uuid").uuid4())
    # Never let stdout's locale encoding (GBK on zh-CN Windows, cp1252 on
    # en-US) crash the CLI with UnicodeEncodeError. Protocol JSON is pure
    # ASCII by construction (ensure_ascii=True in emit_json/JsonlEmitter);
    # any other unencodable output (wizard emoji, non-ASCII messages)
    # degrades to '?' instead of aborting mid-command.
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass  # non-TextIOWrapper (PyInstaller wrapper) - protocol sites are ASCII anyway
    # Help localization (manual test ask 2026-09-09): follow the OS locale —
    # Chinese environments get Chinese help via output-layer translation
    # (see aisc.cli.help_i18n); every other locale keeps the English source.
    # MUST run before _build_parser(): argparse group titles ('options' 等)
    # resolve _() at construction time, not render time.
    from aisc.cli.help_i18n import maybe_install as _maybe_i18n
    _maybe_i18n()

    parser = _build_parser()

    # Shell completion (manual test ask 2026-09-09): argcomplete follows the
    # argparse tree automatically — subcommands, flags, choices all covered,
    # zero per-command maintenance. No-op outside a completion environment
    # (no _ARGCOMPLETE env); optional import so argcomplete-less installs
    # only lose completion, never the CLI.
    try:
        import argcomplete
        argcomplete.autocomplete(parser)
    except ImportError:
        pass

    args_list = list(argv) if argv is not None else sys.argv[1:]

    # Pre-detect format/events/command for error messages
    json_requested = _detect_json_format(args_list)
    events_requested = _detect_events(args_list)
    cmd_hint = _detect_command(args_list) or "aisc"
    parser._aisc_format = "json" if json_requested else None
    parser._aisc_command = cmd_hint

    # Subparsers otherwise print only to stderr; serve captures empty stdout
    # and hides the actual invalid-choice/missing-argument failure.
    if cmd_hint == "extensions":
        def _extension_parse_context(p: argparse.ArgumentParser) -> None:
            p._aisc_format = "json" if json_requested else None
            p._aisc_command = "extensions"
            for action in p._actions:
                if isinstance(action, argparse._SubParsersAction):
                    for child in action.choices.values():
                        _extension_parse_context(child)

        choices = next(a.choices for a in parser._actions
                       if isinstance(a, argparse._SubParsersAction))
        _extension_parse_context(choices["extensions"])

    # Propagate json format to config subparser for unknown-subcommand errors
    if "config" in args_list:
        try:
            cfg_parser = [a for a in parser._subparsers._group_actions
                          if a.dest == "command"][0].choices["config"]
            cfg_parser._aisc_format = "json" if json_requested else None
            cfg_parser._aisc_command = "config"
        except (AttributeError, IndexError, KeyError):
            pass

    # Propagate json format to profile subparser for unknown-subcommand errors
    if "profile" in args_list:
        try:
            pf_parser = [a for a in parser._subparsers._group_actions
                          if a.dest == "command"][0].choices["profile"]
            pf_parser._aisc_format = "json" if json_requested else None
            pf_parser._aisc_command = "profile"
        except (AttributeError, IndexError, KeyError):
            pass

    # Propagate JSON format to provider subparser for parse-time errors.
    if "provider" in args_list:
        try:
            provider_parser = [a for a in parser._subparsers._group_actions
                               if a.dest == "command"][0].choices["provider"]
            provider_parser._aisc_format = "json" if json_requested else None
            provider_parser._aisc_command = "provider"
            # Also propagate to provider current subparser (S0.4, supports --format json)
            if "current" in args_list:
                try:
                    current_parser = [a for a in provider_parser._subparsers._group_actions
                                      if a.dest == "provider_command"][0].choices["current"]
                    current_parser._aisc_format = "json" if json_requested else None
                    current_parser._aisc_command = "provider current"
                except (AttributeError, IndexError, KeyError):
                    pass
        except (AttributeError, IndexError, KeyError):
            pass

    # Propagate JSON format to runtime subparser for parse-time errors.
    if "runtime" in args_list:
        try:
            runtime_parser = [a for a in parser._subparsers._group_actions
                              if a.dest == "command"][0].choices["runtime"]
            runtime_parser._aisc_format = "json" if json_requested else None
            runtime_parser._aisc_command = "runtime"

            # Also propagate to every runtime sub-subparser (CLI-A02/A05: any
            # command that supports --format json must emit a JSON usage error,
            # not fall back to argparse text — matches the session propagation).
            for _sub in ("preflight", "start", "list", "inspect", "stop",
                         "restart", "remove", "reconcile", "lease"):
                if _sub in args_list:
                    try:
                        _sp = [a for a in runtime_parser._subparsers._group_actions
                               if a.dest == "runtime_command"][0].choices[_sub]
                        _sp._aisc_format = "json" if json_requested else None
                        _sp._aisc_command = f"runtime {_sub}"
                    except (AttributeError, IndexError, KeyError):
                        pass
        except (AttributeError, IndexError, KeyError):
            pass

    # Propagate JSON format to session subparser for parse-time errors.
    if "session" in args_list:
        try:
            session_parser = [a for a in parser._subparsers._group_actions
                              if a.dest == "command"][0].choices["session"]
            session_parser._aisc_format = "json" if json_requested else None
            session_parser._aisc_command = "session"
            # Also propagate to session sub-subparsers (list/terminate support --format json).
            for _sub in ("open", "list", "terminate"):
                if _sub in args_list:
                    try:
                        _sp = [a for a in session_parser._subparsers._group_actions
                               if a.dest == "session_command"][0].choices[_sub]
                        _sp._aisc_format = "json" if json_requested else None
                        _sp._aisc_command = f"session {_sub}"
                    except (AttributeError, IndexError, KeyError):
                        pass
        except (AttributeError, IndexError, KeyError):
            pass

    # Propagate JSON format to artifact subparser for parse-time errors.
    if "artifact" in args_list:
        try:
            artifact_parser = [a for a in parser._subparsers._group_actions
                               if a.dest == "command"][0].choices["artifact"]
            artifact_parser._aisc_format = "json" if json_requested else None
            artifact_parser._aisc_command = "artifact"
            for _sub in ("record", "list", "inspect", "clear-session"):
                if _sub in args_list:
                    try:
                        _sp = [a for a in artifact_parser._subparsers._group_actions
                               if a.dest == "artifact_command"][0].choices[_sub]
                        _sp._aisc_format = "json" if json_requested else None
                        _sp._aisc_command = f"artifact {_sub}"
                    except (AttributeError, IndexError, KeyError):
                        pass
        except (AttributeError, IndexError, KeyError):
            pass

    # Topic is also used via in-process serve, whose sys.argv is not the request.
    if cmd_hint == "topic":
        topic_parser = next(a for a in parser._subparsers._group_actions
                            if a.dest == "command").choices["topic"]
        topic_parser._aisc_format = "json" if json_requested else None
        topic_parser._aisc_command = "topic"
        for action in topic_parser._subparsers._group_actions:
            for child in action.choices.values():
                child._aisc_format = "json" if json_requested else None
                child._aisc_command = "topic"

    # Propagate JSON format to data-root subparser for parse-time errors.
    if "data-root" in args_list:
        try:
            data_root_parser = [a for a in parser._subparsers._group_actions
                                if a.dest == "command"][0].choices["data-root"]
            data_root_parser._aisc_format = "json" if json_requested else None
            data_root_parser._aisc_command = "data-root"
            for _sub in ("doctor", "migrate", "rollback"):
                if _sub in args_list:
                    try:
                        _sp = [a for a in data_root_parser._subparsers._group_actions
                               if a.dest == "data_root_command"][0].choices[_sub]
                        _sp._aisc_format = "json" if json_requested else None
                        _sp._aisc_command = f"data-root {_sub}"
                    except (AttributeError, IndexError, KeyError):
                        pass
        except (AttributeError, IndexError, KeyError):
            pass

    try:
        args = parser.parse_args(args_list)
    except SystemExit:
        raise

    # Resolve --aisc-root from raw argv with last-wins semantics.
    # This decouples root resolution from argparse's subparser defaults
    # and ensures --aisc-root works both before and after any command.
    resolved_root = _resolve_aisc_root_from_argv(args_list)
    if resolved_root is not None:
        args.aisc_root = resolved_root

    # Resolve effective format
    effective_format = _resolve_format(args, args_list)
    parser._aisc_format = effective_format
    if getattr(args, "command", None):
        parser._aisc_command = args.command

    # --events flag
    args_events = getattr(args, "events", False)
    if args_events is argparse.SUPPRESS:
        args_events = False

    # --format json and --events are mutually exclusive
    if effective_format == "json" and args_events:
        emit_json_usage_error(
            command=args.command or cmd_hint, version=__version__,
            error_code="AISC_ERR_USAGE",
            message="--format json and --events are mutually exclusive",
        )
        sys.exit(2)

    # Require a command
    if not getattr(args, "command", None):
        if effective_format == "json":
            emit_json_usage_error(command=cmd_hint, version=__version__,
                                  message="No command specified")
            sys.exit(2)
        else:
            parser.print_help()
            sys.exit(2)

    # --- Bare grouped commands → print group help, exit 0 ---
    _grouped_dests: Dict[str, str] = {
        "config": "config_command",
        "profile": "profile_command",
        "provider": "provider_command",
        "runtime": "runtime_command",
        "session": "session_command",
        "artifact": "artifact_command",
        "conversation": "conversation_command",
    }
    if args.command in _grouped_dests:
        if getattr(args, _grouped_dests[args.command], None) is None:
            # Bare group — print the group's own help.  Use the actual
            # argparse subparser so that future options stay synchronised
            # across all sub-subcommands.  No JSON envelope; always text
            # help and exit 0.
            try:
                group_choices = [
                    a for a in parser._subparsers._group_actions
                    if a.dest == "command"
                ][0].choices
                group_parser_obj = group_choices.get(args.command)
                if group_parser_obj is not None:
                    group_parser_obj.print_help()
                    sys.exit(0)
            except (AttributeError, IndexError, KeyError):
                pass
            # Fallback (should not be reached)
            parser.print_help()
            sys.exit(0)

    use_color = sys.stdout.isatty() and not getattr(args, "no_color", False)
    aisc_root = getattr(args, "aisc_root", None)
    # Raw-argv resolver may have set this to a valid string; keep it as-is.
    # If the raw-argv resolver set it, argparse.SUPPRESS is irrelevant.
    if aisc_root is argparse.SUPPRESS:
        aisc_root = None

    # Set up JSONL emitter
    emitter: Optional[JsonlEmitter] = None
    rebuild_events = (args.command == "maintenance"
        and getattr(args, "maintenance_command", "") == "docker-rebuild"
        and getattr(args, "guarded", False))
    event_command = "build" if rebuild_events else args.command
    if args_events and (args.command in ("build", "run") or rebuild_events):
        emitter = JsonlEmitter(command=event_command)
    elif args_events and args.command in ("version", "doctor", "config", "profile",
                                           "status", "stop", "restart", "shell", "switch",
                                           "provider", "ps", "session", "artifact",
                                           "data-root", "maintenance"):
        if effective_format == "json":
            emit_json_usage_error(
                command=args.command, version=__version__,
                message=f"--events is not supported for '{args.command}' command",
            )
            sys.exit(2)
        else:
            print(f"Error: --events is not supported for '{args.command}' command",
                  file=sys.stderr)
            sys.exit(2)

    # Execute command
    data: Any = None
    report: Optional[DoctorReport] = None
    exit_code = 0
    errors: List[Dict[str, Any]] = []
    version_info: Optional[VersionInfo] = None

    try:
        # 2.1.10 R1: serve owns its stdout completely (frame protocol) and
        # never participates in the envelope/text dispatch below. A missing
        # --stdio raises CliError here, which the shared handler reports.
        if args.command == "serve":
            from aisc.cli.commands.serve import cmd_serve
            sys.exit(cmd_serve(args))

        if args.command == "version":
            version_info = _cmd_version(args)
            data = version_info.to_dict()
        elif args.command == "doctor":
            data, report = _cmd_doctor(args, effective_format)
            exit_code = report.exit_code
            if report.error_code:
                errors.append(build_error(report.error_code, report.error_message or ""))
        elif args.command == "build":
            data, exit_code, errors = _cmd_build(args, emitter, effective_format)
        elif args.command == "run":
            data, exit_code, errors = _cmd_run(args, emitter, effective_format, aisc_root)
        elif args.command in ("claude", "codex"):
            data, exit_code, errors = _cmd_agent(args, effective_format)
        elif args.command == "runs":
            data, exit_code, errors = _cmd_runs(args, effective_format)
        elif args.command == "workspaces":
            data, exit_code, errors = _cmd_workspaces(args, effective_format)
        elif args.command == "config":
            data, exit_code, errors = _cmd_config(args, effective_format)
        elif args.command == "profile":
            data, exit_code, errors = _cmd_profile(args, effective_format)
        elif args.command == "status":
            data, exit_code, errors = _cmd_status(args, effective_format)
        elif args.command == "stop":
            data, exit_code, errors = _cmd_stop(args, effective_format)
        elif args.command == "restart":
            data, exit_code, errors = _cmd_restart(args, effective_format)
        elif args.command == "shell":
            data, exit_code, errors = _cmd_shell(args, effective_format)
        elif args.command == "switch":
            data, exit_code, errors = _cmd_switch(args, effective_format)
        elif args.command == "provider":
            data, exit_code, errors = _cmd_provider(args, effective_format)
        elif args.command == "extensions":
            data, exit_code, errors = _cmd_extensions(args, effective_format)
        elif args.command == "cc-switch":
            data, exit_code, errors = _cmd_cc_switch(args, effective_format)
        elif args.command == "network":
            data, exit_code, errors = _cmd_network(args, effective_format)
        elif args.command == "usage":
            data, exit_code, errors = _cmd_usage(args, effective_format)
        elif args.command == "logs":
            data, exit_code, errors = _cmd_logs(args, effective_format)
        elif args.command == "ps":
            data, exit_code, errors = _cmd_ps(args, effective_format)
        elif args.command == "maintenance":
            data, exit_code, errors = _cmd_maintenance(args, effective_format, emitter)
        elif args.command == "bundle":
            data, exit_code, errors = _cmd_bundle(args, effective_format)
        elif args.command == "update":
            data, exit_code, errors = _cmd_update(args, effective_format)
        elif args.command == "runtime":
            data, exit_code, errors = _cmd_runtime(args, effective_format)
        elif args.command == "session":
            data, exit_code, errors = _cmd_session(args, effective_format)
        elif args.command == "conversation":
            data, exit_code, errors = _cmd_conversation(args, effective_format)
        elif args.command == "worklog":
            data, exit_code, errors = _cmd_worklog(args, effective_format)
        elif args.command == "topic":
            from aisc.cli.commands.topic import run as run_topic
            data = run_topic(args)
            exit_code, errors = 0, []
            if effective_format != "json":
                print(json.dumps(data, ensure_ascii=False, indent=2))
        elif args.command == "work-record":
            data, exit_code, errors = _cmd_work_record(args, effective_format)
        elif args.command == "artifact":
            data, exit_code, errors = _cmd_artifact(args, effective_format)
        elif args.command == "data-root":
            data, exit_code, errors = _cmd_data_root(args, effective_format)
        else:
            if effective_format == "json":
                emit_json_usage_error(
                    command=args.command, version=__version__,
                    message=f"Unknown command: {args.command}",
                )
            else:
                parser.error(f"Unknown command: {args.command}")
            sys.exit(2)
            return

    except CliError as exc:
        _log_cli_exit(args, exc.exit_code, started, _run_id,
                      error_code=exc.error_code)
        # --- unified terminal: main owns the single terminal event ---
        if emitter is not None and not emitter.terminated:
            cmd = event_command or "aisc"
            term_type = f"{cmd}.failed"
            term_data = dict(exc.data or {})
            term_data["exit_code"] = exc.exit_code
            term_data["error_code"] = exc.error_code
            term_data["message"] = exc.message
            emitter.emit(term_type, term_data, terminal=True)
            sys.exit(exc.exit_code)

        # JSON envelope — use exc.data if present
        if effective_format == "json":
            envelope = build_envelope(
                command=args.command,
                exit_code=exc.exit_code,
                version=__version__,
                data=exc.data,  # structured outcome, not null
                errors=[build_error(exc.error_code, exc.message, exc.hint)],
                run_id=_run_id,
            )
            emit_json(envelope)
        else:
            print(f"Error: {exc.message}", file=sys.stderr)
        sys.exit(exc.exit_code)
        return

    except KeyboardInterrupt:
        _log_cli_exit(args, 130, started, _run_id)
        if emitter is not None and not emitter.terminated:
            cmd = event_command or "aisc"
            emitter.emit(f"{cmd}.cancelled", {"exit_code": 130}, terminal=True)
            sys.exit(130)
        print("\nCancelled.", file=sys.stderr)
        sys.exit(130)

    # --- success: terminal event if events mode ---
    _log_cli_exit(args, exit_code, started, _run_id)
    if emitter is not None and not emitter.terminated:
        cmd = event_command or "aisc"
        term_data = dict(data or {})
        term_data["exit_code"] = exit_code
        emitter.emit(f"{cmd}.complete", term_data, terminal=True)
        sys.exit(exit_code)

    # Output for non-events mode
    if effective_format == "json":
        envelope = build_envelope(
            command=args.command, exit_code=exit_code,
            version=__version__, data=data, errors=errors,
            run_id=_run_id,
        )
        emit_json(envelope)
    else:
        if args.command == "version":
            assert version_info is not None
            print(version_info.to_text())
        elif args.command == "doctor":
            assert report is not None
            print_doctor_text(report, use_color=use_color)
        elif args.command in ("build", "run"):
            from aisc.adapters.docker_ import format_argv_display
            if isinstance(data, dict) and data.get("dry_run"):
                label = "Build" if args.command == "build" else "Run"
                print(f"{label} plan (dry-run):")
                argv_list = data.get("docker_argv", [])
                print(f"  docker {format_argv_display(argv_list)}")
            elif isinstance(data, dict) and data.get("executed"):
                if args.command == "build":
                    print(f"Build succeeded: {data.get('image_tag', '')}")
                # run: the activation summary (_cmd_run) already spoke —
                # "Container finished." was the old foreground-run wording;
                # F2-C detached keep-alives never finish here
        elif args.command == "data-root":
            from aisc.cli.commands.data_root import print_data_root_text
            print_data_root_text(data)
        elif args.command == "config":
            from aisc.cli.commands.config import print_validate_text, print_effective_text
            from aisc.application.config_service import ServiceResult
            sub = getattr(args, "config_command", "validate")
            if sub == "validate":
                sr = ServiceResult(valid=data.get("valid", True), exit_code=exit_code,
                                   error_code=errors[0]["code"] if errors else "",
                                   error_message=errors[0]["message"] if errors else "",
                                   data=data)
                print_validate_text(sr)
            else:
                sr = ServiceResult(valid=data.get("valid", True), exit_code=exit_code,
                                   error_code=errors[0]["code"] if errors else "",
                                   error_message=errors[0]["message"] if errors else "",
                                   data=data)
                print_effective_text(sr)
        elif args.command == "profile":
            from aisc.cli.commands.profile import print_profile_list_text, print_profile_show_text
            sub = getattr(args, "profile_command", "list")
            if sub == "show":
                print_profile_show_text(data)
            else:
                print_profile_list_text(data)
        elif args.command == "status":
            from aisc.cli.commands.container import print_status_text, StatusResult
            sr = StatusResult(
                name=data.get("name", ""),
                exists=data.get("exists", False),
                running=data.get("running", False),
                status=data.get("status", ""),
                image=data.get("image", ""),
                container_id=data.get("container_id", ""),
            )
            print_status_text(sr)
        elif args.command == "stop":
            # --all already printed its batch summary in _cmd_stop — feeding
            # the batch dict to print_stop_text was a KeyError crash (r2 #1)
            if not getattr(args, "all", False):
                from aisc.cli.commands.container import print_stop_text
                print_stop_text(data if isinstance(data, dict) else {})
        elif args.command == "restart":
            from aisc.cli.commands.container import print_restart_text
            print_restart_text(data if isinstance(data, dict) else {})
        elif args.command == "ps":
            from aisc.cli.commands.container import print_ps_text, PsRow
            ps_rows = [PsRow(
                name=r.get("name", ""), label=r.get("label", ""),
                status=r.get("status", ""), running=r.get("running", False),
                image=r.get("image", ""), workspace=r.get("workspace", ""),
                active=r.get("active", False),
            ) for r in (data if isinstance(data, list) else [])]
            print_ps_text(ps_rows)
        elif args.command in ("shell", "switch"):
            # interactive output printed directly by _cmd_*
            pass
        elif args.command == "provider":
            if getattr(args, "provider_command", "") == "current":
                from aisc.cli.commands.provider import print_provider_current_text
                print_provider_current_text(data)
            # set-key: interactive, output already printed by _cmd_*
        elif args.command == "runtime":
            from aisc.cli.commands.runtime import print_runtime_text
            print_runtime_text(getattr(args, "runtime_command", ""), data, errors)
        # maintenance text output is printed in dispatch (scan lines are
        # consumed by installers; cleanup/rebuild print nothing extra).
        elif args.command == "session":
            from aisc.cli.commands.session import print_session_text
            print_session_text(getattr(args, "session_command", ""), data, errors)
        elif args.command == "artifact":
            from aisc.cli.commands.artifact import print_artifact_text
            print_artifact_text(getattr(args, "artifact_command", ""), data, errors)

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
