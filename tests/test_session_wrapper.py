"""Unit tests for the container-side aisc-session-wrapper (S0.3).

Imports the wrapper as a module and exercises its pure logic directly:
UUID validation, /proc start-ticks parsing, env rebuild, atomic 0600 record
I/O, ``list`` aggregation, and ``terminate`` identity/idempotency. No Docker,
no image build required. The interactive ``open`` spawn path is covered by
tests/integration/docker/test_session_*.py.
"""

import importlib.util
import importlib.machinery
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

_WRAPPER_PATH = Path(__file__).resolve().parents[1] / "container" / "aisc-session-wrapper"

_loader = importlib.machinery.SourceFileLoader("aisc_session_wrapper", str(_WRAPPER_PATH))
_spec = importlib.util.spec_from_loader("aisc_session_wrapper", _loader)
wrapper = importlib.util.module_from_spec(_spec)
_loader.exec_module(wrapper)

RT = "550e8400-e29b-41d4-a716-446655440000"
SID = "660e8400-e29b-41d4-a716-446655440000"

# The wrapper runs inside the Linux container; some logic uses /proc start-ticks
# and POSIX signals (os.killpg). Pure POSIX bits (0600 modes, killpg) work on
# any POSIX host; the /proc start-ticks identity checks only exist on Linux
# (macOS is POSIX but has no /proc). Skip those on non-Linux - Linux CI covers
# them fully.
posix_only = unittest.skipUnless(
    os.name == "posix", "aisc-session-wrapper uses POSIX semantics (container runtime)"
)
linux_only = unittest.skipUnless(
    os.path.isdir("/proc"), "start-ticks identity check reads /proc (Linux container only)"
)


class TestUuidValidation(unittest.TestCase):
    def test_valid(self):
        assert wrapper._is_uuid_v4(SID)
        assert wrapper._is_uuid_v4("f47ac10b-58cc-4372-a567-0e02b2c3d479")

    def test_invalid(self):
        assert not wrapper._is_uuid_v4("not-a-uuid")
        assert not wrapper._is_uuid_v4("../../etc/passwd")
        assert not wrapper._is_uuid_v4("6ba7b810-9dad-11d1-80b4-00c04fd430c8")  # v1
        assert not wrapper._is_uuid_v4("")


@linux_only
class TestStartTicks(unittest.TestCase):
    def test_self_has_start_ticks(self):
        ticks = wrapper._read_start_ticks(os.getpid())
        assert isinstance(ticks, int) and ticks >= 0

    def test_dead_pid_returns_none(self):
        # A very high PID is effectively guaranteed not to exist.
        assert wrapper._read_start_ticks(4_000_000) is None


@linux_only
class TestIdentityMatch(unittest.TestCase):
    def test_matches_self(self):
        assert wrapper._identity_matches(os.getpid(), wrapper._read_start_ticks(os.getpid()))

    def test_mismatch_is_not_live(self):
        # A recorded ticks value that does not match the live process -> not live.
        assert not wrapper._identity_matches(os.getpid(), wrapper._read_start_ticks(os.getpid()) + 1)

    def test_dead_pid_not_live(self):
        assert not wrapper._identity_matches(4_000_000, 123)


class TestRebuildEnv(unittest.TestCase):
    def test_rebuilds_all_four_dirs(self):
        ctx = {
            "claude_config_dir": "/root/app/.claude",
            "codex_config_dir": "/root/app/.codex",
            "cc_switch_config_dir": "/root/app/.cc-switch",
        }
        env = wrapper._rebuild_env(ctx)
        assert env["CLAUDE_CONFIG_DIR"] == "/root/app/.claude"
        assert env["CODEX_CONFIG_DIR"] == "/root/app/.codex"
        assert env["CODEX_HOME"] == "/root/app/.codex"  # derived == CODEX_CONFIG_DIR
        assert env["CC_SWITCH_CONFIG_DIR"] == "/root/app/.cc-switch"

    def test_missing_fields_default_empty(self):
        env = wrapper._rebuild_env({})
        assert env["CLAUDE_CONFIG_DIR"] == ""
        assert env["CODEX_HOME"] == ""


class TestOpenContextCheck(unittest.TestCase):
    def test_open_rejects_context_runtime_id_mismatch(self):
        # The wrapper is a security boundary: a context whose runtime_id does
        # not match the request must be rejected before spawning any agent.
        import argparse
        args = argparse.Namespace(session_id=SID, runtime_id=RT, agent="bash")
        other = "ffffffff-ffff-4fff-8fff-ffffffffffff"
        with patch.object(wrapper, "_load_context", return_value={"runtime_id": other}):
            with self.assertRaises(SystemExit):
                wrapper._cmd_open(args)


