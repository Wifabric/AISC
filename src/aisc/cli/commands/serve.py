"""``aisc serve`` — the long-lived remote channel (2.1.10 R1/R2, D-7/D-8).

The Workbench (or any client) reaches a remote machine's aisc CLI over SSH
by spawning ``ssh <alias> aisc serve --stdio``: the serve process then speaks
newline-delimited JSON frames on stdio — the same "authenticated transport
is the SSH session" model as VS Code Remote-SSH. There is deliberately NO
token and NO listening socket in stdio mode (D-7); a future TCP mode must
re-open that decision.

Frame protocol v1.1 (docs/plans/2.1.10-dev-plans/r2-remote-sessions.md §2):

    serve -> client   {"type":"ready","serve_protocol":1,"cli_version":...}
    client -> serve   {"id":"u1","op":"version","args":[...]}
    serve -> client   {"id":"u1","type":"result","ok":true,"envelope":{...}}
    serve -> client   {"type":"log","level":"info","line":"..."}

    R2 PTY stream frames (D-8):
    client -> serve   {"id":"u2","op":"session.open","args":{...}}
    serve -> client   result frame, then stream frames for that sid:
    client -> serve   {"type":"pty.input","sid":...,"data":"<b64>"}
    client -> serve   {"type":"pty.resize","sid":...,"cols":80,"rows":24}
    client -> serve   {"type":"pty.kill","sid":...}
    serve -> client   {"type":"pty.output","sid":...,"data":"<b64>"}
    serve -> client   {"type":"pty.exit","sid":...,"exit_code":0}

Lifecycle: stdin EOF, SIGINT or SIGTERM ends the loop (in-flight request is
allowed up to 3s to finish, every live PTY is killed). Malformed lines and
unknown ops answer with an error result frame — the process never dies from
bad input.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import io
import json
import os
import signal
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from aisc.application.cc_switch_provider import _OPS as _CC_SWITCH_PROVIDER_OPS
from aisc.cli.output import build_envelope
from aisc.domain.models import CliError, WORKBENCH_CAPABILITIES

#: Wire protocol version. Human labels v1.1 (PTY) / v1.2 (fs.*) were additive
#: while the field stayed 1; v1.4 (PTY stream timeout/EINTR fix + session fork semantics)
#: BUMPS the field to 4 and drops cross-version compatibility by ruling —
#: both ends ship from one repo, a mismatch is a hard client-side error
#: ("upgrade the remote aisc"), never a silent per-op-ssh fallback.
SERVE_PROTOCOL = 4

#: Grace period for an in-flight op when the loop is asked to stop (s).
SHUTDOWN_GRACE_SECONDS = 3.0

#: Initial pty size for session.open when the client did not send one.
DEFAULT_COLS = 80
DEFAULT_ROWS = 24


def _frame(line: str) -> str:
    # 2.1.11 step2 (field forensics): the wire is JSON-lines read by a Rust
    # client with a STRICT UTF-8 reader. `ensure_ascii=False` wrote real CJK
    # through the locale encoder — GBK on zh-CN Windows — and the resident
    # reader died on the first invalid byte ("stream did not contain valid
    # UTF-8"), tearing the session down (doctor's "Not Linux —" message was
    # the trigger). ASCII-escape everything: pure-ASCII frames are immune to
    # any locale, and \uXXXX escapes parse identically on every client (old
    # and new interop in both directions). CJK-heavy frames grow ~3x —
    # irrelevant at control-plane sizes. (One-shot envelope writers kept
    # ensure_ascii=True all along; serve was the outlier.)
    return json.dumps(line, ensure_ascii=True, separators=(",", ":"))


# -- PTY registry (R2, D-8) -----------------------------------------------------


class PtyEntry:
    """One live exec TTY owned by this serve process."""

    def __init__(self, sid: str, handle: Any, runtime: "ServeRuntime") -> None:
        self.sid = sid
        self.handle = handle
        self.runtime = runtime
        self.waiter = threading.Thread(target=self._wait, daemon=True)

    def start(self) -> None:
        self.waiter.start()

    def _wait(self) -> None:
        try:
            code = self.handle.wait_exit()
        except Exception as exc:  # noqa: BLE001 — exit frame carries the failure
            self.runtime._emit({"type": "pty.exit", "sid": self.sid,
                                "error": f"{type(exc).__name__}: {exc}"})
            return
        self.runtime._emit({"type": "pty.exit", "sid": self.sid,
                            "exit_code": code})
        self.runtime._forget_pty(self.sid)


class ServeRuntime:
    """Everything the loop + pump threads share: the serialized stdout
    writer (frames from the main loop AND from every PTY pump thread ride
    one lock) and the live-PTY registry."""

    def __init__(self, stdout: Any) -> None:
        self._stdout = stdout
        self._write_lock = threading.Lock()
        self._ptys: Dict[str, PtyEntry] = {}
        self._pty_lock = threading.Lock()
        # R3 (D-9): lazy-created watchdog registry; fs.watch fails cleanly
        # where watchdog is unavailable.
        from aisc.cli.commands.serve_fs import WatchRegistry

        self.fs_watches = WatchRegistry(self._emit)

    def _emit(self, frame: Dict[str, Any]) -> None:
        payload = (_frame(frame) + "\n").encode("ascii")
        with self._write_lock:
            # Windows OpenSSH + PyInstaller can expose a TextIO whose flush()
            # does not drain its internal buffer to the SSH pipe (b12 field
            # evidence: the ready banner appeared only when stdin EOF killed
            # serve). Write frames through the real OS descriptor; StringIO
            # test doubles fall back to the ordinary text path.
            try:
                fd = self._stdout.fileno()
            except (AttributeError, OSError, ValueError):
                fd = None
            if fd is None:
                self._stdout.write(payload.decode("ascii"))
                self._stdout.flush()
                return
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("serve stdout pipe made no progress")
                view = view[written:]

    def _on_output(self, sid: str) -> Callable[[bytes], None]:
        def push(chunk: bytes) -> None:
            self._emit({
                "type": "pty.output",
                "sid": sid,
                "data": base64.b64encode(chunk).decode("ascii"),
            })
        return push

    def register_pty(self, sid: str, handle: Any) -> None:
        entry = PtyEntry(sid, handle, self)
        with self._pty_lock:
            self._ptys[sid] = entry
        entry.start()

    def _forget_pty(self, sid: str) -> None:
        with self._pty_lock:
            self._ptys.pop(sid, None)

    def pty(self, sid: str) -> Optional[Any]:
        with self._pty_lock:
            return self._ptys.get(sid)

    def pty_input(self, sid: str, data_b64: str) -> Optional[str]:
        entry = self.pty(sid)
        if entry is None:
            return f"unknown sid {sid!r}"
        try:
            entry.handle.write(base64.b64decode(data_b64))
        except Exception as exc:  # noqa: BLE001
            return f"{type(exc).__name__}: {exc}"
        return None

    def pty_resize(self, sid: str, cols: int, rows: int) -> Optional[str]:
        entry = self.pty(sid)
        if entry is None:
            return f"unknown sid {sid!r}"
        try:
            entry.handle.resize((int(cols), int(rows)))
        except Exception as exc:  # noqa: BLE001
            return f"{type(exc).__name__}: {exc}"
        return None

    def pty_kill(self, sid: str) -> None:
        entry = self.pty(sid)
        if entry is not None:
            entry.handle.kill()
            self._forget_pty(sid)

    def kill_all(self) -> None:
        with self._pty_lock:
            entries = list(self._ptys.values())
            self._ptys.clear()
        for entry in entries:
            try:
                entry.handle.kill()
            except Exception:  # noqa: BLE001
                pass


# -- op dispatch ----------------------------------------------------------------
#
# Ops map straight onto the same application-layer code paths the one-shot
# CLI commands use (never argparse); each returns (data, exit_code, errors).
# serve ALWAYS answers with an envelope — stdout carries nothing else.


def _op_version(args: argparse.Namespace, payload: Dict[str, Any],
                runtime: ServeRuntime) -> Tuple[Any, int, List[Dict[str, Any]]]:
    from aisc.cli.main import _cmd_version

    return _cmd_version(args).to_dict(), 0, []


def _op_doctor(args: argparse.Namespace, payload: Dict[str, Any],
               runtime: ServeRuntime) -> Tuple[Any, int, List[Dict[str, Any]]]:
    from aisc.cli.main import _cmd_doctor

    data, report = _cmd_doctor(args, effective_format="json")
    # doctor's own exit code (0 ok / 3 docker-unavailable) rides the envelope
    # exactly as the one-shot CLI reports it.
    return data, report.exit_code, []


def _op_ps(args: argparse.Namespace, payload: Dict[str, Any],
           runtime: ServeRuntime) -> Tuple[Any, int, List[Dict[str, Any]]]:
    from aisc.cli.main import _cmd_ps

    return _cmd_ps(args, effective_format="json")


#: Commands that must never run inside serve's `cli` op (D-10): interactive /
#: TUI / streaming / self-referential — they would block the serial op loop
#: or capture the transport itself. PTY entry rides its own session.open op;
#: build stays on its per-op ssh event stream.
_SERVE_CLI_DENY = frozenset({
    "serve",             # recursion
    "run",               # interactive exec
    "shell",             # docker exec -it
    "switch",            # TUI
    "build",             # long streaming op (own channel)
    "wizard",            # interactive
})

#: v2.1.13 批 8 手测根因修复: `session` used to be blanket-denied, which
#: silently swallowed the Workbench's close-tab terminate (close_session
#: rides the pooled serve cli op; the deny error was best-effort-dropped)
#: — in-container agents survived as zombies, the worklog close hook never
#: ran, and codex kept its conversation lock ("open in another app" on
#: resume). Captured one-shot subcommands are safe over the serial loop;
#: `open` (the streaming interactive surface) stays denied — PTY entry
#: rides its own session.open op.
_SERVE_SESSION_OPS = frozenset({"terminate", "list"})

#: 2.1.11 P1 手测 r6: the bare `cc-switch` IS a TUI, but the workbench
#: Provider tab drives the ENVELOPE subcommands over serve for remote
#: workspaces — denying the whole command made provider management
#: remote-impossible ('cc-switch' cannot run over serve). The allowlist is
#: DERIVED from application/cc_switch_provider._OPS: every data-plane op is
#: a captured one-shot by design, and a hand-maintained mirror drifted twice
#: (b10 templates, then preview.3 routing/new-thread). Anything outside the
#: contract (bare TUI, unknown argv) stays denied — default-deny keeps the
#: serial op loop safe.
_SERVE_CC_SWITCH_OPS = frozenset(_CC_SWITCH_PROVIDER_OPS)


def _op_cli(args: argparse.Namespace, payload: Dict[str, Any],
            runtime: ServeRuntime) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """D-10 generic control-plane op: run one non-interactive CLI argv
    in-process and return its envelope's (data, exit_code, errors).

    Reuses the one-shot CLI's own dispatch (``main``) under captured
    stdio — one op covers every envelope command, zero per-command
    registration. Frame transport is unaffected by the capture: the loop
    and PTY drains write through the ``ServeRuntime``'s cached stdout
    handle, not the rebound ``sys.stdout``.
    """
    from aisc.cli.main import main as _cli_main, _detect_json_format

    argv = [str(a) for a in (payload.get("argv") or [])]
    if not argv:
        raise CliError(message="cli op requires a non-empty argv",
                       exit_code=2, error_code="AISC_ERR_USAGE")
    if argv[0] in _SERVE_CLI_DENY or (
        argv[0] == "cc-switch"
        and (len(argv) < 2 or argv[1] not in _SERVE_CC_SWITCH_OPS)
    ) or (
        argv[0] == "session"
        and (len(argv) < 2 or argv[1] not in _SERVE_SESSION_OPS)
    ):
        raise CliError(
            message=f"'{argv[0]}' cannot run over serve (interactive, "
                    f"streaming or self-referential)",
            exit_code=2, error_code="AISC_ERR_USAGE",
            hint="PTY sessions ride session.open; build keeps its ssh stream")
    if "--events" in argv or "-h" in argv or "--help" in argv:
        raise CliError(message="cli op rejects --events/-h/--help argv",
                       exit_code=2, error_code="AISC_ERR_USAGE")
    # The op contract is the JSON envelope — force it for callers that
    # omitted --format (same detector the one-shot CLI uses pre-parse).
    if not _detect_json_format(argv):
        argv = [*argv, "--format", "json"]

    stdin_text = payload.get("stdin")
    # CLI commands may read either text or stdin.buffer. Both views must
    # contain only this frame's payload, with original line endings intact.
    body = stdin_text.encode("utf-8") if isinstance(stdin_text, str) else b""
    run_id = payload.get("run_id")
    prev_run_id = os.environ.get("AISC_RUN_ID")
    if isinstance(run_id, str) and run_id:
        os.environ["AISC_RUN_ID"] = run_id

    buf = io.StringIO()
    code = 0
    prev_stdin = sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO(body), encoding="utf-8", newline="")
    try:
        with contextlib.redirect_stdout(buf):
            try:
                _cli_main(argv)
            except SystemExit as exc:  # argparse errors print + exit
                code = exc.code if isinstance(exc.code, int) else (0 if not exc.code else 2)
    finally:
        sys.stdin = prev_stdin
        if prev_run_id is None:
            os.environ.pop("AISC_RUN_ID", None)
        else:
            os.environ["AISC_RUN_ID"] = prev_run_id

    text = buf.getvalue().strip()
    if text:
        try:
            env = json.loads(text)
            meta = env.get("meta") or {}
            errors = list(env.get("errors") or [])
            return (env.get("data"), int(meta.get("exit_code", code)), errors)
        except ValueError:
            pass
    raise CliError(
        message=f"cli op got non-envelope output: {text[:200]!r}",
        exit_code=code or 2, error_code="AISC_ERR_SERVE_CLI_OUTPUT")


def _op_session_open(args: argparse.Namespace, payload: Dict[str, Any],
                     runtime: ServeRuntime) -> Tuple[Any, int, List[Dict[str, Any]]]:
    """R2 (D-8): open one exec TTY as a stream; result frame reports the
    exec establishment, then pty.output/exit stream frames follow."""
    from aisc.adapters.docker_ import RealDockerExecutor
    from aisc.adapters.docker_gateway import create_docker_gateway
    from aisc.application.session import build_session_exec
    from aisc.cli.commands.session import _resolve_workspace_and_registry

    runtime_id = str(payload.get("runtime_id") or "")
    session_id = str(payload.get("session_id") or "")
    agent = str(payload.get("agent") or "")
    workspace = payload.get("workspace")
    resume = payload.get("resume_conversation_id")
    fork_session = payload.get("fork_session") is True

    # Resolution/validation speaks the DockerExecutor interface (run_captured
    # etc. — RealDockerExecutor, docker CLI); the PTY stream is SDK-only
    # (exec_resize, G-02). Two objects, two contracts.
    executor = RealDockerExecutor()
    gateway = create_docker_gateway("auto")
    registry_root = _resolve_workspace_and_registry(
        workspace if isinstance(workspace, str) and workspace else None
    )[1]

    container, docker_argv, env = build_session_exec(
        runtime_id=runtime_id,
        session_id=session_id,
        agent=agent,
        executor=executor,
        registry_root=registry_root,
        resume_conversation_id=resume if isinstance(resume, str) else None,
        fork_session=fork_session,
        working_directory=payload.get("working_directory"),
        workspace=workspace if isinstance(workspace, str) else None,
    )

    cols = int(payload.get("cols") or DEFAULT_COLS)
    rows = int(payload.get("rows") or DEFAULT_ROWS)
    handle = gateway.open_pty_stream(
        container, docker_argv, env=env,
        on_output=runtime._on_output(session_id), initial_size=(cols, rows),
    )
    runtime.register_pty(session_id, handle)
    return {"session_id": session_id, "agent": agent, "container": container}, 0, []


OPS: Dict[str, Callable[..., Tuple[Any, int, List[Dict[str, Any]]]]] = {
    "version": _op_version,
    "doctor": _op_doctor,
    "ps": _op_ps,
    "session.open": _op_session_open,
    "cli": _op_cli,
}

# R3 (D-9): the remote-authoritative file plane rides the same serve session.
from aisc.cli.commands.serve_fs import OPS as _FS_OPS  # noqa: E402

OPS.update(_FS_OPS)

#: Ops that may not run while another op is executing — R1 is strictly
#: serial; the ``id`` field already exists so a concurrent executor can be
#: introduced later without a protocol change.


def _run_op(op: str, payload: Dict[str, Any], runtime: ServeRuntime) -> Dict[str, Any]:
    """Execute one op and wrap it in a result frame (never raises)."""
    ns = argparse.Namespace(aisc_root=None)
    handler = OPS.get(op)
    if handler is None:
        return {
            "id": None,
            "type": "result",
            "ok": False,
            "error": f"unknown op {op!r} (known: {', '.join(sorted(OPS))})",
        }

    def _command_name() -> str:
        """2.1.11 step2 (field fix): the ``cli`` op is a TRANSPARENT
        passthrough — the envelope's command identity is the INNER command
        (argv[0]), never the op name. Consumers validate ``meta.command``
        (doctor/cache expect "doctor", "ps", ...); the transport must not
        rewrite command identity. Symptom before: the doctor dialog died
        with "unexpected command: cli"."""
        if op == "cli":
            argv = [str(a) for a in (payload.get("argv") or [])]
            if argv:
                return argv[0]
        return op

    try:
        # Uniform handler signature (ns, payload, runtime) — R2's stream ops
        # need the payload dict and the PTY registry; plain ops ignore them.
        data, exit_code, errors = handler(ns, payload, runtime)
        envelope = build_envelope(command=_command_name(), exit_code=exit_code,
                                  version=_cli_version(), data=data, errors=errors)
        return {"id": None, "type": "result", "ok": True, "envelope": envelope}
    except CliError as exc:
        envelope = build_envelope(
            command=_command_name(),
            exit_code=exc.exit_code,
            version=_cli_version(),
            errors=[{
                "code": exc.error_code,
                "message": exc.message,
                **({"hint": exc.hint} if exc.hint else {}),
            }],
        )
        return {"id": None, "type": "result", "ok": True, "envelope": envelope}
    except NotImplementedError as exc:
        # PTY transport on a CLI-only backend: an honest refusal, not a crash.
        return {
            "id": None,
            "type": "result",
            "ok": False,
            "error": str(exc),
        }
    except Exception as exc:  # noqa: BLE001 — serve must survive bad ops
        return {
            "id": None,
            "type": "result",
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _cli_version() -> str:
    from aisc import __version__

    return __version__


def _installed_pkg_mtime() -> float:
    """mtime of the running ``aisc`` package's ``__init__.py`` (0 on failure).

    U-12: ``pip install -U`` rewrites every package file on disk, so this
    jumps even when the version string is unchanged (the CLI line is
    independently versioned). The serve loop compares it to a boot snapshot
    to detect a disk upgrade and shed stale code without a manual restart.
    """
    import aisc
    try:
        return os.stat(aisc.__file__).st_mtime
    except (OSError, AttributeError):
        return 0.0


def _reexec_serve() -> None:
    """Re-exec the serve entry point with the same argv (same stdio).

    ``os.execvp`` re-resolves ``argv[0]`` on PATH, so the freshly installed
    console script — and the ``aisc`` package it imports — is picked up. The
    Rust reader already ignores a mid-session re-banner (serve.rs treats a
    second ``ready`` as noise), so this reads as a harmless re-handshake.
    Never returns on success.
    """
    try:
        os.execvp(sys.argv[0], sys.argv)
    except OSError:
        # argv[0] not on PATH (tests / unusual spawn): keep serving stale
        # code rather than crash the op loop.
        pass


def cmd_serve(args: argparse.Namespace) -> int:
    """Entry point. Only ``--stdio`` is supported — the TCP transport needs
    its own security ruling (D-7) and does not exist."""
    if not getattr(args, "stdio", False):
        from aisc.domain.models import CliError as _CE

        raise _CE(
            message="serve requires --stdio (the only transport in this version)",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
            hint="Remote callers spawn: ssh <host> aisc serve --stdio",
        )
    # b12: neither frozen TextIO handle may be reconfigured: on Windows
    # PyInstaller over SSH either reconfigure call can block until EOF.
    # Input is decoded from its binary buffer; output uses ServeRuntime's
    # low-level descriptor writer below.
    return _serve_loop(sys.stdin, sys.stdout)


#: Seconds the serve idles between staleness probes when no frame is in
#: flight (U-12). One stat + select per window is negligible for a control
#: plane; keeps the first post-upgrade command on new code.
_STALE_POLL_SECONDS = 1.0


def _read_stdin_line(stdin: Any) -> str:
    """Read one serve frame as UTF-8, bypassing a locale TextIO wrapper.

    b12 fixed the blocking half of frozen Windows SSH stdio but accidentally
    left ``readline()`` on the TextIO object. That decoder can be cp1252 with
    surrogateescape, turning inbound CJK JSON into mojibake/surrogates before
    ``json.loads`` ever runs. The binary buffer owns the byte stream; StringIO
    test doubles keep the text path.
    """
    buffer = getattr(stdin, "buffer", None)
    if buffer is None:
        return stdin.readline()
    raw = buffer.readline()
    return raw.decode("utf-8")


def _maybe_reexec_stale(boot_mtime: float) -> bool:
    """Re-exec the serve when a disk upgrade is detected (U-12).

    Returns True when a re-exec was attempted (installed package newer than
    the boot snapshot), False otherwise. ``_reexec_serve`` never returns on
    success, so True here means execvp failed — the caller should stop
    re-attempting until the next upgrade.
    """
    if _installed_pkg_mtime() > boot_mtime:
        _reexec_serve()
        return True
    return False


def _spawn_stale_watcher(boot_mtime: float, stop: Dict[str, Any]) -> None:
    """U-12: a daemon thread re-execs the serve if a disk upgrade lands while
    the main loop is blocked in ``readline``. (Select+readline would corrupt
    the buffered reader's already-read-ahead lines; a background thread leaves
    the read path untouched. Replacing the process from another thread is safe
    — exec is process-wide.)"""
    def watch() -> None:
        while not stop["flag"]:
            time.sleep(_STALE_POLL_SECONDS)
            if stop["flag"]:
                return
            if _maybe_reexec_stale(boot_mtime):
                return  # re-exec'd, or execvp failed — either way stop

    threading.Thread(target=watch, daemon=True, name="serve-stale-watcher").start()


def _serve_loop(stdin: Any, stdout: Any) -> int:
    from aisc import __version__

    stop = {"flag": False}
    runtime = ServeRuntime(stdout)

    def _stop(_sig: int, _frm: Any = None) -> None:
        stop["flag"] = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _stop)
        except ValueError:
            pass  # non-main thread (tests): signals unavailable, EOF still ends us

    # Ready banner — the client's version-pairing handshake (VS Code's
    # commit-match equivalent): it can refuse the connection before any op.
    # `home` (v1.3) anchors the remote-side directory browser (F2-B).
    runtime._emit({
        "type": "ready",
        "serve_protocol": SERVE_PROTOCOL,
        "capabilities": WORKBENCH_CAPABILITIES,
        "cli_version": __version__,
        "home": os.path.expanduser("~"),
    })

    boot_mtime = _installed_pkg_mtime()
    # U-12: watch for a disk upgrade in the background, so a pip install -U
    # during idle is re-exec'd BEFORE the next command — the main loop blocks
    # in readline and can't detect it itself. The client's reader ignores the
    # re-banner.
    _spawn_stale_watcher(boot_mtime, stop)

    while not stop["flag"]:
        line = _read_stdin_line(stdin)
        if not line:  # EOF — the ssh session went away
            break
        line = line.strip()
        if not line:
            continue
        frame_in: Dict[str, Any]
        try:
            frame_in = json.loads(line)
            if not isinstance(frame_in, dict):
                raise ValueError("frame must be a JSON object")
        except ValueError as exc:
            runtime._emit({"id": None, "type": "result", "ok": False,
                           "error": f"bad frame: {exc}"})
            continue

        ftype = frame_in.get("type")

        # Stream-control frames (R2): fast, no result frame.
        if ftype == "pty.input":
            err = runtime.pty_input(str(frame_in.get("sid") or ""),
                                    str(frame_in.get("data") or ""))
            if err:
                runtime._emit({"type": "log", "level": "error", "line": err})
            continue
        if ftype == "pty.resize":
            err = runtime.pty_resize(str(frame_in.get("sid") or ""),
                                     frame_in.get("cols") or DEFAULT_COLS,
                                     frame_in.get("rows") or DEFAULT_ROWS)
            if err:
                runtime._emit({"type": "log", "level": "error", "line": err})
            continue
        if ftype == "pty.kill":
            runtime.pty_kill(str(frame_in.get("sid") or ""))
            continue

        # Request frame: {"id", "op", "args"} — args is the payload dict.
        op = frame_in.get("op")
        if not isinstance(op, str):
            runtime._emit({"id": frame_in.get("id"), "type": "result", "ok": False,
                           "error": "frame requires a string 'op'"})
            continue
        payload = frame_in.get("args")
        if not isinstance(payload, dict):
            payload = {}
        response = _run_op(op, payload, runtime)
        response["id"] = frame_in.get("id")
        runtime._emit(response)

    runtime.kill_all()
    runtime.fs_watches.shutdown()
    return 0


def print_serve_text(subcommand: str, data: Any, errors: list) -> None:  # pragma: no cover
    """Text rendering for serve is intentionally minimal: serve is a machine
    protocol (RFC-adjacent); the interactive CLI should not reach here."""
    print(json.dumps({"data": data, "errors": errors}, ensure_ascii=False))
