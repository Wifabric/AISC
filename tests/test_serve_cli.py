"""D-10 (FIX-2 F2-A): the generic `cli` op — one op covers every envelope
command by reusing the one-shot CLI's own dispatch under captured stdio.

In-process tests exercise the op directly via ``_run_op``; one subprocess
test pins the v1.4 ready banner (serve_protocol 4 + home) over real pipes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from aisc.cli.commands import serve as srv  # noqa: E402


def _argv(*items: str) -> list:
    return [sys.executable, "-m", "aisc", *items]


class CliOpInProcessTests(unittest.TestCase):
    """_run_op("cli", ...) plumbing: envelope roundtrip, guards, restores."""

    def _run(self, payload: dict) -> dict:
        return srv._run_op("cli", payload, None)

    def test_version_roundtrip_returns_envelope_triple(self) -> None:
        frame = self._run({"argv": ["version"]})
        self.assertTrue(frame["ok"])
        env = frame["envelope"]
        self.assertEqual(env["meta"]["exit_code"], 0)
        self.assertEqual(env["errors"], [])
        self.assertIn("cli_version", env["data"])

    def test_cli_op_envelope_carries_inner_command_identity(self) -> None:
        """2.1.11 step2 (field fix): the cli op is a transparent passthrough —
        the envelope's meta.command is the INNER argv[0], never "cli".
        Consumers (doctor.rs / cache.rs) validate meta.command; a transport
        that rewrote command identity broke the doctor dialog with
        "unexpected command: cli"."""
        for argv in (["version"], ["doctor"], ["ps"]):
            env = self._run({"argv": argv})["envelope"]
            self.assertEqual(env["meta"]["command"], argv[0], f"{argv}")

    def test_json_format_is_forced_when_omitted(self) -> None:
        # No --format in argv — the op must still speak envelope.
        frame = self._run({"argv": ["version"]})
        self.assertTrue(frame["ok"])
        self.assertIn("envelope", frame)

    def test_deny_interactive_and_streaming_commands(self) -> None:
        for bad in (["run", "./x"], ["shell"], ["switch"], ["serve", "--stdio"],
                    ["build", "-t", "x"], ["session", "open"]):
            frame = self._run({"argv": bad})
            self.assertTrue(frame["ok"])  # CliError -> envelope, not a crash
            self.assertEqual(frame["envelope"]["meta"]["exit_code"], 2)
            self.assertEqual(frame["envelope"]["errors"][0]["code"], "AISC_ERR_USAGE")

    def test_session_captured_ops_allowed_open_still_denied(self) -> None:
        """v2.1.13 批 8 手测根因: `session terminate`/`list` are captured
        one-shot ops the Workbench close path rides over the pooled serve —
        blanket-denying `session` swallowed them (zombie agents + missing
        worklog close). `open` (the streaming surface) stays denied."""
        for op in ("terminate", "list"):
            frame = self._run({"argv": ["session", op]})
            env = frame["envelope"]
            self.assertEqual(env["meta"]["exit_code"], 2)  # argparse: missing args
            self.assertNotIn("cannot run over serve",
                             env["errors"][0]["message"])
        for bad in (["session"], ["session", "open"], ["session", "bogus"]):
            frame = self._run({"argv": bad})
            env = frame["envelope"]
            self.assertEqual(env["meta"]["exit_code"], 2)
            self.assertIn("cannot run over serve",
                          env["errors"][0]["message"])

    def test_cc_switch_tui_denied_envelope_ops_allowed(self) -> None:
        """2.1.11 P1 手测 r6: the bare `cc-switch` is the TUI (denied), but
        the six envelope subcommands must PASS the gate — denying the whole
        command made provider management impossible on remote workspaces."""
        for bad in (["cc-switch"], ["cc-switch", "bogus-op"]):
            frame = self._run({"argv": bad})
            self.assertEqual(frame["envelope"]["meta"]["exit_code"], 2)
            self.assertIn("cannot run over serve",
                          frame["envelope"]["errors"][0]["message"])
        # Past the gate: argparse rejects the missing required args instead —
        # a usage error whose message is NOT the serve denial.
        # b10 (#3 终局): "templates" MUST be in the allowlist — its omission
        # (2.1.12 D-6.8 added the op but never this mirror) silently degraded
        # every manifest fetch to the builtin fallback for two releases.
        for op in ("list", "switch", "fetch-models", "templates"):
            frame = self._run({"argv": ["cc-switch", op]})
            env = frame["envelope"]
            self.assertEqual(env["meta"]["exit_code"], 2)
            self.assertNotIn("cannot run over serve",
                             env["errors"][0]["message"])

    def test_cc_switch_workbench_ops_all_pass_the_gate(self) -> None:
        """D-12 R1: the Workbench drives every provider-data-plane op over the
        pooled serve for remote workspaces (runtime.rs cc_switch_argv + the
        ccSwitchUi store). Each one the UI can reach must pass the gate; the
        preview.3 hand test failed on `routing` because the remote CLI was an
        older build. Expected ops are pinned from the Workbench call sites,
        not from the application module (no tautology)."""
        workbench_ops = (
            "list", "add", "edit", "switch", "delete", "fetch-models",
            "templates", "routing", "new-thread",
        )
        for op in workbench_ops:
            frame = self._run({"argv": ["cc-switch", op]})
            env = frame["envelope"]
            self.assertNotIn(
                "cannot run over serve", env["errors"][0]["message"], op)

    def test_cc_switch_gate_tracks_the_application_op_contract(self) -> None:
        """The allowlist must be DERIVED from
        ``application.cc_switch_provider._OPS``, not a hand-maintained copy:
        b10 (templates) and preview.3 (routing/new-thread) were both mirror
        drift. Adding an op to the data-plane contract must be enough — the
        sentinel op below is allowed by the gate without editing serve.py."""
        import importlib

        from aisc.application import cc_switch_provider as provider

        original = provider._OPS
        sentinel = "r1-sentinel-op"
        try:
            provider._OPS = (*original, sentinel)
            importlib.reload(srv)
            self.assertIn(sentinel, srv._SERVE_CC_SWITCH_OPS)
            frame = self._run({"argv": ["cc-switch", sentinel]})
            self.assertNotIn(
                "cannot run over serve",
                frame["envelope"]["errors"][0]["message"])
        finally:
            provider._OPS = original
            importlib.reload(srv)

    def test_events_and_help_flags_rejected(self) -> None:
        for bad in (["doctor", "--events"], ["ps", "-h"], ["ps", "--help"]):
            frame = self._run({"argv": bad})
            self.assertEqual(frame["envelope"]["meta"]["exit_code"], 2)

    def test_argparse_error_prints_envelope_and_maps_exit_code(self) -> None:
        frame = self._run({"argv": ["definitely-not-a-command"]})
        self.assertTrue(frame["ok"])
        env = frame["envelope"]
        self.assertEqual(env["meta"]["exit_code"], 2)
        self.assertEqual(env["errors"][0]["code"], "AISC_ERR_USAGE")

    def test_empty_argv_is_usage_error(self) -> None:
        frame = self._run({"argv": []})
        self.assertEqual(frame["envelope"]["meta"]["exit_code"], 2)

    def test_run_id_env_is_set_during_and_restored_after(self) -> None:
        # The payload run_id threads into the INNER envelope's meta and the
        # remote's cli_exit log line (via AISC_RUN_ID); the serve result
        # frame wraps a fresh outer envelope, so the marker is asserted at
        # the env layer, not the outer meta.
        marker = "cli-op-run-id-42"
        prev = os.environ.get("AISC_RUN_ID")
        seen = {}

        import aisc.cli.main as main_mod
        from unittest import mock

        real_main = main_mod.main

        def spy(argv):
            seen["env"] = os.environ.get("AISC_RUN_ID")
            return real_main(argv)

        try:
            with mock.patch.object(main_mod, "main", spy):
                self._run({"argv": ["version"], "run_id": marker})
            self.assertEqual(seen.get("env"), marker)
            self.assertEqual(os.environ.get("AISC_RUN_ID"), prev)
        finally:
            if prev is None:
                os.environ.pop("AISC_RUN_ID", None)
            else:
                os.environ["AISC_RUN_ID"] = prev

    def test_stdin_is_swapped_and_restored(self) -> None:
        prev_stdin = sys.stdin
        # version doesn't read stdin; the swap itself must not leak
        self._run({"argv": ["version"], "stdin": ""})
        self.assertIs(sys.stdin, prev_stdin)

    def test_non_envelope_stdout_is_honest_error(self) -> None:
        from unittest import mock
        from aisc.cli import main as main_mod

        with mock.patch.object(main_mod, "main", side_effect=lambda argv: print("hello text")):
            frame = self._run({"argv": ["version"]})
        self.assertTrue(frame["ok"])
        env = frame["envelope"]
        self.assertGreater(env["meta"]["exit_code"], 0)
        self.assertEqual(env["errors"][0]["code"], "AISC_ERR_SERVE_CLI_OUTPUT")

    def test_extensions_parse_errors_keep_the_json_protocol(self) -> None:
        """Bad extension argv must not become an empty captured envelope."""
        cases = (
            ["extensions", "unknown-preview-op"],
            ["extensions", "updates-check"],  # missing runtime
            ["extensions", "updates-check", "--runtime-id", "rid", "--kind", "skills"],
            ["extensions", "list", "--runtime-id", "rid", "--kind", "unknown"],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                frame = self._run({"argv": argv})
                self.assertTrue(frame["ok"])
                env = frame["envelope"]
                self.assertEqual(env["meta"]["command"], "extensions")
                self.assertEqual(env["meta"]["exit_code"], 2)
                self.assertEqual(env["errors"][0]["code"], "AISC_ERR_USAGE")
                self.assertNotIn("non-envelope", env["errors"][0]["message"])

    def test_updates_check_business_failure_then_success_on_same_channel(self) -> None:
        from unittest import mock
        from aisc.domain.models import CliError

        payload = {"argv": ["extensions", "updates-check", "--runtime-id", "rid",
                            "--workspace", "C:/pt/preview-workspace"]}
        data = {"op": "updates-check", "items": [
            {"kind": "skills", "id": "caveman", "status": "unsupported",
             "update_available": False},
        ]}
        with mock.patch("aisc.application.extensions.extensions_call_raw", side_effect=[
            CliError(message="market metadata unavailable", exit_code=1,
                     error_code="AISC_ERR_EXTENSIONS_EXEC_FAILED"), data,
        ]):
            failed = self._run(payload)["envelope"]
            succeeded = self._run(payload)["envelope"]
        self.assertEqual(failed["errors"][0]["code"], "AISC_ERR_EXTENSIONS_EXEC_FAILED")
        self.assertEqual(failed["errors"][0]["message"], "market metadata unavailable")
        self.assertEqual(succeeded["meta"]["exit_code"], 0)
        self.assertEqual(succeeded["data"], data)
        self.assertEqual(self._run({"argv": ["version"]})["envelope"]["errors"], [])


class CliOpSubprocessTests(unittest.TestCase):
    def _spawn(self) -> subprocess.Popen:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.Popen(
            _argv("serve", "--stdio"),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.addCleanup(proc.kill)
        return proc

    def _readline(self, proc: subprocess.Popen) -> dict:
        line = proc.stdout.readline()
        self.assertTrue(line.strip(), "serve closed stdout unexpectedly")
        return json.loads(line)

    def test_v14_banner_has_protocol_four_and_home(self) -> None:
        proc = self._spawn()
        banner = self._readline(proc)
        self.assertEqual(banner["type"], "ready")
        self.assertEqual(banner["serve_protocol"], 4)
        self.assertTrue(banner["home"], "ready banner must carry the remote home path")
        proc.stdin.close()

    def test_cli_op_over_real_pipes(self) -> None:
        proc = self._spawn()
        banner = self._readline(proc)
        proc.stdin.write('{"id":"c1","op":"cli","args":{"argv":["version","--format","json"]}}\n')
        proc.stdin.flush()
        frame = self._readline(proc)
        self.assertEqual(frame["id"], "c1")
        self.assertTrue(frame["ok"])
        self.assertEqual(frame["envelope"]["meta"]["exit_code"], 0)
        data = frame["envelope"]["data"]
        self.assertIn("cli_version", data)
        self.assertEqual(banner["capabilities"], data["capabilities"])
        self.assertEqual(data["capabilities"]["providerSwitch"], "aisc.provider-switch/v1")
        self.assertEqual(data["capabilities"]["providerIsolation"], "aisc.provider-isolation/v1")
        self.assertEqual(data["capabilities"]["providerConfig"], "aisc.provider-config/v1")
        self.assertNotIn("hostProxyForwarding", banner["capabilities"])  # D-213, until T14
        self.assertEqual(data["capabilities"]["networkConfig"], "aisc.network-config/v1")
        self.assertEqual(data["capabilities"]["sessionResume"], "aisc.session-resume/v1")
        self.assertEqual(data["capabilities"]["workspaceMachine"], "aisc.workspace-machine/v1")
        self.assertEqual(data["capabilities"]["conversationPaging"], "aisc.conversation-paging/v1")
        self.assertEqual(data["capabilities"]["conversationInput"], "aisc.conversation-input/v1")
        proc.stdin.close()


if __name__ == "__main__":
    unittest.main()