class TestRecordIO(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aisc-wrap-io-")
        self.sessions_dir = os.path.join(self.tmp, "sessions")
        patcher = patch.object(wrapper, "SESSIONS_DIR", self.sessions_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_write_read_roundtrip(self):
        rec = {"schema_version": wrapper.SCHEMA_VERSION, "session_id": SID,
               "state": "running", "pid": 123, "start_ticks": 999}
        wrapper._write_record(rec, SID)
        out = wrapper._read_record(SID)
        assert out == rec

    @posix_only
    def test_record_file_is_0600(self):
        wrapper._write_record({"session_id": SID, "state": "running"}, SID)
        path = wrapper._record_path(SID)
        mode = stat.S_IMODE(os.stat(path).st_mode)
        assert mode == 0o600, f"expected 0600, got {oct(mode)}"

    def test_read_missing_returns_none(self):
        assert wrapper._read_record(SID) is None

    def test_no_other_record_corrupted(self):
        # Concurrent sessions must not corrupt each other (per-session tmp files).
        a = {"session_id": "a", "state": "running", "pid": 1}
        b = {"session_id": "b", "state": "running", "pid": 2}
        sid_a, sid_b = SID, "770e8400-e29b-41d4-a716-446655440000"
        wrapper._write_record(a, sid_a)
        wrapper._write_record(b, sid_b)
        assert wrapper._read_record(sid_a) == a
        assert wrapper._read_record(sid_b) == b


class TestList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aisc-wrap-list-")
        self.sessions_dir = os.path.join(self.tmp, "sessions")
        os.makedirs(self.sessions_dir)
        patcher = patch.object(wrapper, "SESSIONS_DIR", self.sessions_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _capture_list(self):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert wrapper._cmd_list(None) == 0
        return json.loads(buf.getvalue())

    def test_empty_dir(self):
        assert self._capture_list() == []

    def test_claude_idle_belongs_to_this_live_process_and_current_conversation(self):
        pid = 412
        native = Path(self.tmp) / "sessions" / f"{pid}.json"
        rec = {"pid": pid, "start_ticks": 999, "conversation_id": RT}
        with patch.object(wrapper, "_load_context", return_value={"claude_config_dir": self.tmp}), \
             patch.object(wrapper, "_identity_matches", return_value=True):
            for native_pid, status, expected in [(pid + 1, "idle", None),
                                                  (pid, "working", False), (pid, "idle", True)]:
                native.write_text(json.dumps({"pid": native_pid, "sessionId": SID, "status": status}))
                observed = dict(rec)
                wrapper._observe_claude_session(observed)
                assert observed.get("native_idle") is expected
                assert observed["conversation_id"] == (RT if expected is None else SID)

    def test_codex_idle_requires_a_completed_turn_in_the_same_open_rollout(self):
        path = Path(self.tmp) / "rollout.jsonl"
        (Path(self.tmp) / "settings.json").write_text('{"unifyCodexSessionHistory": true}')
        for provider in ("openai", "custom", "another"):
            header = {"type": "session_meta", "payload": {"id": SID, "model_provider": provider}}
            for event in ("task_started", "task_complete"):
                tail = {"type": "event_msg", "payload": {"type": event}}
                path.write_text(json.dumps(header) + "\n" + json.dumps(tail) + "\n")
                rec = {}
                wrapper._observe_codex_session(rec, (SID, path), self.tmp)
                assert rec["managed_codex"] == (provider == "custom")
                assert bool(rec.get("legacy_openai")) == (provider == "openai")
                assert rec["native_idle"] == (event == "task_complete")
                rec = {}
                wrapper._observe_codex_session(rec, (RT, path), self.tmp)
                assert "native_idle" not in rec

        (Path(self.tmp) / "settings.json").write_text('{"unifyCodexSessionHistory": false}')
        header["payload"]["model_provider"] = "openai"
        path.write_text(json.dumps(header) + "\n" + json.dumps(tail) + "\n")
        rec = {}
        wrapper._observe_codex_session(rec, (SID, path), self.tmp)
        assert rec["managed_codex"] is False and "legacy_openai" not in rec

    def test_aggregates_records_skips_non_json(self):
        for sid, agent in [(SID, "claude"), ("770e8400-e29b-41d4-a716-446655440000", "bash")]:
            wrapper._write_record({"session_id": sid, "agent": agent, "state": "running"}, sid)
        # A non-JSON file must be skipped, not crash the listing.
        with open(os.path.join(self.sessions_dir, "garbage.json"), "w") as f:
            f.write("{not json")
        out = self._capture_list()
        agents = {r["agent"] for r in out}
        assert agents == {"claude", "bash"}

    @linux_only
    def test_live_new_rollout_overrides_resumed_conversation_id(self):
        """D-23: a resume tab records the resumed id at spawn, but codex can
        mint a NEW rollout in place (`/new`). `list` must report the open
        rollout so deletion protection sees the tab on the new conversation."""
        codex_dir = os.path.join(self.tmp, "codex")
        sessions = os.path.join(codex_dir, "sessions")
        os.makedirs(sessions)
        resumed = "11111111-1111-4111-8111-111111111111"
        minted = "22222222-2222-4222-8222-222222222222"
        rollout = os.path.join(sessions, f"rollout-2026-01-01T00-00-00-{minted}.jsonl")
        Path(rollout).write_text("{}\n", encoding="utf-8")
        ready = os.path.join(self.tmp, "ready")
        # A real process group member holding the rollout fd, exactly what
        # `_codex_rollout_in_group` inspects through /proc.
        child = subprocess.Popen(
            [sys.executable, "-c",
             "import sys, time\n"
             "f = open(sys.argv[1], 'rb')\n"
             "open(sys.argv[2], 'w').close()\n"
             "time.sleep(30)\n", rollout, ready],
            preexec_fn=os.setpgrp,
        )
        self.addCleanup(child.wait, 5)
        self.addCleanup(child.kill)
        deadline = time.time() + 5
        while not os.path.exists(ready) and time.time() < deadline:
            time.sleep(0.01)
        assert os.path.exists(ready), "child never opened the rollout"
        wrapper._write_record({
            "schema_version": wrapper.SCHEMA_VERSION,
            "session_id": SID,
            "agent": "codex",
            "state": "running",
            "pid": child.pid,
            "conversation_id": resumed,
            "start_ticks": wrapper._read_start_ticks(child.pid),
        }, SID)
        with patch.object(wrapper, "_load_context",
                          return_value={"codex_config_dir": codex_dir}):
            out = self._capture_list()
        assert out[0]["conversation_id"] == minted


@linux_only
class TestTerminate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aisc-wrap-term-")
        self.sessions_dir = os.path.join(self.tmp, "sessions")
        os.makedirs(self.sessions_dir)
        patcher = patch.object(wrapper, "SESSIONS_DIR", self.sessions_dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _capture_terminate(self, sid, grace=5.0):
        import argparse, contextlib, io
        args = argparse.Namespace(session_id=sid, runtime_id=RT, grace=grace)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            assert wrapper._cmd_terminate(args) == 0
        return json.loads(buf.getvalue())

    def test_unknown_session_is_not_found(self):
        out = self._capture_terminate(SID)
        assert out["state"] == "exited"
        assert out["reason"] == "not_found"

    def test_already_terminal_is_idempotent(self):
        rec = {"session_id": SID, "state": "exited", "exit_code": 0, "pid": 12345,
               "pgid": 12345, "start_ticks": 1, "reason": "process_exit"}
        wrapper._write_record(rec, SID)
        out = self._capture_terminate(SID)
        # Idempotent: returns the same terminal fact unchanged.
        assert out["state"] == "exited"
        assert out["reason"] == "process_exit"

    def test_identity_mismatch_marks_exited_without_signaling(self):
        # A "running" record whose PID/start-ticks no longer match (dead or reused)
        # must be marked exited WITHOUT sending any signal (no killpg call).
        rec = {"session_id": SID, "state": "running", "pid": 4_000_000,
               "pgid": 4_000_000, "start_ticks": 1, "reason": ""}
        wrapper._write_record(rec, SID)
        with patch("os.killpg") as killpg:
            out = self._capture_terminate(SID)
            killpg.assert_not_called()  # never signal a mismatched identity
        assert out["state"] == "exited"
        assert out["reason"] == "user_close"

    def test_live_session_signals_then_marks_exited(self):
        # Own process as the "live agent": identity matches, so TERM is sent.
        # No sid recorded -> fallback path signals the agent's own pgid.
        me = os.getpid()
        rec = {"session_id": SID, "state": "running", "pid": me,
               "pgid": me,
               "start_ticks": wrapper._read_start_ticks(me), "reason": ""}
        wrapper._write_record(rec, SID)
        sent = []
        with patch("os.killpg", side_effect=lambda p, s: sent.append((p, s))):
            out = self._capture_terminate(SID, grace=0.1)
        assert out["state"] == "exited"
        # At least SIGTERM was sent to the agent's process group.
        assert any(s == wrapper.signal.SIGTERM for _, s in sent)

    def test_signal_targets_spares_session_leader(self):
        """The open wrapper (pgrp == sid) is spared so it can reap the agent;
        the agent's group and job-child groups are signalled."""
        sent = []
        with patch.object(wrapper, "_pgrps_in_session", return_value={167, 173, 174}):
            with patch("os.killpg", side_effect=lambda p, s: sent.append((p, s))):
                wrapper._signal_targets(167, 173, wrapper.signal.SIGTERM)
        pgrps = {p for p, _ in sent}
        assert 173 in pgrps and 174 in pgrps  # agent + job child signalled
        assert 167 not in pgrps  # session leader (open wrapper) spared
        assert all(s == wrapper.signal.SIGTERM for _, s in sent)


class TestCodexResumeOverrides(unittest.TestCase):
    """批 8 手测: `codex resume` revalidates the rollout's recorded provider
    against the current config — after a provider switch it is gone and the
    TUI bootstrap dies. The wrapper pins resume to the ACTIVE provider/model
    read from config.toml (empirical validation 2026-09-21, codex 0.154.0)."""

    def _home(self, tmp: "tempfile.TemporaryDirectory", config: str | None):
        home = Path(tmp) / "codex"
        home.mkdir()
        if config is not None:
            (home / "config.toml").write_text(config, encoding="utf-8")
        return str(home)

    def test_overrides_carry_active_provider_and_model(self):
        config = (
            'model_provider = "deepseek"\nmodel = "deepseek-v4-pro"\n'
            "model_context_window = 1000000\n\n[model_providers.deepseek]\n"
            'name = "deepseek"\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CODEX_HOME": self._home(tmp, config)}):
                argv = wrapper._agent_argv("codex", SID)
        assert argv == (
            "codex",
            [
                "codex",
                "--no-daemon",
                "--no-alt-screen",
                "resume",
                SID,
                "-c",
                "model_provider=deepseek",
                "-c",
                "model=deepseek-v4-pro",
            ],
        )

    def test_no_config_no_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CODEX_HOME": self._home(tmp, None)}):
                assert wrapper._codex_resume_overrides() == []

    def test_shared_official_connection_leaves_identity_to_native_resume(self):
        config = ('model_provider = "custom"\nmodel = "gpt-5.2"\n[model_providers.custom]\n'
                  'name = "OpenAI"\nrequires_openai_auth = true\nsupports_websockets = true\nwire_api = "responses"\n')
        with tempfile.TemporaryDirectory() as tmp:
            home = self._home(tmp, config)
            assert wrapper._codex_resume_overrides(home) == ["-c", "model=gpt-5.2"]

    def test_keys_missing_from_config_passes_nothing(self):
        # Absent keys = config stays the source of truth; guessing (e.g. an
        # "openai" default) could point the resume somewhere the user never
        # configured.
        config = '[model_providers.custom]\nname = "custom"\n'
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CODEX_HOME": self._home(tmp, config)}):
                assert wrapper._codex_resume_overrides() == []

    def test_table_scoped_lookalikes_do_not_leak_into_top_level(self):
        # The regex fallback splits at the first `[` — a `[tools]` section
        # defining its own `model = "..."` must not be picked up.
        config = 'model_provider = "deepseek"\n[tools]\nmodel = "not-the-model"\n'
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CODEX_HOME": self._home(tmp, config)}):
                argv = wrapper._codex_resume_overrides()
        assert "model=not-the-model" not in argv

    def test_new_codex_uses_terminal_scrollback_and_claude_is_unchanged(self):
        assert wrapper._agent_argv("codex", None)[1] == ["codex", "--no-daemon", "--no-alt-screen"]
        assert wrapper._agent_argv("claude", SID)[1] == ["claude", "--resume", SID]

    def test_claude_fork_flag_and_codex_rejection(self):
        assert wrapper._agent_argv("claude", SID, True)[1] == [
            "claude", "--resume", SID, "--fork-session",
        ]
        with self.assertRaises(ValueError):
            wrapper._agent_argv("codex", SID, True)


class TestSystemProxyEnv(unittest.TestCase):
    """b22b: new sessions get http_proxy from the container system-proxy toggle.

    The state file is read at env-rebuild time (per new session), so turning
    the toggle off never leaks into a session that is already running and a
    later ON takes effect for the next session only.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="aisc-wrap-proxy-")
        self.state = os.path.join(self.tmp, "system-proxy")
        patcher = patch.object(wrapper, "SYSTEM_PROXY_STATE", self.state)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_on_injects_all_proxy_variables(self):
        Path(self.state).write_text("on\n")
        env = wrapper._rebuild_env({})
        assert env["http_proxy"] == "http://127.0.0.1:7890"
        assert env["https_proxy"] == "http://127.0.0.1:7890"
        assert env["all_proxy"] == "http://127.0.0.1:7890"

    def test_off_strips_inherited_proxy_variables(self):
        Path(self.state).write_text("off\n")
        inherited = {k: "http://stale:1" for k in ("http_proxy", "https_proxy", "all_proxy")}
        with patch.dict(os.environ, inherited):
            env = wrapper._rebuild_env({})
        for key in ("http_proxy", "https_proxy", "all_proxy"):
            assert key not in env

    def test_missing_state_file_means_off(self):
        env = wrapper._rebuild_env({})
        assert "http_proxy" not in env


if __name__ == "__main__":
    unittest.main()
