"""Stage 8d: the in-container provider adapter (aisc.cc-switch-provider/v1).

Hermetic: the cc-switch CLI is faked (argv+stdin recorded, or a SQLite-backed
fake that REALLY writes the temp DB so concurrency is exercised for real);
the DB is a temp cc-switch.db; secrets must never appear in any envelope.
"""

from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import io
import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from unittest import mock
from contextlib import closing, contextmanager, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_PATH = ROOT / "container" / "aisc-cc-provider"

# The adapter ships without a .py suffix (installed as an executable); load
# it explicitly via SourceFileLoader.
_loader = SourceFileLoader("aisc_cc_provider_adapter", str(ADAPTER_PATH))
_spec = importlib.util.spec_from_loader("aisc_cc_provider_adapter", _loader)
assert _spec and _spec.loader
A = importlib.util.module_from_spec(_spec)
_loader.exec_module(A)

CLAUDE_ENV = {
    "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
    "ANTHROPIC_MODEL": "deepseek-v4-pro[1m]",
    "ANTHROPIC_AUTH_TOKEN": "sk-live-abcdef123456",
}


def create_db(dir_path: Path):
    conn = sqlite3.connect(dir_path / "cc-switch.db")
    conn.execute(
        "CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT, "
        "settings_config TEXT, website_url TEXT, category TEXT, created_at INTEGER, "
        "sort_index INTEGER, notes TEXT, icon TEXT, icon_color TEXT, meta TEXT, "
        "is_current INTEGER, in_failover_queue INTEGER)"
    )
    conn.execute("CREATE TABLE proxy_config (app_type TEXT PRIMARY KEY, auto_failover_enabled INTEGER)")
    conn.commit()
    conn.close()


def seed_provider(dir_path: Path, pid: str, env: dict, *, is_current=False,
                  name=None, agent="claude", settings=None, meta=None,
                  notes="", website_url="https://x", icon="", icon_color=""):
    if settings is None:
        raw = json.dumps({"env": env})
    elif isinstance(settings, str):
        raw = settings
    else:
        raw = json.dumps(settings)
    conn = sqlite3.connect(dir_path / "cc-switch.db")
    try:
        conn.execute(
            "INSERT INTO providers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, agent, name or pid, raw,
             website_url, "custom", 1, 0, notes or "",
             icon or None, icon_color or None,
             json.dumps(meta or {}),
             1 if is_current else 0, 0),
        )
        conn.commit()
    finally:
        conn.close()


def stored_settings(dir_path: Path, pid: str, agent: str = "claude") -> dict:
    """Read a provider row's settings_config straight from the temp DB."""
    conn = sqlite3.connect(dir_path / "cc-switch.db")
    try:
        raw = conn.execute(
            "SELECT settings_config FROM providers WHERE id = ? AND app_type = ?",
            (pid, agent),
        ).fetchone()[0]
    finally:
        conn.close()
    return json.loads(raw)


class FakeCall:
    def __init__(self, args, stdin_text):
        self.args = args
        self.stdin_text = stdin_text


class RecordingCli:
    """Replayable fake: routes add/delete/switch to a handler list."""

    def __init__(self):
        self.calls: list[FakeCall] = []
        self.fail_on: dict[str, str] = {}  # substring of argv -> error
        self.stub: str | None = None  # IDEA-5 tests: canned stdout

    def stub_stdout(self, text: str) -> None:
        self.stub = text

    def __call__(self, args, stdin_text, secrets):
        call = FakeCall(list(args), stdin_text)
        self.calls.append(call)
        for marker, message in self.fail_on.items():
            if marker in " ".join(args):
                return subprocess.CompletedProcess(args, 1, stdout="", stderr=message)
        stdout = self.stub if self.stub is not None else \
            "Switched to provider 'x'\n✓ ok (API Key: sk-leak)"
        return subprocess.CompletedProcess(args, 0, stdout=stdout, stderr="")

    def argv(self) -> list[list[str]]:
        return [c.args for c in self.calls]


class AdapterTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        create_db(self.dir)
        self._env = {"CC_SWITCH_CONFIG_DIR": str(self.dir),
                     "CODEX_CONFIG_DIR": str(self.dir)}
        self._patcher = mock.patch.dict("os.environ", self._env, clear=False)
        self._patcher.start()
        self.addCleanup(self._patcher.stop)
        self.enterContext(mock.patch.object(A.codex_home, "RUNTIME_ROOT", self.dir))
        self.cli = RecordingCli()
        self._orig_cli = A.run_cli
        A.run_cli = self.cli
        self.addCleanup(setattr, A, "run_cli", self._orig_cli)
        # Detached workers outlive a fixture and may run an unrelated installed
        # adapter. Record the spawn here; real subprocesses run in the CLI replay.
        self.enterContext(mock.patch.object(A.subprocess, "Popen"))
        # The pty path uses the raw runner (no automatic cc-switch prefix);
        # route it through the same recorder.
        self._orig_raw = A.run_raw
        A.run_raw = lambda argv, inp, _cli=self.cli: _cli(argv, inp, [])
        self.addCleanup(setattr, A, "run_raw", self._orig_raw)

    def _install_show_cli(self, show_stdout_fn):
        def fake_cli(args, stdin_text, secrets):
            call = FakeCall(list(args), stdin_text)
            self.cli.calls.append(call)
            stdout = show_stdout_fn(args) or (
                "Switched to provider 'x'\n✓ ok")
            return subprocess.CompletedProcess(args, 0, stdout=stdout,
                                               stderr="")
        A.run_cli = fake_cli

    def _install_dance_cli(self):
        """RecordingCli whose provider-add ALSO inserts the row into the
        sqlite db (the real CLI would), so delete-re-add dances are
        observable via op_list. PP (D-12) tests assert on views."""
        def fake_cli(args, stdin_text, secrets):
            call = FakeCall(list(args), stdin_text)
            self.cli.calls.append(call)
            joined = " ".join(args)
            if "provider" in joined and " add" in joined:
                agent = args[args.index("-a") + 1]
                pid = args[args.index("--id") + 1]
                name = args[args.index("--name") + 1]
                conn = sqlite3.connect(self.dir / "cc-switch.db")
                try:
                    conn.execute(
                        "INSERT INTO providers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (pid, agent, name, stdin_text or "{}",
                         "", "custom", 1, 99, "", None, None, "{}", 0, 0),
                    )
                    conn.commit()
                finally:
                    conn.close()
            return subprocess.CompletedProcess(
                args, 0, stdout="Switched to provider 'x'\nOK", stderr="")
        A.run_cli = fake_cli

    @staticmethod
    def _open_listener():
        import socket as _socket
        listener = _socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        return listener, listener.getsockname()[1]


class SnapshotAndRedactionTests(AdapterTestCase):
    def test_official_edit_preserves_login_and_applies_mapping_on_reopen(self):
        config = 'model = "old"\nmodel_context_window = 128000\n[profiles.private]\nmodel = "inside"\n'
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": config})
        path = self.dir / "config.toml"
        path.write_text(config)
        login = self.dir / "auth.json"
        login.write_text('{"tokens":{"access_token":"test-account"}}')
        native = {"alpha": {"slug": "alpha", "display_name": "Alpha", "visibility": "list",
                             "base_instructions": "native instructions", "context_window": 90000}}
        patch = {"model": "alpha", "compact_threshold": 54000, "model_catalog": {
            "models": [{"model": "alpha", "display_name": "Work", "contextWindow": 75000}]}}
        with mock.patch.object(A, "_official_codex_models", return_value=native):
            A.op_edit("codex", "codex-official", {"patch": patch})
        saved = A.op_list("codex")[0]
        self.assertEqual((saved["is_current"], saved["model"], saved["compact_threshold"]),
                         (True, "alpha", 54000))
        self.assertEqual(saved["model_catalog"], [{"model": "alpha", "display_name": "Work",
                                                   "context_window": 75000}])
        for restart in (False, True):
            if restart:
                path.write_text(config)
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(A.main(["catalog-sync", "--live"]), 0)
            cfg = A.tomllib.loads(path.read_text())
            self.assertEqual(cfg["model"], "alpha")
            self.assertEqual(cfg["profiles"]["private"]["model"], "inside")
            self.assertNotIn("model_provider", cfg)
            self.assertEqual(cfg["model_auto_compact_token_limit"], 54000)
            rows = json.loads(Path(cfg["model_catalog_json"]).read_text())["models"]
            self.assertEqual([(m["slug"], m["display_name"], m["context_window"],
                               m["base_instructions"]) for m in rows],
                             [("alpha", "Work", 75000, "native instructions")])
        self.assertEqual(login.read_text(), '{"tokens":{"access_token":"test-account"}}')
        self.assertEqual(self.cli.calls, [])

        # Removing the label and window uses fresh native ModelInfo.
        patch["model_catalog"]["models"][0].update(display_name="", contextWindow=0)
        with mock.patch.object(A, "_official_codex_models", return_value=native):
            A.op_edit("codex", "codex-official", {"patch": patch})
        restored = json.loads(Path(cfg["model_catalog_json"]).read_text())["models"][0]
        self.assertEqual(restored, {**native["alpha"], "priority": 0})
        patch.update(model="", compact_threshold=0, model_catalog={"models": []})
        A.op_edit("codex", "codex-official", {"patch": patch})
        self.assertEqual(A.tomllib.loads(path.read_text()),
                         {"model": "old", "model_context_window": 128000, "profiles": {"private": {"model": "inside"}}})
        self.assertFalse(Path(cfg["model_catalog_json"]).exists())

    def test_fetch_official_models_uses_isolated_account_login_and_reports_lookup_failures(self):
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": 'model = "old-default"\n'})
        def fetch():
            return A.op_fetch_models("codex", "codex-official")

        self.assertFalse(fetch()["available"])
        tokens = {"access_token": "fixture", "refresh_token": "rotate-secret"}
        login = self.dir / "auth.json"
        login.write_text(json.dumps({"tokens": tokens}))

        def native_picker(probe, env):
            self.assertNotEqual(probe, self.dir)
            self.assertEqual(env["CODEX_CONFIG_DIR"], str(probe))
            self.assertNotIn("OPENAI_API_KEY", env)
            auth = json.loads((probe / "auth.json").read_text())
            self.assertEqual(auth["tokens"], {**tokens, "refresh_token": ""})
            return {"account-model": {"slug": "account-model"}}

        with mock.patch.object(A, "_native_picker_models", side_effect=native_picker):
            self.assertEqual(fetch()["models"], ["account-model"])
        with mock.patch.object(A, "_native_picker_models", side_effect=FileNotFoundError):
            self.assertFalse(fetch()["available"])
        self.assertEqual(json.loads(login.read_text())["tokens"], tokens)
        self.assertEqual(self.cli.calls, [])

    def test_native_picker_uses_visible_pages_and_requires_a_fresh_remote_cache(self):
        pages = [
            {"id": 1, "result": {}},
            {"method": "configWarning", "params": {}},
            {"id": 2, "result": {"data": [{"id": "b"}], "nextCursor": "page-2"}},
            {"id": 3, "result": {"data": [{"id": "a"}], "nextCursor": None}},
        ]
        with mock.patch.object(subprocess, "Popen") as popen:
            server = popen.return_value.__enter__.return_value
            server.stdout = iter(json.dumps(message) for message in pages)
            # With no cache Codex can still report built-in model IDs.
            with self.assertRaises(FileNotFoundError):
                A._native_picker_models(self.dir, {})
            (self.dir / "models_cache.json").write_text(json.dumps({
                "models": [{"slug": "a"}, {"slug": "hidden"}, {"slug": "b"}]}))
            server.stdout = iter(json.dumps(message) for message in pages)
            selected = A._native_picker_models(self.dir, {})
            self.assertEqual(list(selected), ["b", "a"])
            sent = [json.loads(call.args[0]) for call in server.stdin.write.call_args_list[-4:]]
            self.assertEqual(sent[-1]["params"]["cursor"], "page-2")
            self.assertEqual(popen.call_args.args[0][-2:], ["codex", "app-server"])

    def test_inactive_official_edit_does_not_change_active_provider_or_accept_unknown_default(self):
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": 'model = "old"\n'})
        cfg = self.dir / "config.toml"
        cfg.write_text('model = "relay"\n')
        native = {"a": {"slug": "a", "display_name": "A"}}
        with mock.patch.object(A, "_official_codex_models", return_value=native):
            with self.assertRaises(A.AdapterError):
                A.op_edit("codex", "codex-official", {"patch": {"model": "unknown"}})
            saved = A.op_edit("codex", "codex-official", {"patch": {"model": "a"}})
        self.assertEqual(saved[0]["model"], "a")
        self.assertEqual(cfg.read_text(), 'model = "relay"\n')

    def test_list_masks_keys_and_never_emits_secrets(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "bare", {"ANTHROPIC_BASE_URL": "https://x"})
        providers = A.op_list("claude")
        by_id = {p["id"]: p for p in providers}
        self.assertTrue(by_id["deepseek"]["has_api_key"])
        self.assertEqual(by_id["deepseek"]["api_key_mask"], "****3456")
        self.assertFalse(by_id["bare"]["has_api_key"])
        self.assertEqual(by_id["bare"]["api_key_mask"], "")
        self.assertTrue(by_id["deepseek"]["is_current"])
        # The full key appears nowhere in the serialized envelope.
        self.assertNotIn("sk-live-abcdef123456", json.dumps(providers))

    def test_cli_stdout_redaction_even_on_success(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV)
        A.op_delete("claude", "deepseek")
        # The fake CLI echoes a leak; the adapter redacts before anyone sees it.
        # (Recorded call succeeded; here we assert the redact() primitive.)
        red = A.redact("API Key: sk-live-abcdef123456 tail", ["sk-live-abcdef123456"])
        self.assertNotIn("sk-live-abcdef123456", red)
        self.assertIn("****3456", red)
        # Generic sk- pattern also scrubbed.
        self.assertNotIn("sk-zzzzzzzzzz", A.redact("x sk-zzzzzzzzzz y", []))

    def test_codex_snapshot_fields(self):
        toml_config = (
            'model_provider = "deepseek"\nmodel = "deepseek-v4-pro"\n'
            '[model_providers.deepseek]\nname = "deepseek"\n'
            'base_url = "https://api.deepseek.com"\nwire_api = "chat"\n'
            'api_key = "sk-codex-key-999888"\n'
        )
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"config": toml_config, "auth": {}})
        providers = A.op_list("codex")
        p = providers[0]
        self.assertEqual(p["base_url"], "https://api.deepseek.com")
        self.assertEqual(p["model"], "deepseek-v4-pro")
        self.assertTrue(p["has_api_key"])
        self.assertEqual(p["api_key_mask"], "****9888")

    def test_codex_snapshot_prefers_row_own_toml_key(self):
        # 手测 r4#4 (2026-09-12, live-probed): auth.OPENAI_API_KEY is synced
        # to the CURRENT provider's live key on every official switch — a
        # non-current row carries a FOREIGN key there. The row's own TOML
        # api_key line is the per-row credential and must win.
        toml_config = (
            'model_provider = "deepseek"\n[model_providers.deepseek]\n'
            'base_url = "https://api.deepseek.com"\n'
            'api_key = "sk-toml-own-1111"\n'
        )
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"config": toml_config,
                                "auth": {"OPENAI_API_KEY": "sk-auth-live-7788"}})
        p = A.op_list("codex")[0]
        self.assertTrue(p["has_api_key"])
        self.assertEqual(p["api_key_mask"], "****1111")

    def test_codex_cannot_adopt_an_inactive_or_conflicting_provider_block(self):
        seed_provider(self.dir, "mine", {}, agent="codex", settings={
            "config": 'model_provider = "other"\n[model_providers.mine]\n'
                      'base_url = "https://mine.invalid"\n[model_providers.other]\n'
                      'base_url = "https://other.invalid"\napi_key = "fixture-other"\n',
        })
        self.assertFalse(A.op_list("codex", reveal_id="mine")[0]["has_api_key"])

    def test_codex_legacy_mirrors_are_not_revealed_as_row_keys(self):
        for pid, key in (("missing", ""), ("stub", "PROXY_MANAGED"), ("marker", "AISC_PROXY_PLACEHOLDER")):
            seed_provider(self.dir, pid, {}, agent="codex", settings={
                "config": f'[model_providers.{pid}]\nbase_url="https://{pid}.invalid"\napi_key="{key}"',
                "auth": {"OPENAI_API_KEY": "fixture-copied"},
            })
            row = next(p for p in A.op_list("codex", reveal_id=pid) if p["id"] == pid)
            self.assertFalse(row["has_api_key"])
            self.assertEqual(row["api_key_mask"], "")
            self.assertNotIn("api_key", row)

    def test_list_sweeps_imported_default_artifact(self):
        # 手测 r4#1 (2026-09-12, live-probed): the official CLI auto-imports
        # the pre-switch mcp-only stub config as a `default` row — a phantom
        # empty card. op_list must delete it (non-current, no provider signal).
        seed_provider(self.dir, "zhipu", {}, agent="codex", is_current=True,
                      settings={"config": 'model_provider = "zhipu"\n'
                                          '[model_providers.zhipu]\n'
                                          'base_url = "https://open.bigmodel.cn/api/anthropic"\n'})
        seed_provider(self.dir, "default", {}, agent="codex",
                      settings={"config": '[mcp_servers.aisc-host]\n'
                                          'url = "http://host.docker.internal:5959/mcp?token=x"\n'})
        ids = [p["id"] for p in A.op_list("codex")]
        self.assertNotIn("default", ids)
        self.assertIn("zhipu", ids)

    def test_list_keeps_real_default_row(self):
        # A row legitimately named `default` that carries provider config is
        # real user data — never swept (nor is any current row).
        seed_provider(self.dir, "default", {}, agent="codex",
                      settings={"config": 'model_provider = "deepseek"\n'
                                          '[model_providers.deepseek]\n'
                                          'base_url = "https://api.deepseek.com"\n'})
        ids = [p["id"] for p in A.op_list("codex")]
        self.assertIn("default", ids)


class AddTests(AdapterTestCase):
    def test_simple_add_uses_preset_env_and_stdin_secret(self):
        request = {"mode": "simple", "id": "deepseek", "provider": "deepseek",
                   "api_key": "sk-new-secret-777"}
        providers = A.op_add("claude", request)
        add_calls = [c for c in self.cli.calls if "add" in c.args]
        self.assertEqual(len(add_calls), 1)
        argv = " ".join(add_calls[0].args)
        self.assertIn("--config-file /dev/stdin", argv)
        self.assertNotIn("--api-key", argv)            # argv never carries the key
        self.assertNotIn("sk-new-secret-777", argv)
        sent = json.loads(add_calls[0].stdin_text)
        self.assertEqual(sent["env"]["ANTHROPIC_AUTH_TOKEN"], "sk-new-secret-777")
        # Preset-derived official set present.
        self.assertEqual(sent["env"]["ANTHROPIC_BASE_URL"],
                         "https://api.deepseek.com/anthropic")
        self.assertEqual(sent["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"],
                         "deepseek-v4-pro[1m]")
        # Envelope snapshot never carries the secret.
        self.assertNotIn("sk-new-secret-777", json.dumps(providers))

    def test_simple_add_honors_editable_display_name(self):
        """R6: same-brand Provider instances are told apart by their name."""
        A.op_add("claude", {"mode": "simple", "id": "codesome-v3-lite",
                            "provider": "codesome-v3",
                            "name": "Codesome Lite",
                            "api_key": "sk-lite-1"})
        add_calls = [c for c in self.cli.calls if "add" in c.args]
        argv = add_calls[0].args
        self.assertEqual(argv[argv.index("--name") + 1], "Codesome Lite")
        self.assertNotIn("sk-lite-1", " ".join(argv))

    def test_simple_add_falls_back_to_template_name(self):
        A.op_add("claude", {"mode": "simple", "id": "deepseek",
                            "provider": "deepseek", "api_key": "k"})
        argv = [c for c in self.cli.calls if "add" in c.args][0].args
        self.assertEqual(argv[argv.index("--name") + 1], "DeepSeek")

    def test_simple_codex_add_honors_editable_display_name(self):
        A.op_add("codex", {"mode": "simple", "id": "codesome-v3-lite",
                           "provider": "codesome-v3",
                           "name": "Codesome Codex Lite"})
        argv = [c for c in self.cli.calls if "add" in c.args][0].args
        self.assertEqual(argv[argv.index("--name") + 1], "Codesome Codex Lite")

    def test_custom_add_requires_base_url_and_valid_id(self):
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_add("claude", {"mode": "custom", "id": "mine", "name": "Mine",
                                "model": "m"})
        self.assertEqual(ctx.exception.code, A.ERR_BAD_REQUEST)
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_add("claude", {"mode": "custom", "id": "Bad Id!", "name": "x",
                                "base_url": "https://y"})
        self.assertEqual(ctx.exception.code, A.ERR_BAD_REQUEST)

    def test_custom_codex_add_carries_auth_field(self):
        providers = A.op_add("codex", {"mode": "custom", "id": "mine",
                                       "name": "Mine",
                                       "base_url": "https://api.mine"})
        sent = json.loads(self.cli.calls[0].stdin_text)
        self.assertIn("auth", sent)
        self.assertIn("config", sent)

    def test_custom_codex_add_key_rides_auth_channel(self):
        # The key must land in auth.OPENAI_API_KEY (what live auth.json is
        # written from — and what the proxy worker captures at enable).
        A.op_add("codex", {"mode": "custom", "id": "mine", "name": "Mine",
                           "base_url": "https://api.mine",
                           "api_key": "sk-add-live-556677"})
        sent = json.loads(self.cli.calls[0].stdin_text)
        self.assertEqual(sent["auth"], {"OPENAI_API_KEY": "sk-add-live-556677"})
        self.assertIn('api_key = "sk-add-live-556677"', sent["config"])

    def test_duplicate_id_rejected_before_any_cli_call(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV)
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_add("claude", {"mode": "simple", "id": "deepseek",
                                "provider": "deepseek", "api_key": "k"})
        self.assertEqual(ctx.exception.code, A.ERR_BAD_REQUEST)
        self.assertEqual(self.cli.calls, [])


class OfficialClaudeEditTests(AdapterTestCase):
    def test_edit_updates_role_env_in_place_and_keeps_native_login(self):
        seed_provider(self.dir, "claude-official", {
            "ANTHROPIC_MODEL": "old-model",
            "ANTHROPIC_AUTH_TOKEN": "sk-native-login",
            "KEEP_ME": "yes",
        })
        A.op_edit("claude", "claude-official", {"patch": {
            "env": {"ANTHROPIC_MODEL": "new-model",
                    "ANTHROPIC_DEFAULT_OPUS_MODEL": "opus-new"},
            "compact_threshold": 120000,
        }})
        env = stored_settings(self.dir, "claude-official")["env"]
        self.assertEqual(env["ANTHROPIC_MODEL"], "new-model")
        self.assertEqual(env["ANTHROPIC_DEFAULT_OPUS_MODEL"], "opus-new")
        # The native subscription credential and unrelated settings survive.
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "sk-native-login")
        self.assertEqual(env["KEEP_ME"], "yes")
        self.assertEqual(env["CLAUDE_AUTO_COMPACT_ENABLED"], "true")
        self.assertEqual(env["CLAUDE_AUTO_COMPACT_WINDOW"], "120000")
        # No delete -> re-add dance: the row and its login stay put.
        self.assertIn("claude-official", [r["id"] for r in A.read_snapshot("claude")])
        self.assertFalse(any(
            (" add" in " ".join(c.args)) or (" delete" in " ".join(c.args))
            for c in self.cli.calls))
        view = A.provider_view("claude", next(
            r for r in A.read_snapshot("claude") if r["id"] == "claude-official"))
        self.assertEqual(view["role_env"]["ANTHROPIC_MODEL"], "new-model")

        # Clearing a role slot and the compact watermark writes them out.
        A.op_edit("claude", "claude-official", {"patch": {
            "env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": None},
            "compact_threshold": 0,
        }})
        env = stored_settings(self.dir, "claude-official")["env"]
        self.assertNotIn("ANTHROPIC_DEFAULT_OPUS_MODEL", env)
        self.assertNotIn("CLAUDE_AUTO_COMPACT_ENABLED", env)
        self.assertNotIn("CLAUDE_AUTO_COMPACT_WINDOW", env)

    def test_edit_clears_role_slot_on_empty_string(self):
        seed_provider(self.dir, "claude-official", {
            "ANTHROPIC_MODEL": "old-model",
            "ANTHROPIC_DEFAULT_OPUS_MODEL": "opus-old",
        })
        # 空串与 None 同义：高级模式「留空」清除 role 键，而非写 ""。
        A.op_edit("claude", "claude-official", {"patch": {
            "env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": ""},
        }})
        env = stored_settings(self.dir, "claude-official")["env"]
        self.assertNotIn("ANTHROPIC_DEFAULT_OPUS_MODEL", env)
        view = A.provider_view("claude", next(
            r for r in A.read_snapshot("claude") if r["id"] == "claude-official"))
        self.assertNotIn("ANTHROPIC_DEFAULT_OPUS_MODEL", view["role_env"])

    def test_merge_patch_clears_role_slot_on_empty_string(self):
        settings = {"env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": "opus-old",
                            "KEEP_ME": "yes"}}
        merged = A._merge_patch("claude", settings, "deepseek",
                                {"env": {"ANTHROPIC_DEFAULT_OPUS_MODEL": ""}}, "")
        self.assertNotIn("ANTHROPIC_DEFAULT_OPUS_MODEL", merged["env"])
        self.assertEqual(merged["env"]["KEEP_ME"], "yes")


class EditDanceTests(AdapterTestCase):
    def _seed_two(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "zhipu", {
            "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-zhipu-key-2222",
        })

    def test_edit_non_current_is_delete_then_readd(self):
        self._seed_two()
        A.op_edit("claude", "zhipu", {
            "patch": {"model": "glm-5.2"}, "api_key": "sk-rotated-4444",
        })
        add_calls = [c for c in self.cli.calls if "add" in c.args]
        self.assertEqual(len(add_calls), 1)  # no switch dance; delete is DB-side
        sent = json.loads(add_calls[0].stdin_text)
        self.assertEqual(sent["env"]["ANTHROPIC_AUTH_TOKEN"], "sk-rotated-4444")
        self.assertEqual(sent["env"]["ANTHROPIC_MODEL"], "glm-5.2")
        self.assertEqual(sent["env"]["ANTHROPIC_BASE_URL"],
                         "https://open.bigmodel.cn/api/anthropic")

    def test_edit_current_readd_then_switch_back(self):
        """2026-09-19: NO upstream switch-away — the codex hot-switch writes
        the live config (keys included) into the switch target's row, which
        polluted official/default (user report: every card turned zhipu).
        The dance is DB-delete + add + one tail switch."""
        self._seed_two()
        A.op_edit("claude", "deepseek", {"patch": {"name": "DeepSeek 2"}})

        def kind(call):
            args = call.args
            if "switch" in args:
                return ("switch", args[-1])
            if "delete" in args:
                return ("delete", args[-1])
            if "add" in args:
                return ("add", args[args.index("--id") + 1])
            return None

        kinds = [k for k in (kind(c) for c in self.cli.calls) if k]
        # Delete is the adapter's DB transaction (no CLI call).
        self.assertEqual(kinds, [
            ("add", "deepseek"),
            ("switch", "deepseek"),
        ])
        # The re-add carries the FULL preserved settings (incl. old token).
        sent = json.loads(self.cli.calls[0].stdin_text)
        self.assertEqual(sent["env"]["ANTHROPIC_AUTH_TOKEN"], "sk-live-abcdef123456")

    def test_edit_failure_restores_previous_state(self):
        self._seed_two()
        # PP r4: the re-add fails (upstream CLI locked out of a newer db —
        # live incident 2026-09-03: image shipped 5.9.0 against a db the
        # desktop had migrated to v18). The captured row must come back
        # verbatim via DIRECT SQL — no second upstream add, error surfaced.
        def fail_add(args, stdin_text, secrets):
            call = FakeCall(list(args), stdin_text)
            self.cli.calls.append(call)
            if "add" in args:
                return subprocess.CompletedProcess(args, 1, stdout="", stderr="boom")
            return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")

        A.run_cli = fail_add
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_edit("claude", "zhipu", {"patch": {"model": "x"}})
        self.assertEqual(ctx.exception.code, A.ERR_CLI)
        # Exactly ONE upstream add (the failed re-add); the restore is the
        # adapter's own DB write, never a second CLI attempt.
        adds = [c for c in self.cli.calls if "add" in c.args]
        self.assertEqual(len(adds), 1)
        # The row is back verbatim (original token/URL) via direct SQL.
        rows = [r for r in A.read_snapshot("claude") if r["id"] == "zhipu"]
        self.assertEqual(len(rows), 1)
        env = rows[0]["settings"]["env"]
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "sk-zhipu-key-2222")
        self.assertEqual(env["ANTHROPIC_BASE_URL"],
                         "https://open.bigmodel.cn/api/anthropic")
        self.assertFalse(rows[0]["is_current"])

    def test_edit_sole_current_is_db_only_dance(self):
        """De-seeded volume: the edited provider is the ONLY row. The dance
        must not touch any other row (no official creation, no upstream
        switch-away) — the tail switch re-arms live from the re-add."""
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        A.op_edit("claude", "deepseek", {"patch": {"name": "DeepSeek 2"}})

        def kind(call):
            args = call.args
            if "switch" in args:
                return ("switch", args[-1])
            if "add" in args:
                return ("add", args[args.index("--id") + 1])
            return None

        kinds = [k for k in (kind(c) for c in self.cli.calls) if k]
        self.assertEqual(kinds, [
            ("add", "deepseek"),
            ("switch", "deepseek"),
        ])
        rows = A.op_list("claude")
        self.assertNotIn("claude-official", [r["id"] for r in rows])

    def test_edit_does_not_pollute_other_rows(self):
        """2026-09-19 user report: official/default rows turned into zhipu
        clones (the old dance's upstream switch-away wrote the live config
        into the switch target). The DB-only dance leaves every other row
        byte-identical."""
        seed_provider(self.dir, "zhipu", {}, agent="codex", is_current=True,
                      settings={"auth": {"OPENAI_API_KEY": "sk-z-9"},
                                "config": ('model_provider = "zhipu"\n'
                                           '[model_providers.zhipu]\n'
                                           'base_url = "https://open.bigmodel.cn/api/anthropic"\n'
                                           'api_key = "sk-z-9"\n')})
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": ""})
        # The dance-observing fake: provider-add REALLY writes the db row
        # (the real CLI would), so the re-added row is visible via op_list.
        self._install_dance_cli()
        before = {r["id"]: json.dumps(r["settings"], sort_keys=True)
                  for r in A.read_snapshot("codex")}
        A.op_edit("codex", "zhipu", {"patch": {"name": "Zhipu 2"}})
        after = {r["id"]: json.dumps(r["settings"], sort_keys=True)
                 for r in A.read_snapshot("codex")}
        # Only the edited row changed; official untouched; nothing new.
        self.assertEqual(set(after), {"zhipu", "codex-official"})
        self.assertEqual(after["codex-official"], before["codex-official"])

    def test_edit_unknown_provider(self):
        self._seed_two()
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_edit("claude", "nope", {"patch": {}})
        self.assertEqual(ctx.exception.code, A.ERR_NOT_FOUND)


class CodexEditShapeTests(AdapterTestCase):
    """codex auth-channel round (2026-08-21): the user's key rides
    settings auth.OPENAI_API_KEY (the channel live ~/.codex/auth.json is
    written from and the local proxy worker captures at enable), and an
    edit no longer flattens the preset row's probed working shape."""

    PRESET_TOML = (
        'model_provider = "deepseek"\nmodel = "deepseek-v4-pro"\n'
        'model_context_window = 1000000\nmodel_reasoning_effort = "high"\n\n'
        '[model_providers.deepseek]\nname = "deepseek"\n'
        'base_url = "https://api.deepseek.com/anthropic"\n'
        'wire_api = "responses"\nrequires_openai_auth = true\n'
    )

    def _seed_row(self, settings: dict) -> None:
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      is_current=True, settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings=settings)

    def _sent_settings(self) -> dict:
        adds = [c for c in self.cli.calls if "add" in c.args]
        self.assertEqual(len(adds), 1)
        return json.loads(adds[0].stdin_text)

    def test_edit_writes_auth_channel_and_preserves_shape(self):
        self._seed_row({"auth": {}, "config": self.PRESET_TOML,
                        "modelCatalog": {"models": [{"model": "deepseek-v4-pro"}]}})
        A.op_edit("codex", "deepseek",
                  {"patch": {"name": "DeepSeek"}, "api_key": "sk-live-112233"})
        sent = self._sent_settings()
        self.assertEqual(sent["auth"].get("OPENAI_API_KEY"), "sk-live-112233")
        self.assertIn('api_key = "sk-live-112233"', sent["config"])
        self.assertIn('wire_api = "responses"', sent["config"])
        self.assertIn("model_context_window = 1000000", sent["config"])
        self.assertIn('base_url = "https://api.deepseek.com/anthropic"',
                      sent["config"])
        self.assertEqual(sent["modelCatalog"],
                         {"models": [{"model": "deepseek-v4-pro"}]})

    def test_edit_cannot_promote_or_discard_an_unverified_auth_copy(self):
        self._seed_row({"auth": {"OPENAI_API_KEY": "fixture-copied"}, "config": self.PRESET_TOML})
        with self.assertRaisesRegex(A.AdapterError, "deepseek.*API key"):
            A.op_edit("codex", "deepseek", {"patch": {"name": "renamed"}})
        self.assertFalse(self.cli.calls)
        A.op_edit("codex", "deepseek", {"patch": {}, "api_key": "fixture-new"})
        settings = self._sent_settings()
        self.assertEqual(settings["auth"]["OPENAI_API_KEY"], "fixture-new")
        self.assertNotIn("fixture-copied", str(settings))

    def test_edit_upgrades_legacy_toml_key_into_auth(self):
        self._seed_row({"auth": {},
                        "config": self.PRESET_TOML + 'api_key = "sk-legacy-4455"\n'})
        A.op_edit("codex", "deepseek", {"patch": {"name": "DeepSeek"}})
        sent = self._sent_settings()
        self.assertEqual(sent["auth"].get("OPENAI_API_KEY"), "sk-legacy-4455")

    def test_edit_preserves_oauth_auth_mirror(self):
        self._seed_row({"auth": {"tokens": {"id_token": "tok"}},
                        "config": self.PRESET_TOML})
        A.op_edit("codex", "deepseek", {"patch": {}, "api_key": "sk-rotate-99"})
        sent = self._sent_settings()
        self.assertEqual(sent["auth"]["tokens"], {"id_token": "tok"})
        self.assertEqual(sent["auth"]["OPENAI_API_KEY"], "sk-rotate-99")


class ClaudeSettingsBaseTests(AdapterTestCase):
    """Retest round 2 (2026-08-21): upstream's claude switch REPLACES
    settings.json with the row's settings_config wholesale — every claude
    settings_config the adapter writes must carry the non-env base
    (enabledPlugins/extraKnownMarketplaces/...) or the user's setup is wiped on the
    next switch (live-probed)."""

    def _add_settings(self, request: dict) -> dict:
        A.op_add("claude", request)
        adds = [c for c in self.cli.calls if "add" in c.args]
        self.assertEqual(len(adds), 1)
        return json.loads(adds[0].stdin_text)

    def test_simple_add_carries_settings_base(self):
        sent = self._add_settings({
            "mode": "simple", "id": "deepseek", "provider": "deepseek",
            "api_key": "sk-new-secret-777",
        })
        self.assertIn("enabledPlugins", sent)
        self.assertEqual(sent["env"]["ANTHROPIC_AUTH_TOKEN"], "sk-new-secret-777")

    def test_custom_add_carries_settings_base(self):
        sent = self._add_settings({
            "mode": "custom", "id": "my-endpoint", "name": "My Endpoint",
            "base_url": "https://api.example.com", "api_key": "sk-k",
        })
        self.assertIn("enabledPlugins", sent)
        self.assertEqual(sent["env"]["ANTHROPIC_BASE_URL"], "https://api.example.com")

    def test_edit_preserves_non_env_keys_through_the_dance(self):
        statusline = {"type": "command", "command": "echo hi"}
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True,
                      settings={"env": CLAUDE_ENV, "statusLine": statusline})
        seed_provider(self.dir, "zhipu", {"ANTHROPIC_BASE_URL": "https://z"})
        A.op_edit("claude", "deepseek", {"patch": {"name": "DS"}})
        adds = [c for c in self.cli.calls if "add" in c.args]
        self.assertEqual(len(adds), 1)  # the dance's re-add
        sent = json.loads(adds[0].stdin_text)
        self.assertEqual(sent["statusLine"], statusline)


class RouteGuardTests(AdapterTestCase):
    """Manual round 3 (2026-08-21): upstream `proxy enable` silently
    no-ops when the daemon's supervisor state is stale or the daemon is
    down (rc 0, "enabled" printed, nothing listening) — the switch must
    verify the route actually serves and self-heal via a daemon restart."""

    def _seed_codex_switch(self) -> None:
        toml_cfg = (
            'model_provider = "deepseek"\n[model_providers.deepseek]\n'
            'base_url = "https://api.deepseek.com"\n'
        )
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      is_current=True, settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {}, "config": toml_cfg + 'api_key="fixture"\n'})

    @staticmethod
    def _closed_port() -> int:
        import socket as _socket
        sock = _socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        return port

    @staticmethod
    def _open_listener():
        import socket as _socket
        listener = _socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        return listener, listener.getsockname()[1]

    def _install_show_cli(self, show_stdout_fn):
        def fake_cli(args, stdin_text, secrets):
            call = FakeCall(list(args), stdin_text)
            self.cli.calls.append(call)
            stdout = show_stdout_fn(args) or (
                "Switched to provider 'x'\n✓ ok")
            return subprocess.CompletedProcess(args, 0, stdout=stdout,
                                               stderr="")
        A.run_cli = fake_cli

    def test_guard_verifies_the_agents_own_port(self):
        # `proxy show` lists EVERY app (claude's line first) — the guard
        # must anchor to the switching agent's own line (report 2026-08-21:
        # a codex switch verified claude's legitimately-closed 15721 and
        # failed the whole dance).
        listener, codex_port = self._open_listener()
        self.addCleanup(listener.close)
        claude_port = self._closed_port()

        def show_stdout_fn(args):
            if "show" not in args:
                return None
            return (
                "Local Proxy\n"
                f"- Claude: disabled, configured {claude_port}\n"
                f"- Codex: enabled, configured {codex_port}\n"
            )

        self._install_show_cli(show_stdout_fn)
        self._seed_codex_switch()
        A.op_switch("codex", "deepseek")  # claude port CLOSED — must not matter
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertFalse(any("daemon" in a for a in argvs))

    def test_already_current_row_heals_tail_state(self):
        # A guard failure mid-dance leaves the row current WITHOUT the
        # catalog applied — the user's re-click takes the idempotent path,
        # which must re-run the cheap post-healing (route verify + catalog).
        listener, port = self._open_listener()
        self.addCleanup(listener.close)
        self._install_show_cli(
            lambda args: f"- Codex: enabled, configured {port}\n"
            if "show" in args else None)
        toml_cfg = ('model_provider = "deepseek"\n[model_providers.deepseek]\n'
                    'base_url = "https://api.deepseek.com"\n')
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": toml_cfg + 'api_key="fixture"\n',
                                "modelCatalog": {"models": [
                                    {"model": "deepseek-v4-pro",
                                     "contextWindow": 1000000}]}})
        providers = A.op_switch("codex", "deepseek")
        self.assertTrue(providers[0]["is_current"])
        catalog = self.dir / "aisc-model-catalog.json"
        self.assertTrue(catalog.is_file())
        self.assertIn("deepseek-v4-pro",
                      catalog.read_text(encoding="utf-8"))
        config_toml = self.dir / "config.toml"
        self.assertIn("model_catalog_json",
                      config_toml.read_text(encoding="utf-8"))

    def test_listening_route_passes_without_recovery(self):
        listener, port = self._open_listener()
        self.addCleanup(listener.close)
        self._install_show_cli(
            lambda args: f"Local Proxy\n- Codex: enabled, configured {port}\n"
            if "show" in args else None)
        self._seed_codex_switch()
        A.op_switch("codex", "deepseek")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertFalse(any("daemon" in a for a in argvs))
        self.assertEqual(sum("enable" in a for a in argvs), 1)

    def test_stale_route_recovered_via_daemon_restart(self):
        port = self._closed_port()
        import socket as _socket

        def show_stdout_fn(args):
            if "show" not in args:
                return None
            return f"- Codex: enabled, configured {port}\n"

        original_cli = A.run_cli
        enable_seen: list[int] = []

        def fake_cli(args, stdin_text, secrets):
            call = FakeCall(list(args), stdin_text)
            self.cli.calls.append(call)
            joined = " ".join(args)
            if "enable" in joined and "proxy" in joined:
                enable_seen.append(1)
                if len(enable_seen) > 1:  # the recovery re-enable → route up
                    sock = _socket.socket()
                    sock.bind(("127.0.0.1", port))
                    sock.listen(4)
                    self.addCleanup(sock.close)
            stdout = show_stdout_fn(args) or "Switched to provider 'x'\n✓ ok"
            return subprocess.CompletedProcess(args, 0, stdout=stdout,
                                               stderr="")
        A.run_cli = fake_cli
        self._seed_codex_switch()
        A.op_switch("codex", "deepseek")  # must NOT raise
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertTrue(any("daemon" in a and "stop" in a for a in argvs))
        self.assertTrue(any("daemon" in a and "start" in a for a in argvs))
        self.assertEqual(sum("enable" in a for a in argvs), 2)

    def test_unrecoverable_route_fails_the_switch(self):
        port = self._closed_port()
        self._install_show_cli(
            lambda args: f"- Codex: enabled, configured {port}\n"
            if "show" in args else None)
        self._seed_codex_switch()
        with mock.patch.object(A.time, "sleep", lambda s: None):
            with self.assertRaises(A.AdapterError) as ctx:
                A.op_switch("codex", "deepseek")
        self.assertEqual(ctx.exception.code, A.ERR_SWITCH_FAILED)
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertTrue(any("daemon" in a and "start" in a for a in argvs))

    def test_disable_failure_still_switches_and_forces_recovery(self):
        # Live-probed worst mode (2026-08-21): zombie worker → the dance's
        # precautionary disable itself errors ("managed proxy session did
        # not exit") — the switch must proceed, and because the disable
        # failed, recovery runs UNCONDITIONALLY (an orphaned old worker can
        # hold the port open while serving a stale route).
        listener, port = self._open_listener()
        self.addCleanup(listener.close)

        def fake_cli(args, stdin_text, secrets):
            call = FakeCall(list(args), stdin_text)
            self.cli.calls.append(call)
            joined = " ".join(args)
            if "disable" in joined and "proxy" in joined:
                return subprocess.CompletedProcess(
                    args, 1, stdout="",
                    stderr="Error: managed proxy session did not exit")
            stdout = (f"- Codex: enabled, configured {port}\n"
                      if "show" in args else "Switched to provider 'x'\n✓ ok")
            return subprocess.CompletedProcess(args, 0, stdout=stdout,
                                               stderr="")

        A.run_cli = fake_cli
        self._seed_codex_switch()
        A.op_switch("codex", "deepseek")  # must NOT raise
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertIn("switch", argvs[1])  # O4 r2: switch first (the P3 topology config rides at [0])
        self.assertTrue(any("daemon" in a and "stop" in a for a in argvs))
        self.assertTrue(any("daemon" in a and "start" in a for a in argvs))
        self.assertEqual(sum("enable" in a for a in argvs), 2)  # forced

    def test_official_switch_skips_the_guard(self):
        self._install_show_cli(lambda args: "should never be asked")
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": 'model_provider = "d"\n'})
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": ""})
        A.op_switch("codex", "official")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertFalse(any("show" in a for a in argvs))
        self.assertFalse(any("daemon" in a for a in argvs))


class SwitchTests(AdapterTestCase):
    def test_refresh_reports_unremovable_login(self):
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True)
        (self.dir / "auth.json").mkdir()
        with self.assertRaisesRegex(A.AdapterError, "clear.*login"):
            A.op_switch("codex", "official")

    def test_invalid_codex_default_cannot_be_refreshed_or_folded(self):
        marker = self.dir / "auth.json"
        marker.write_text('{"tokens":{"id_token":"sample"}}')
        seed_provider(self.dir, "codex-official", {}, agent="codex")
        seed_provider(self.dir, "default", {}, agent="codex", is_current=True)
        for raw in ('{', '', '{"config":false}', '{"config":null}', '{"config":[]}', '{"auth":false}'):
            with self.subTest(raw=raw):
                with catalog_test_db(self.dir / "cc-switch.db") as db:
                    db.execute("UPDATE providers SET settings_config=? WHERE id='default'", (raw,))
                rows = A.op_list("codex")
                self.assertEqual({r["id"]: r["is_current"] for r in rows},
                                 {"default": True, "codex-official": False})
                with self.assertRaises(A.AdapterError):
                    A.op_switch("codex", "official")
                self.assertTrue(marker.exists())
                self.assertFalse(self.cli.calls)
                with catalog_test_db(self.dir / "cc-switch.db") as db:
                    self.assertEqual(db.execute("SELECT settings_config FROM providers WHERE id='default'").fetchone()[0], raw)

    def test_manual_switch_disables_an_existing_failover_queue(self):
        seed_provider(self.dir, "a", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "b", {"ANTHROPIC_BASE_URL": "https://b", "ANTHROPIC_AUTH_TOKEN": "fixture-b"})
        with sqlite3.connect(self.dir / "cc-switch.db") as db:
            db.execute("INSERT INTO proxy_config VALUES ('claude', 1)")
        db.close()
        self.cli.fail_on["failover -a claude disable"] = "cannot disable automatic failover"
        with self.assertRaisesRegex(A.AdapterError, "cannot disable"):
            A.op_switch("claude", "b")
        self.assertFalse(any("switch" in call.args for call in self.cli.calls))

    def test_switch_runs_cli_switch_and_returns_snapshot(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "zhipu", {"ANTHROPIC_BASE_URL": "https://z", "ANTHROPIC_AUTH_TOKEN": "fixture-z"})
        providers = A.op_switch("claude", "zhipu")
        # Retest round 2 (2026-08-21): the provider-page choice owns the
        # agent's proxy route — disable → switch → enable for BOTH agents.
        argvs = [" ".join(c.args) for c in self.cli.calls]
        # O4 r2: the dance is switch -> disable -> enable -> show (a disable
        # right before the switch makes the upstream CLI block ~6.5s in
        # daemon teardown — live-probed 2026-09-02). The enable is followed
        # by a route liveness verify (`proxy show` for the port —
        # unparseable output skips the check).
        # Native proxy port config rides FIRST (worker → 1570x).
        self.assertEqual(len(argvs), 5)
        self.assertIn("proxy -a claude config", argvs[0])
        self.assertIn("15701", argvs[0])
        self.assertIn("switch", argvs[1])
        self.assertTrue(argvs[1].endswith("zhipu"))
        self.assertIn("proxy -a claude disable", argvs[2])
        self.assertIn("proxy -a claude enable", argvs[3])
        self.assertIn("proxy -a claude show", argvs[4])
        # snapshot returned unchanged (the CLI owns is_current truth)
        self.assertEqual([p["id"] for p in providers][0], "deepseek")

    def test_claude_switch_reenables_proxy_route_after_switch(self):
        # Symmetric with codex (retest round 2): activating a provider leaves
        # the agent's local route ON (proxy on ⟺ third-party provider
        # current); disable-first lets the switch write the row's direct env,
        # enable re-arms the local-route stub (live-probed 2026-08-21).
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "zhipu", {"ANTHROPIC_BASE_URL": "https://z", "ANTHROPIC_AUTH_TOKEN": "fixture-z"})
        A.op_switch("claude", "zhipu")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertIn("proxy -a claude config", argvs[0])  # native proxy port
        self.assertIn("switch", argvs[1])  # O4 r2: switch first
        self.assertEqual(argvs[2], "proxy -a claude disable")
        self.assertEqual(argvs[3], "proxy -a claude enable")

    def test_claude_switch_to_official_leaves_route_disabled(self):
        # Cancel-proxy: official-direct rows leave the agent's route OFF —
        # the invariant's other half (and the fix for "claude stuck on
        # default with the proxy on").
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "claude-official", {})
        self.cli.stdout_for = None
        A.op_switch("claude", "official")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertIn("provider switch claude-official", argvs[1])  # O4 r2: first after the P3 config
        self.assertIn("proxy -a claude disable", argvs[2])
        self.assertFalse(any("enable" in a for a in argvs))

    def test_codex_switch_reenables_proxy_route_after_switch(self):
        # Codex reaches third parties only through the local proxy route
        # (default OFF). The worker serves the upstream token it captures
        # from live auth.json at ENABLE time (live-probed 2026-08-21) — so
        # the route is torn down first, the switch rewrites live files, and
        # only then is it re-enabled to capture the new row's key.
        toml_cfg = (
            'model_provider = "deepseek"\n[model_providers.deepseek]\n'
            'base_url = "https://api.deepseek.com"\n'
        )
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {}, "config": toml_cfg + 'api_key="fixture"\n'})
        A.op_switch("codex", "deepseek")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        # O4 r2: switch first, disable second (see the claude twin above).
        self.assertIn("proxy -a codex config", argvs[0])  # native proxy port
        self.assertIn("switch", argvs[1])
        self.assertIn("proxy -a codex disable", argvs[2])
        self.assertIn("proxy -a codex enable", argvs[3])

    def test_codex_switch_never_writes_an_official_login(self):
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "relay", {}, agent="codex", settings={
            "config": 'model_provider = "relay"\n[model_providers.relay]\n'
                      'base_url = "https://relay.invalid"\napi_key = "fixture-key"\n'})
        native = self.dir / "auth.json"
        native.write_bytes(b'{"tokens":{"access_token":"fixture-official"}}')
        before = native.read_bytes(), native.stat().st_ino, native.stat().st_mtime_ns
        A.op_switch("codex", "relay")
        self.assertEqual((native.read_bytes(), native.stat().st_ino, native.stat().st_mtime_ns), before)

    def test_claude_conflicting_credentials_require_reentry_for_only_that_row(self):
        seed_provider(self.dir, "good", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "conflict", {**CLAUDE_ENV, "ANTHROPIC_API_KEY": "fixture-conflict"})
        with self.assertRaisesRegex(A.AdapterError, "conflict.*API key"):
            A.op_switch("claude", "conflict")
        self.assertFalse(self.cli.calls)
        rows = A.op_list("claude", reveal_id="conflict")
        self.assertEqual([p["id"] for p in rows if p["has_api_key"]], ["good"])
        self.assertNotIn("fixture-conflict", str(rows))
        A.op_edit("claude", "conflict", {"api_key": "fixture-new"})
        saved = next(json.loads(c.stdin_text) for c in self.cli.calls if "add" in c.args)
        self.assertEqual(saved["env"]["ANTHROPIC_AUTH_TOKEN"], "fixture-new")
        self.assertNotIn("ANTHROPIC_API_KEY", saved["env"])

    def test_codex_switch_requires_an_owned_key_before_any_change(self):
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "legacy", {}, agent="codex", settings={
            "config": '[model_providers.legacy]\nbase_url="https://legacy.invalid"',
            "auth": {"OPENAI_API_KEY": "fixture-unverified"},
        })
        with self.assertRaisesRegex(A.AdapterError, "legacy.*API key"):
            A.op_switch("codex", "legacy")
        self.assertEqual(self.cli.calls, [])

    def test_codex_switch_clears_only_the_relay_key_on_return(self):
        toml_cfg = 'model_provider = "deepseek"\n[model_providers.deepseek]\nbase_url = "https://x"\n'
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {}, "config": toml_cfg + 'api_key="fixture"\n'})
        A.op_switch("codex", "deepseek")
        auth, = self.dir.glob("aisc-codex-*/auth.json")
        self.assertEqual(json.loads(auth.read_text()), {"OPENAI_API_KEY": "fixture"})
        self._set_codex_current("deepseek")
        native = self.dir / "auth.json"
        original = b'{"OPENAI_API_KEY":"old","tokens":{"id_token":"native"}}'
        native.write_bytes(original)
        A.op_switch("codex", "official")
        self.assertFalse(auth.exists())
        self.assertEqual(native.read_bytes(), original)

    def test_codex_switch_to_official_disables_route(self):
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": 'model_provider = "d"\n'})
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": ""})
        A.op_switch("codex", "official")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertIn("switch", argvs[1])  # O4 r2: switch first (P3 config at [0])
        self.assertIn("proxy -a codex disable", argvs[2])

    def test_shared_codex_repairs_only_a_missing_official_provider_table(self):
        preferences = self.dir / "settings.json"
        config = self.dir / "config.toml"
        config.write_text('model = "gpt-5.2"\n', encoding="utf-8")
        with mock.patch.object(A, "_cli_switch_empty_config") as switch:
            A._restore_shared_codex_config("codex-official")
            switch.assert_not_called()
            preferences.write_text('{"unifyCodexSessionHistory":true}', encoding="utf-8")
            A._restore_shared_codex_config("codex-official")
            switch.assert_called_once_with("codex", "codex-official")
            switch.reset_mock()
            config.write_text('[model_providers.custom]\nname="existing"\n', encoding="utf-8")
            A._restore_shared_codex_config("codex-official")
            switch.assert_not_called()

    def _set_codex_current(self, pid: str) -> None:
        db = sqlite3.connect(self.dir / "cc-switch.db")
        db.execute("UPDATE providers SET is_current=0 WHERE app_type='codex'")
        db.execute("UPDATE providers SET is_current=1 WHERE id=? AND app_type='codex'", (pid,))
        db.commit()
        db.close()

    def test_codex_switch_stages_row_key_into_live_auth(self):
        # 手测 r6#1 (2026-09-12, live-probed): the headless official switch
        # NEVER writes live auth.json — the worker captures whatever sits
        # there at enable time, so switching to a keyed row must stage THAT
        # row's key between disable and enable (or the previous provider's
        # key serves the new provider → 401).
        deep = ('model_provider = "deepseek"\n[model_providers.deepseek]\n'
                'base_url = "https://api.deepseek.com"\napi_key = "sk-own-1a"\n')
        kimi = ('model_provider = "kimi"\n[model_providers.kimi]\n'
                'base_url = "https://x"\napi_key = "sk-own-2b"\n')
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {}, "config": deep})
        seed_provider(self.dir, "kimi", {}, agent="codex",
                      settings={"auth": {}, "config": kimi})
        A.op_switch("codex", "deepseek")
        auth, = self.dir.glob("aisc-codex-*/auth.json")
        self.assertEqual(json.loads(auth.read_text()), {"OPENAI_API_KEY": "sk-own-1a"})
        # Even if a legacy switch copied tokens into this temporary view,
        # only the active relay's own key can remain in it.
        auth.write_text('{"tokens": {"id_token": "t1"}}', encoding="utf-8")
        self._set_codex_current("deepseek")
        A.op_switch("codex", "kimi")
        self.assertEqual(json.loads(auth.read_text()), {"OPENAI_API_KEY": "sk-own-2b"})
        self.assertFalse((self.dir / "auth.json").exists())

    def test_codex_failed_mirror_repair_stops_before_switch(self):
        seed_provider(self.dir, "old", {}, agent="codex", settings={
            "auth": {"OPENAI_API_KEY": "fixture-foreign"},
            "config": '[model_providers.old]\nbase_url="https://old.invalid"\napi_key="fixture-own"',
        })
        with closing(sqlite3.connect(self.dir / "cc-switch.db")) as db, db:
            db.execute("CREATE TRIGGER block BEFORE UPDATE OF settings_config ON providers "
                       "BEGIN SELECT RAISE(ABORT,'locked'); END")
        with self.assertRaisesRegex(A.AdapterError, "old"):
            A.op_switch("codex", "old")
        self.assertFalse(self.cli.calls)

    def test_codex_switch_normalizes_polluted_row_auth(self):
        # r6#1: non-current rows accumulate the CURRENT provider's live key in
        # their auth section; the switch must pin the row's own TOML key first
        # or whatever reads that section (worker capture, enable) 401s.
        deep = ('model_provider = "deepseek"\n[model_providers.deepseek]\n'
                'base_url = "https://api.deepseek.com"\napi_key = "sk-own-1a"\n')
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {"OPENAI_API_KEY": "sk-foreign-9"},
                                "config": deep})
        A.op_switch("codex", "deepseek")
        db = sqlite3.connect(self.dir / "cc-switch.db")
        raw = db.execute("SELECT settings_config FROM providers "
                         "WHERE id='deepseek' AND app_type='codex'").fetchone()[0]
        db.close()
        self.assertEqual(json.loads(raw)["auth"]["OPENAI_API_KEY"], "sk-own-1a")

    def test_codex_fast_path_heals_stale_captured_token(self):
        # r6#1: a switch done before this fix leaves the worker holding the
        # previous provider's token — re-clicking the current row restages
        # live auth.json and re-arms the route so the fresh token is captured.
        deep = ('model_provider = "deepseek"\n[model_providers.deepseek]\n'
                'base_url = "https://api.deepseek.com"\napi_key = "sk-own-1a"\n')
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": deep})
        A.op_switch("codex", "deepseek")
        auth, = self.dir.glob("aisc-codex-*/auth.json")
        auth.write_text(json.dumps({"OPENAI_API_KEY": "sk-old-live"}), encoding="utf-8")
        self.cli.calls.clear()
        A.op_switch("codex", "deepseek")  # fast path (already current)
        self.assertEqual(json.loads(auth.read_text())["OPENAI_API_KEY"], "sk-own-1a")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertTrue(any("proxy -a codex enable" in a for a in argvs),
                        f"route must re-arm after restage: {argvs}")
        # Second re-click with the key already staged: no redundant enable.
        self.cli.calls.clear()
        A.op_switch("codex", "deepseek")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertFalse(any("enable" in a for a in argvs))

    def test_switch_to_current_is_idempotent_plus_tail_heal(self):
        # Idempotent success for the current row — but the cheap post-heal
        # (route verify) runs; unparseable show output skips verification
        # and no other CLI call is made.
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        A.op_switch("claude", "deepseek")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertEqual(argvs, ["proxy -a claude show"])

    def test_switch_to_empty_config_row_uses_pty_path(self):
        # Empty-config rows (official/direct placeholders) prompt upstream —
        # the adapter answers them under a pty via `script -qec` + "y".
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "claude-official", {})
        self.cli.stdout_for = None
        A.op_switch("claude", "claude-official")
        pty_calls = [c for c in self.cli.calls if c.args[0] == "script"]
        self.assertEqual(len(pty_calls), 1)
        call = pty_calls[0]
        self.assertIn("provider switch claude-official", call.args[2])
        self.assertEqual(call.stdin_text, "y\ny\n")

    def test_switch_empty_config_accepts_localized_success_message(self):
        # b4 (2.2.0 #45): upstream cc-switch 5.11.x localizes the success line
        # ("✓ 已切换到供应商 'codex-official'") and still exits 0. The old
        # English-only marker check reported that as
        # "provider switch codex-official failed (exit 0)".
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config":
                                'model_provider = "d"\n[model_providers.d]\n'
                                'base_url = "https://x"\n'})
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": ""})

        def localized_raw(argv, stdin_text):
            return subprocess.CompletedProcess(
                argv, 0,
                stdout=("✓ 已切换到供应商 'codex-official'\n"
                        "注意：请重启 CLI 客户端以应用更改。\n"),
                stderr="")

        A.run_raw = localized_raw
        A.op_switch("codex", "official")  # must NOT raise

    def test_switch_to_codex_official_seeds_missing_config(self):
        # D-29 (b38): after a reinstall the codex-official row can carry an
        # EMPTY config ({"auth": {}, "config": ""}); upstream 5.10.5 then
        # refuses the hot-switch ("缺少 config.toml，无法写入 bearer token" —
        # set_codex_experimental_bearer_token guards on empty text). The
        # production switch path must reseed the row's minimal VALID config
        # BEFORE the CLI reads it.
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config":
                                'model_provider = "d"\n[model_providers.d]\n'
                                'base_url = "https://x"\n'})
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": ""})
        A.op_switch("codex", "official")
        config = stored_settings(self.dir, "codex-official", "codex")["config"]
        self.assertEqual(config, A._OFFICIAL_CODEX_CONFIG)
        self.assertTrue(config.strip())

    def test_switch_to_codex_official_keeps_existing_config(self):
        # A row that already carries a non-empty config is left untouched —
        # the reseed is a repair, never an overwrite of real content.
        existing = 'model = "gpt-5.2-codex"\n'
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config":
                                'model_provider = "d"\n[model_providers.d]\n'
                                'base_url = "https://x"\n'})
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      settings={"auth": {}, "config": existing})
        A.op_switch("codex", "codex-official")
        self.assertEqual(
            stored_settings(self.dir, "codex-official", "codex")["config"],
            existing)

    def test_switch_official_pseudo_target_maps_to_agent_row(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "claude-official", {})
        self.cli.stdout_for = None
        A.op_switch("claude", "official")
        argvs = [" ".join(c.args) for c in self.cli.calls]
        self.assertTrue(any("provider switch claude-official" in a for a in argvs))

    def test_switch_to_official_keeps_a_real_login(self):
        # D-20 scope guard: switching TO official from a third-party row is
        # the cancel-proxy path and must NOT wipe a real local login — only
        # the refresh of an ALREADY-current official row clears it.
        import os as _os
        _os.environ["CLAUDE_CONFIG_DIR"] = str(self.dir)
        cred = self.dir / ".credentials.json"
        cred.write_text('{"accessToken":"real"}', encoding="utf-8")
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, name="Claude Official", is_current=True)
        seed_provider(self.dir, "claude-official", {}, name="Claude Official")
        A.op_switch("claude", "official")
        self.assertTrue(cred.exists())

        auth = self.dir / "auth.json"
        auth.write_text('{"tokens":{"id_token":"real"}}', encoding="utf-8")
        seed_provider(self.dir, "codex-official", {}, agent="codex", name="OpenAI Official",
                      settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex", name="OpenAI Official", is_current=True,
                      settings={"auth": {}, "config": 'model_provider = "d"\n'})
        A.op_switch("codex", "official")
        self.assertTrue(auth.exists())

    def test_first_claude_refresh_on_current_default_keeps_codex_and_direct_mode(self):
        self.enterContext(mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.dir)}))
        seed_provider(self.dir, "default", {}, is_current=True)
        seed_provider(self.dir, "claude-official", {})
        marker = self.dir / ".credentials.json"
        marker.write_text("{}")
        other = self.dir / "auth.json"
        other.write_text('{"tokens":{"id_token":"sample"}}')

        A.op_switch("claude", "official")

        self.assertFalse(marker.exists())
        self.assertEqual(other.read_text(), '{"tokens":{"id_token":"sample"}}')
        self.assertFalse(any("proxy -a claude enable" in " ".join(a) for a in self.cli.argv()))

    def test_official_target_preserves_login_for_conflicting_defaults(self):
        self.enterContext(mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.dir)}))
        marker = self.dir / ".credentials.json"
        seed_provider(self.dir, "claude-official", {})
        seed_provider(self.dir, "default", {}, is_current=True)
        for settings in ({"env": CLAUDE_ENV}, {"env": {"ANTHROPIC_API_KEY": "sample"}},
                         {"env": {"ANTHROPIC_MODEL": "relay"}}, {"env": "invalid"},
                         {"model_provider": "relay"}, "{broken"):
            with self.subTest(settings=settings):
                marker.write_text("{}")
                with closing(sqlite3.connect(self.dir / "cc-switch.db")) as db:
                    db.execute("UPDATE providers SET settings_config=? WHERE id='default'",
                               (settings if isinstance(settings, str) else json.dumps(settings),))
                    db.commit()
                A.op_switch("claude", "official")
                self.assertTrue(marker.exists())

    def test_refresh_refuses_ambiguous_current_login(self):
        self.enterContext(mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.dir)}))
        marker = self.dir / ".credentials.json"
        marker.write_text("{}")
        seed_provider(self.dir, "claude-official", {}, is_current=True)
        seed_provider(self.dir, "default", CLAUDE_ENV, is_current=True)
        with self.assertRaises(A.AdapterError):
            A.op_switch("claude", "official")
        self.assertTrue(marker.exists())
        self.assertFalse(self.cli.calls)

    def test_refresh_refuses_relay_endpoint_in_explicit_official_row(self):
        self.enterContext(mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.dir)}))
        marker = self.dir / ".credentials.json"
        marker.write_text("{}")
        seed_provider(self.dir, "claude-official", CLAUDE_ENV, is_current=True)
        with self.assertRaises(A.AdapterError):
            A.op_switch("claude", "official")
        self.assertTrue(marker.exists())
        self.assertFalse(self.cli.calls)

    def test_refresh_current_official_clears_local_login(self):
        # D-20 (2.2.0 #45 refresh): once the official-direct row IS current,
        # refreshing it drops the local CLI login so the CLI asks the user to
        # log in again (the existing Workbench guide then routes the tab to
        # its re-login guide).
        import os as _os
        _os.environ["CLAUDE_CONFIG_DIR"] = str(self.dir)
        cred = self.dir / ".credentials.json"
        cred.write_text('{"accessToken":"real"}', encoding="utf-8")
        seed_provider(self.dir, "claude-official", {}, is_current=True)
        A.op_switch("claude", "official")
        self.assertFalse(cred.exists())

        auth = self.dir / "auth.json"
        auth.write_text('{"tokens":{"id_token":"real"}}', encoding="utf-8")
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      is_current=True, settings={"auth": {}, "config": ""})
        A.op_switch("codex", "official")
        self.assertFalse(auth.exists())

    def test_switch_injection_guard_rejects_bad_ids(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "bad; rm -rf /", {})
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_switch("claude", "bad; rm -rf /")
        self.assertEqual(ctx.exception.code, A.ERR_BAD_REQUEST)
        # The dance's route calls may run first — the GUARD is that the bad
        # id never reaches any shell command string.
        for call in self.cli.calls:
            self.assertNotIn("bad; rm -rf /", " ".join(call.args))

    def test_switch_unknown_provider(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_switch("claude", "ghost")
        self.assertEqual(ctx.exception.code, A.ERR_NOT_FOUND)

    def test_switch_check_requires_a_live_profile_and_owned_destination(self):
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": ""})
        relay = 'model_provider="a"\n[model_providers.a]\nbase_url="https://a"\n'
        seed_provider(self.dir, "a", {}, agent="codex", settings={
            "config": relay + 'api_key="fixture-a"\n', "auth": {"OPENAI_API_KEY": "wrong-row"}})
        seed_provider(self.dir, "b", {}, agent="codex", settings={
            "config": relay, "auth": {"OPENAI_API_KEY": "copied"}})
        home = self.dir / "native"
        home.mkdir()
        cfg = home / "config.toml"
        cfg.write_text('model_provider="custom"\n[model_providers.custom]\nname="OpenAI"\n'
                       'wire_api="responses"\nsupports_websockets=true\nrequires_openai_auth=true\n')
        (self.dir / "settings.json").write_text('{"unifyCodexSessionHistory":true}')
        def check(target):
            doc = json.dumps(dict(action="switch-check", target=target))
            out = io.StringIO()
            with mock.patch.object(sys, "stdin", io.StringIO(doc)), redirect_stdout(out):
                A.main(["routing", "--agent", "codex"])
            self.assertNotIn("fixture-a", out.getvalue())
            return json.loads(out.getvalue())
        with mock.patch.dict(A.os.environ, {"CODEX_CONFIG_DIR": str(home)}), mock.patch.object(
                A, "native_proxy_state", return_value=(15702, False, False)):
            self.assertEqual(check("a")["routing"], {
                "provider_id": "codex-official", "official": True, "unified": True})
            self.assertFalse(check("b")["ok"])
            cfg.write_text(relay)
            self.assertFalse(check("a")["ok"])
        self.assertEqual(stored_settings(self.dir, "a", "codex")["auth"]["OPENAI_API_KEY"], "wrong-row")

    def test_main_switch_envelope(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "zhipu", {"ANTHROPIC_BASE_URL": "https://z", "ANTHROPIC_AUTH_TOKEN": "fixture-z"})
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = A.main(["switch", "--agent", "claude", "--id", "zhipu"])
        self.assertEqual(rc, 0)
        env = json.loads(buf.getvalue())
        self.assertTrue(env["ok"])
        self.assertEqual(env["op"], "switch")


    # --- O4 (opt-batch, D-11, 2026-09-02): switch-path slimming ---

    def test_switch_writes_static_catalog_without_live_fetch(self):
        # The critical path must be ZERO-network for codex: the static
        # catalog lands synchronously, the live /models fetch is spawned in
        # the background instead (it was the p95 culprit at up to ~12s).
        live_called = []
        spawned = []
        orig_live = A._live_fetch_catalog_ids
        orig_spawn = A._spawn_catalog_refresh
        A._live_fetch_catalog_ids = lambda *a, **k: live_called.append(1) or []
        A._spawn_catalog_refresh = lambda agent: spawned.append(agent)
        self.addCleanup(setattr, A, "_live_fetch_catalog_ids", orig_live)
        self.addCleanup(setattr, A, "_spawn_catalog_refresh", orig_spawn)

        import socket as _socket
        listener = _socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        self.addCleanup(listener.close)
        self._install_show_cli(
            lambda args: f"- Codex: enabled, configured {port}\n"
            if "show" in args else None)
        toml_cfg = ('model_provider = "deepseek"\n[model_providers.deepseek]\n'
                    'base_url = "https://api.deepseek.com"\n')
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {}, "config": toml_cfg + 'api_key="fixture"\n',
                                "modelCatalog": {"models": [
                                    {"model": "deepseek-v4-pro",
                                     "contextWindow": 1000000}]}})
        A.op_switch("codex", "deepseek")
        self.assertEqual(live_called, [], "live fetch must stay off the switch path")
        self.assertEqual(spawned, ["codex"], "background refresh must spawn once")
        # The STATIC catalog still landed synchronously.
        self.assertIn("deepseek-v4-pro",
                      (self.dir / "aisc-model-catalog.json")
                      .read_text(encoding="utf-8"))

    def test_spawn_catalog_refresh_is_codex_only_and_silent_on_failure(self):
        # claude needs no catalog refresh; a failed Popen (path absent on
        # the host) is silently dropped — the spawn is best-effort.
        A._spawn_catalog_refresh("claude")  # no-op, no exception
        A._spawn_catalog_refresh("codex")   # host: path absent -> OSError swallowed

    def test_idempotent_switch_probes_the_route_once(self):
        # Fast path: a single TCP attempt (not the 4× retry ring) — a
        # healthy route answers in ~ms; a miss still heals via full recovery.
        attempts_seen = []
        orig = A._tcp_listening
        A._tcp_listening = (
            lambda port, attempts=4, delay=0.4:
            attempts_seen.append(attempts) or True)
        self.addCleanup(setattr, A, "_tcp_listening", orig)
        self._install_show_cli(
            lambda args: f"- Codex: enabled, configured 12345\n"
            if "show" in args else None)
        toml_cfg = ('model_provider = "deepseek"\n[model_providers.deepseek]\n'
                    'base_url = "https://api.deepseek.com"\n')
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": toml_cfg + 'api_key="fixture"\n'})
        A.op_switch("codex", "deepseek")
        self.assertEqual(attempts_seen, [1])


class DeleteTests(AdapterTestCase):
    def test_delete_current_rejects_borrowed_fallback(self):
        seed_provider(self.dir, "a", {}, agent="codex", is_current=True)
        seed_provider(self.dir, "b", {}, agent="codex", settings={
            "config": '[model_providers.b]\nbase_url="https://b.test"\n',
            "auth": {"OPENAI_API_KEY": "fixture-copy"}})
        before = A.read_snapshot("codex")
        with self.assertRaisesRegex(A.AdapterError, "b:.*API key"):
            A.op_delete("codex", "a")
        self.assertFalse(self.cli.calls)
        self.assertEqual(A.read_snapshot("codex"), before)

    def test_delete_current_switches_away_first(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        seed_provider(self.dir, "zhipu", {**CLAUDE_ENV, "ANTHROPIC_BASE_URL": "https://z"})
        A.op_delete("claude", "deepseek")
        # switch via CLI, delete via adapter DB transaction.
        self.assertEqual(
            [c.args[-1] for c in self.cli.calls if "switch" in c.args],
            ["zhipu"],
        )
        self.assertNotIn("deepseek", {r["id"] for r in A.op_list("claude")})

    def test_delete_sole_current_is_db_only(self):
        """D-6.7: deleting the LAST provider has no switch-away target —
        DB-only delete succeeds; live files stay until the next provider
        (the start-time proxy invariant handles the configless state)."""
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        rows = A.op_delete("claude", "deepseek")
        self.assertEqual(rows, [])

    def test_main_list_envelope_shape(self):
        seed_provider(self.dir, "deepseek", CLAUDE_ENV, is_current=True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = A.main(["list", "--agent", "claude"])
        self.assertEqual(rc, 0)
        env = json.loads(buf.getvalue())
        self.assertEqual(env["schema"], "aisc.cc-switch-provider/v1")
        self.assertTrue(env["ok"])
        self.assertEqual(env["op"], "list")
        self.assertTrue(env["operation_id"])
        self.assertNotIn("sk-live-abcdef123456", buf.getvalue())

    def test_main_error_envelope(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = A.main(["delete", "--agent", "claude", "--id", "ghost"])
        self.assertEqual(rc, 1)
        env = json.loads(buf.getvalue())
        self.assertFalse(env["ok"])
        self.assertEqual(env["error"]["code"], A.ERR_NOT_FOUND)


class SqliteBackedCliTests(AdapterTestCase):
    """A fake cc-switch that REALLY writes the temp DB — real BEGIN IMMEDIATE
    concurrency for the dance and parallel writers."""

    def _row_meta(self, pid: str, agent: str) -> dict:
        db = sqlite3.connect(self.dir / "cc-switch.db")
        try:
            return json.loads(db.execute(
                "SELECT meta FROM providers WHERE id=? AND app_type=?",
                (pid, agent),
            ).fetchone()[0])
        finally:
            db.close()

    def test_simple_codex_add_seeds_preset_api_format_meta(self):
        # The router routes by meta.apiFormat; since S9a every preset
        # declares anthropic (the router translates Responses to Anthropic).
        # Upstream add seeds its own default — the adapter must fix the meta
        # or the fresh row routes wrong.
        self._install_sql_cli()
        A.op_add("codex", {"mode": "simple", "id": "deepseek",
                           "provider": "deepseek", "api_key": "sk-live-1"})
        self.assertEqual(self._row_meta("deepseek", "codex").get("apiFormat"),
                         "anthropic")

    def test_codex_edit_restores_row_meta_through_the_dance(self):
        # The re-add seeds upstream defaults (apiFormat=openai_responses);
        # the original meta must be restored or every routed request 404s.
        self._install_sql_cli()
        seed_provider(self.dir, "codex-official", {}, agent="codex",
                      is_current=True, settings={"auth": {}, "config": ""})
        seed_provider(self.dir, "deepseek", {}, agent="codex",
                      settings={"auth": {}, "config": (
                          'model_provider = "deepseek"\n'
                          '[model_providers.deepseek]\nbase_url = "https://x"\n'
                      )}, meta={"apiFormat": "anthropic"})
        A.op_edit("codex", "deepseek", {"patch": {"name": "DeepSeek"}})
        self.assertEqual(self._row_meta("deepseek", "codex").get("apiFormat"),
                         "anthropic")

    def _install_sql_cli(self):
        dir_path = self.dir

        def sql_cli(args, stdin_text, secrets):
            argv = list(args)
            try:
                if "add" in argv:
                    body = json.loads(stdin_text)
                    pid = argv[argv.index("--id") + 1]
                    agent = argv[argv.index("-a") + 1]
                    # Mirror upstream's seeded defaults: codex rows get
                    # apiFormat=openai_responses unless someone fixes it.
                    seeded_meta = (
                        '{"commonConfigEnabled":false,'
                        '"apiFormat":"openai_responses"}'
                        if agent == "codex" else "{}"
                    )
                    conn = sqlite3.connect(dir_path / "cc-switch.db", timeout=15)
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        "INSERT INTO providers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (pid, agent, pid,
                         json.dumps(body), "https://x", "custom", 1, 0, "",
                         None, None, seeded_meta, 1, 0),
                    )
                    conn.commit()
                    conn.close()
                elif "delete" in argv:
                    pid = argv[-1]
                    conn = sqlite3.connect(dir_path / "cc-switch.db", timeout=15)
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        "DELETE FROM providers WHERE id=? AND app_type=?",
                        (pid, argv[argv.index("-a") + 1]),
                    )
                    conn.commit()
                    conn.close()
                return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")
            except sqlite3.IntegrityError as exc:
                return subprocess.CompletedProcess(argv, 1, stdout=str(exc), stderr="")

        A.run_cli = sql_cli
        self.addCleanup(setattr, A, "run_cli", self._orig_cli)

    def test_two_parallel_adds_both_persist(self):
        self._install_sql_cli()
        errors = []

        def worker(pid: str):
            try:
                A.op_add("claude", {"mode": "custom", "id": pid, "name": pid,
                                    "base_url": f"https://{pid}",
                                    "api_key": f"sk-{pid}-key-9999"})
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(f"p{i}",)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        ids = {row["id"] for row in A.op_list("claude")}
        self.assertTrue({f"p{i}" for i in range(4)} <= ids)

    def test_snapshot_read_survives_writer_lock(self):
        self._install_sql_cli()
        seed_provider(self.dir, "deepseek", CLAUDE_ENV)
        hold = sqlite3.connect(self.dir / "cc-switch.db", timeout=15)
        hold.execute("BEGIN IMMEDIATE")
        hold.execute(
            "UPDATE providers SET notes='x' WHERE id='deepseek'"
        )
        try:
            # Reader with busy_timeout must still snapshot (WAL/rollback or
            # not — the adapter must not crash, worst case it waits).
            rows = A.read_snapshot("claude")
            self.assertTrue(any(r["id"] == "deepseek" for r in rows))
        finally:
            hold.rollback()
            hold.close()




class RoleEnvAndFetchModelsTests(AdapterTestCase):
    """IDEA-5 (5c): the secret-free role_env view, known_models for preset
    rows, and the fetch-models op's defensive parse + degrade."""

    def test_role_env_whitelist_never_carries_credentials(self):
        env = {
            "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-live-abcdef123456",
            "ANTHROPIC_MODEL": "deepseek-v4-pro[1m]",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-v4-flash",
            "ANTHROPIC_SMALL_FAST_MODEL": "user-added",
        }
        seed_provider(self.dir, "deepseek", env)
        view = {p["id"]: p for p in A.op_list("claude")}["deepseek"]
        self.assertEqual(view["role_env"]["ANTHROPIC_MODEL"], "deepseek-v4-pro[1m]")
        self.assertEqual(view["role_env"]["ANTHROPIC_DEFAULT_HAIKU_MODEL"],
                         "deepseek-v4-flash")
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", view["role_env"])
        self.assertNotIn("ANTHROPIC_SMALL_FAST_MODEL", view["role_env"])
        # Secrets still only ever appear as the mask.
        self.assertNotIn("sk-live-abcdef123456", json.dumps(view))
        # codex rows carry the empty shape (mapping UI is claude-only).
        seed_provider(self.dir, "codexprov", {"config": 'model_provider = "x"'},
                      agent="codex")
        codex_view = {p["id"]: p for p in A.op_list("codex")}["codexprov"]
        self.assertEqual(codex_view["role_env"], {})
        self.assertEqual(codex_view["known_models"], [])

    def test_known_models_for_preset_rows(self):
        seed_provider(self.dir, "deepseek", {"ANTHROPIC_BASE_URL": "https://x"})
        view = {p["id"]: p for p in A.op_list("claude")}["deepseek"]
        for historical in ("deepseek-chat", "deepseek-v4-pro",
                           "deepseek-v4-pro[1m]", "deepseek-v4-flash"):
            self.assertIn(historical, view["known_models"])
        # Custom rows get nothing.
        seed_provider(self.dir, "mine", {"ANTHROPIC_BASE_URL": "https://y"})
        custom = {p["id"]: p for p in A.op_list("claude")}["mine"]
        self.assertEqual(custom["known_models"], [])

    def test_fetch_models_cli_text_is_last_resort_and_filters_headers(self):
        # Chain-first order: the JSON candidates all fail (stubbed), the CLI
        # subcommand succeeds with a human TABLE — the tightened parse must
        # keep the real ids and drop header words (Model/Fetched/model).
        seed_provider(self.dir, "deepseek", {"ANTHROPIC_BASE_URL": "https://x"})
        self.cli.stub_stdout(
            "Fetched models for 'DeepSeek':\n"
            "Endpoint: https://api.deepseek.com\n\n"
            "  Model             ID\n"
            "  deepseek-chat     deepseek-chat\n"
            "  deepseek-reasoner\n"
            "  default: deepseek-v4-flash[1m]\n"
        )
        orig_http = A._http_get_json
        A._http_get_json = lambda url, headers, timeout: (404, None)
        try:
            result = A.op_fetch_models("claude", "deepseek")
        finally:
            A._http_get_json = orig_http
        self.assertTrue(result["available"])
        self.assertEqual(result["models"],
                         ["deepseek-chat", "deepseek-reasoner",
                          "deepseek-v4-flash[1m]"])
        for junk in ("Model", "Fetched", "model", "Endpoint"):
            self.assertNotIn(junk, result["models"])
        argv = self.cli.argv()
        self.assertIn(["-a", "claude", "provider", "fetch-models", "deepseek"],
                      argv)

    def test_fetch_models_degrades_on_upstream_failure(self):
        seed_provider(self.dir, "deepseek", {"ANTHROPIC_BASE_URL": "https://x"})
        self.cli.stub_stdout(
            "Fetching models for 'DeepSeek'...\n"
            "Endpoint: https://api.deepseek.com/anthropic\n\n"
            "Error: HTTP 401 Unauthorized\n"
        )
        # No fallback base to derive (https://x has no /anthropic suffix and
        # the stub HTTP seam returns nothing) → documented degrade.
        orig_http = A._http_get_json
        A._http_get_json = lambda url, headers, timeout: (404, None)
        try:
            result = A.op_fetch_models("claude", "deepseek")
        finally:
            A._http_get_json = orig_http
        self.assertFalse(result["available"])
        self.assertEqual(result["models"], [])
        self.assertIn("401", result["message"])

    def test_fetch_models_falls_back_to_openai_compatible_endpoint(self):
        # Ported upstream chain (services/model_fetch.rs): the anthropic-compat
        # candidate 401s, then the stripped-root /v1/models wins. The CLI also
        # failed — only the fallback delivers.
        seed_provider(self.dir, "prov", {
            "ANTHROPIC_BASE_URL": "https://api.prov.example/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-live-abcdef123456",
        })
        self.cli.stub_stdout(
            "Fetching models for 'prov'...\nError: HTTP 401 Unauthorized\n"
        )
        calls: list[str] = []

        def fake_http(url, headers, timeout):
            calls.append(url)
            if url == "https://api.prov.example/v1/models":
                self.assertIn("Bearer sk-live-abcdef123456",
                              headers.get("Authorization", ""))
                return 200, {"data": [{"id": "prov-xl"}, {"id": "prov-lite"}]}
            return 401, None

        orig_http = A._http_get_json
        A._http_get_json = fake_http
        try:
            result = A.op_fetch_models("claude", "prov")
        finally:
            A._http_get_json = orig_http
        self.assertEqual(calls[0], "https://api.prov.example/anthropic/v1/models")
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], ["prov-xl", "prov-lite"])
        # The key never leaks into the envelope.
        self.assertNotIn("sk-live-abcdef123456", json.dumps(result))

    def test_fetch_models_does_not_delegate_an_unverified_mirror(self):
        seed_provider(self.dir, "legacy", {}, agent="codex", settings={
            "config": '[model_providers.legacy]\nbase_url="https://legacy.invalid"',
            "auth": {"OPENAI_API_KEY": "fixture-copied"},
        })
        with mock.patch.object(A, "_http_get_json", return_value=(401, {})) as http:
            result = A.op_fetch_models("codex", "legacy")
        self.assertFalse(result["available"])
        self.assertIn("legacy", result["message"])
        self.assertNotIn("fixture-copied", str(result))
        self.assertFalse(http.called or self.cli.calls)

    def test_fetch_models_codex_uses_toml_base_and_own_key(self):
        # PP r7 (user report): codex rows are config-TOML + auth shaped — the
        # claude-style env probe always came up empty and the op fell into the
        # opaque upstream-CLI fallback. PRIMARY must extract the codex fields.
        seed_provider(self.dir, "zhipu", {}, agent="codex", settings={
            "config": 'model = "glm-5.3"\n\n[model_providers.zhipu]\n'
                      'name = "zhipu"\n'
                      'base_url = "https://open.bigmodel.cn/api/anthropic"\n'
                      'api_key = "sk-codex-row-777"\n',
            "auth": {"OPENAI_API_KEY": "fixture-copied"},
        })
        self.cli.stub_stdout("Fetching…\nError: HTTP 401\n")  # fallback dead

        def fake_http(url, headers, timeout):
            if url.endswith("/models"):
                self.assertIn("Bearer sk-codex-row-777",
                              headers.get("Authorization", ""))
                return 200, {"data": [{"id": "glm-5.3"}, {"id": "glm-5.2"}]}
            return 401, None

        orig_http = A._http_get_json
        A._http_get_json = fake_http
        try:
            result = A.op_fetch_models("codex", "zhipu")
        finally:
            A._http_get_json = orig_http
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], ["glm-5.3", "glm-5.2"])

    def test_fetch_models_uses_unsaved_form_key_override(self):
        # PP r3: the editor's key may not be saved yet — a request-document
        # override (stdin channel, never argv) must drive the upstream call
        # instead of the stored key, and never leak into the envelope.
        seed_provider(self.dir, "prov", {
            "ANTHROPIC_BASE_URL": "https://api.prov.example/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-stored-000000",
        })
        seen: list[str] = []

        def fake_http(url, headers, timeout):
            auth = headers.get("Authorization", "")
            seen.append(auth)
            if "Bearer sk-form-999999" in auth:
                return 200, {"data": [{"id": "prov-xl"}]}
            return 401, None

        orig_http = A._http_get_json
        A._http_get_json = fake_http
        try:
            result = A.op_fetch_models("claude", "prov", {"api_key": "sk-form-999999"})
        finally:
            A._http_get_json = orig_http
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], ["prov-xl"])
        self.assertTrue(seen)
        for auth in seen:
            self.assertNotIn("sk-stored-000000", auth)
        self.assertNotIn("sk-form-999999", json.dumps(result))

    def test_fetch_models_candidate_chain_includes_bare_models(self):
        # DeepSeek-style: only the BARE /models (no /v1) on the stripped root
        # answers — the last candidate in the upstream chain.
        seed_provider(self.dir, "ds", {
            "ANTHROPIC_BASE_URL": "https://api.ds.example/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-live-abcdef123456",
        })
        self.cli.stub_stdout("Fetching models for 'ds'...\nError: HTTP 401\n")

        def fake_http(url, headers, timeout):
            if url == "https://api.ds.example/models":
                # Only answers with the anthropic-style header set.
                if headers.get("x-api-key") == "sk-live-abcdef123456":
                    return 200, {"data": [{"id": "ds-chat"}]}
            return 401, None

        orig_http = A._http_get_json
        A._http_get_json = fake_http
        try:
            result = A.op_fetch_models("claude", "ds")
        finally:
            A._http_get_json = orig_http
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], ["ds-chat"])

    def test_models_url_candidates_rules(self):
        # Plain base: single candidate.
        self.assertEqual(
            A._models_url_candidates("https://x.example"),
            ["https://x.example/v1/models"],
        )
        # Versioned base (paas/v4): /models first.
        self.assertEqual(
            A._models_url_candidates("https://x.example/api/paas/v4"),
            ["https://x.example/api/paas/v4/models",
             "https://x.example/api/paas/v4/v1/models"],
        )
        # Anthropic-compat suffix: as-is + stripped root with BOTH forms.
        self.assertEqual(
            A._models_url_candidates("https://api.ds.example/anthropic/"),
            ["https://api.ds.example/anthropic/v1/models",
             "https://api.ds.example/v1/models",
             "https://api.ds.example/models"],
        )

    def test_fetch_models_unknown_provider_is_adapter_error(self):
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_fetch_models("claude", "ghost")
        self.assertEqual(ctx.exception.code, A.ERR_NOT_FOUND)

    def test_fetch_models_main_envelope_shape(self):
        seed_provider(self.dir, "deepseek", {"ANTHROPIC_BASE_URL": "https://x"})
        self.cli.stub_stdout("deepseek-chat\ndeepseek-reasoner\n")
        buf = io.StringIO()
        # PP r3: main reads an optional stdin request document (empty here).
        with redirect_stdout(buf), mock.patch.object(sys, "stdin", io.StringIO("")):
            code = A.main(["fetch-models", "--agent", "claude", "--id", "deepseek"])
        self.assertEqual(code, 0)
        envelope = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertTrue(envelope["ok"])
        self.assertTrue(envelope["fetch_models"]["available"])
        self.assertEqual(envelope["fetch_models"]["models"][0], "deepseek-chat")

    def test_fetch_models_add_probe_without_id_uses_stdin_base_url(self):
        """2026-09-18 user report: the add-page probe died on the id gate
        ("fetch-models requires --id") — the gate ran before the stdin read.
        No --id + a stdin base_url IS the add-mode probe and must pass."""
        from unittest import mock

        seen: list[tuple] = []
        with mock.patch.object(
            A, "_openai_compatible_models",
            side_effect=lambda base, key, **kw: (seen.append((base, key)) or ["m1", "m2"])
        ):
            buf = io.StringIO()
            with redirect_stdout(buf), mock.patch.object(
                sys, "stdin",
                io.StringIO(json.dumps(
                    {"base_url": "https://form.example", "api_key": "sk-form-1"})),
            ):
                code = A.main(["fetch-models", "--agent", "claude"])
        self.assertEqual(code, 0)
        envelope = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["fetch_models"]["models"], ["m1", "m2"])
        self.assertEqual(seen, [("https://form.example", "sk-form-1")])

    def test_fetch_models_without_id_or_probe_fails_closed(self):
        buf = io.StringIO()
        with redirect_stdout(buf), mock.patch.object(sys, "stdin", io.StringIO("")):
            code = A.main(["fetch-models", "--agent", "claude"])
        self.assertEqual(code, 2)
        envelope = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertFalse(envelope["ok"])
        self.assertIn("--id", envelope["error"]["message"])

    def test_fetch_models_main_reads_stdin_override_key(self):
        seed_provider(self.dir, "prov", {
            "ANTHROPIC_BASE_URL": "https://api.prov.example/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-stored-000000",
        })
        seen: list[str] = []

        def fake_http(url, headers, timeout):
            auth = headers.get("Authorization", "")
            seen.append(auth)
            if "Bearer sk-form-999999" in auth:
                return 200, {"data": [{"id": "prov-xl"}]}
            return 401, None

        orig_http = A._http_get_json
        A._http_get_json = fake_http
        buf = io.StringIO()
        try:
            with redirect_stdout(buf), mock.patch.object(
                    sys, "stdin",
                    io.StringIO(json.dumps({"api_key": "sk-form-999999"}))):
                code = A.main(["fetch-models", "--agent", "claude", "--id", "prov"])
        finally:
            A._http_get_json = orig_http
        self.assertEqual(code, 0)
        envelope = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertTrue(envelope["fetch_models"]["available"])
        self.assertTrue(seen and all("sk-stored-000000" not in a for a in seen))
        self.assertNotIn("sk-form-999999", buf.getvalue())


# Captured with the shipped 2.2.0 adapter (206e2798) and model = "gpt-5.2".
LEGACY_CATALOG = ROOT / "tests/fixtures/cc-switch/aisc-model-catalog-2.2.0.json"


@contextmanager
def catalog_test_db(path, **options):
    with closing(sqlite3.connect(path, **options)) as db, db:
        yield db


class OfficialCatalogTests(AdapterTestCase):
    def setUp(self):
        super().setUp()
        self.config = self.dir / "config.toml"
        self.managed = self.dir / "aisc-model-catalog.json"
        seed_provider(self.dir, "codex-official", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": 'model = "gpt-5.2"\n'})

    def sync(self, *flags):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(A.main(["catalog-sync", *flags]), 0)

    def test_official_background_sync_cannot_undo_a_new_edit_or_provider_switch(self):
        def edit(value):
            A.op_edit("codex", "codex-official", {"patch": {"compact_threshold": value}})

        edit(50000)
        row = A._current_codex_row()
        with A._catalog_transaction() as conn:
            owner = (A._catalog_generation(conn), row)
        old = A._official_preferences(row)
        edit(60000)
        A._apply_official_preferences(old, row, owner)
        self.assertEqual(tomllib.loads(self.config.read_text())["model_auto_compact_token_limit"], 60000)
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("UPDATE providers SET is_current=0")
        self.config.write_text('model = "relay"\n')
        A._apply_official_preferences(old, row, owner)
        self.assertEqual(self.config.read_text(), 'model = "relay"\n')

    def test_restart_finishes_interrupted_official_edit_without_replacing_a_user_file(self):
        edit = {"patch": {"compact_threshold": 42000}}
        path = self.dir / A._OFFICIAL_CATALOG_FILENAME
        path.write_text("[]")
        # A threshold-only edit has no dependency on the catalog destination.
        with mock.patch.object(A, "_official_codex_models", return_value={"x": {"slug": "x"}}):
            with self.assertRaisesRegex(A.AdapterError, "user file"):
                A.op_edit("codex", "codex-official", {"model_catalog": {"models": [{"model": "x"}]}})
        self.assertEqual(path.read_text(), "[]")
        self.assertIsNone(A._official_preferences(A._current_codex_row()))
        replace = Path.replace

        def interrupt(path, target):
            if target == self.config:
                raise OSError("interrupted before config commit")
            return replace(path, target)

        with mock.patch.object(Path, "replace", interrupt), self.assertRaises(A.AdapterError):
            A.op_edit("codex", "codex-official", edit)
        self.sync()
        self.assertEqual(tomllib.loads(self.config.read_text())["model_auto_compact_token_limit"], 42000)

    def test_partial_edits_restore_live_native_options_then_release_ownership(self):
        native = {"model": "external", "model_context_window": 10000,
                  "model_auto_compact_token_limit": 8000, "model_catalog_json": "mine.json"}
        def write(values):
            self.config.write_text("".join(f"{k} = {json.dumps(v)}\n" for k, v in values.items()))
        def read():
            return tomllib.loads(self.config.read_text())
        def edit(**patch):
            A.op_edit("codex", "codex-official", {"patch": patch})

        write(native)
        edit(compact_threshold=5000)
        self.assertEqual(read(), {**native, "model_auto_compact_token_limit": 5000})
        write({**read(), "model": "later"})
        self.sync()
        self.assertEqual(read()["model"], "later")
        with mock.patch.object(A, "_official_codex_models", return_value={"one": {"slug": "one"}}):
            edit(model="one", model_catalog={"models": [{"model": "one"}]})
            self.assertEqual(read()["model_context_window"], 10000)
            edit(model_catalog={"models": [{"model": "one", "contextWindow": 9000}]})
            self.assertNotIn("model_context_window", read())
            edit(model_catalog={"models": []})
        self.assertEqual(read(), {**native, "model": "one", "model_auto_compact_token_limit": 5000})
        edit(model="", compact_threshold=0)
        self.assertEqual(read(), {**native, "model": "later"})
        self.assertIsNone(A._official_preferences(A._current_codex_row()))
        later = {**native, "model": "new", "model_auto_compact_token_limit": 1234}
        write(later)
        self.sync("--live")
        self.assertEqual(read(), later)

    def test_switch_saves_native_options_without_baking_in_the_official_overlay(self):
        self.config.write_text('model = "native"\nmodel_catalog_json = "private.json"\n')
        with mock.patch.object(A, "_official_codex_models", return_value={"one": {"slug": "one"}}):
            A.op_edit("codex", "codex-official", {"model": "one", "model_catalog": {"models": [{"model": "one"}]}})
        row = A._current_codex_row()
        A._save_native_official_options(row)
        self.assertEqual(tomllib.loads(stored_settings(self.dir, row["id"], "codex")["config"]),
                         {"model": "native", "model_catalog_json": "private.json"})
        A.op_edit("codex", "codex-official", {"model": "", "model_catalog": {"models": []}})
        self.config.write_text('model = "later"\nmodel_auto_compact_token_limit = 15000\n')
        A._save_native_official_options(row)
        self.assertEqual(tomllib.loads(stored_settings(self.dir, row["id"], "codex")["config"]),
                         {"model": "later", "model_auto_compact_token_limit": 15000})

    def test_account_change_rejects_cached_mapping_and_unchanged_default(self):
        def edit(**patch):
            A.op_edit("codex", "codex-official", {"patch": patch})
        first = {"one": {"slug": "one"}}
        second = {"two": {"slug": "two"}}
        with mock.patch.object(A, "_official_codex_models", return_value=first):
            edit(model="one", model_catalog={"models": [{"model": "one"}]})
        original = self.config.read_bytes()
        with mock.patch.object(A, "_official_codex_models", return_value=second):
            for changes in ({"model": "one", "model_catalog": {"models": []}},
                            {"model": "", "model_catalog": {"models": [{"model": "one"}]}}):
                with self.assertRaisesRegex(A.AdapterError, "unavailable.*one"):
                    edit(**changes)
                self.assertEqual(self.config.read_bytes(), original)
            edit(model="two", model_catalog={"models": [{"model": "two"}]})

    def test_legacy_active_official_account_is_edited_without_switch_or_login_reset(self):
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("UPDATE providers SET is_current=0")
        cfg = 'model = "native"\nmodel_provider = "openai"\n'
        seed_provider(self.dir, "default", {}, agent="codex", is_current=True,
                      settings={"config": cfg, "auth": {"tokens": {"access_token": "fixture"}}})
        self.config.write_text(cfg)
        auth = self.dir / "auth.json"
        auth.write_text('{"tokens":{"access_token":"fixture"}}')
        rows = A.op_edit("codex", "codex-official", {"compact_threshold": 6000})
        self.assertEqual([(r["id"], r["is_current"]) for r in rows], [("codex-official", True)])
        self.assertEqual(A._current_codex_row()["id"], "default")
        self.config.write_text(cfg)
        self.sync()
        self.assertEqual(tomllib.loads(self.config.read_text())["model_auto_compact_token_limit"], 6000)
        self.assertEqual(auth.read_text(), '{"tokens":{"access_token":"fixture"}}')
        self.assertEqual(self.cli.calls, [])
        for relay_config in ('model_provider="relay"\n', 'openai_base_url="https://relay.test"\n',
                             '[model_providers.default]\nbase_url="https://relay.test"\n'):
            with catalog_test_db(self.dir / "cc-switch.db") as db:
                db.execute("UPDATE providers SET settings_config=? WHERE id='default'",
                           (json.dumps({"config": relay_config}),))
            self.config.write_text(relay_config)
            rows = A.op_edit("codex", "codex-official", {"compact_threshold": 7000})
            self.assertEqual({r["id"]: r["is_current"] for r in rows}, {"default": True, "codex-official": False})
            self.assertEqual(self.config.read_text(), relay_config)

    def test_profile_bound_official_catalog_gets_independent_active_list(self):
        path = self.dir / A._OFFICIAL_CATALOG_FILENAME
        profile = f'[profiles.work]\nmodel_catalog_json = "{path.name}"\n'
        first = {"model": "one", "display_name": "First"}
        second = {**first, "display_name": "Second"}
        def edit(entry):
            A.op_edit("codex", "codex-official", {"model_catalog": {"models": [entry] if entry else []}})
        with mock.patch.object(A, "_official_codex_models", return_value={"one": {"slug": "one"}}):
            edit(first)
            initial = path.read_bytes()
            self.config.write_text(self.config.read_text() + profile)
            edit(second)
            cfg = tomllib.loads(self.config.read_text())
            active = Path(cfg["model_catalog_json"])
            self.assertNotEqual(active, path)
            self.assertEqual(json.loads(active.read_bytes())["models"][0]["display_name"], "Second")
            self.assertEqual(path.read_bytes(), initial)
            seed_provider(self.dir, "relay", {}, agent="codex", settings={
                "config": f'[profiles.saved]\nmodel_catalog_json = "{active.name}"\n'})
            saved = active.read_bytes()
            self.config.write_text(self.config.read_text().replace(profile, ""))
            edit({**first, "display_name": "Third"})
            self.sync()
            current = Path(tomllib.loads(self.config.read_text())["model_catalog_json"])
            self.assertEqual(json.loads(current.read_bytes())["models"][0]["display_name"], "Third")
            self.assertEqual(active.read_bytes(), saved)
            edit(None)
            self.assertEqual(active.read_bytes(), saved)
            self.assertEqual(path.read_bytes(), initial)
            self.assertNotIn("model_catalog_json", tomllib.loads(self.config.read_text()))

    def test_profile_added_during_official_catalog_staging_prevents_replacement(self):
        def edit(label):
            A.op_edit("codex", "codex-official", {
                "model_catalog": {"models": [{"model": "one", "display_name": label}]}})
        with mock.patch.object(A, "_official_codex_models", return_value={"one": {"slug": "one"}}):
            edit("First")
            catalog = Path(tomllib.loads(self.config.read_text())["model_catalog_json"])
            before = catalog.read_bytes()
            stage_file = A._stage_catalog_file

            def add_profile(stack, path, data):
                staged = stage_file(stack, path, data)
                if path == catalog:
                    seed_provider(self.dir, "new-relay", {}, agent="codex", settings={
                        "config": f'[profiles.saved]\nmodel_catalog_json = "{catalog.name}"\n'})
                return staged

            with mock.patch.object(A, "_stage_catalog_file", add_profile):
                with self.assertRaisesRegex(A.AdapterError, "Retry the edit"):
                    edit("Second")
            self.assertEqual(catalog.read_bytes(), before)
            self.assertEqual(A._official_preferences(A._current_codex_row())["mapping"][0]["display_name"], "First")
            edit("Second")
            self.assertNotEqual(tomllib.loads(self.config.read_text())["model_catalog_json"], str(catalog))
            self.assertEqual(catalog.read_bytes(), before)

    def test_unavailable_isolation_never_falls_back_to_native_login(self):
        seed_provider(self.dir, "relay", {}, agent="codex", settings={
            "config": 'model_provider="relay"\n[model_providers.relay]\nbase_url="https://relay.invalid"\n'})
        login = self.dir / "auth.json"
        login.write_bytes(b'{"tokens":{"access_token":"fixture"}}')
        with mock.patch.object(A.codex_home, "RUNTIME_ROOT", login):
            with self.assertRaises((OSError, A.AdapterError)):
                A.op_switch("codex", "relay")
        self.assertEqual(login.read_bytes(), b'{"tokens":{"access_token":"fixture"}}')

    def test_official_sync_retains_window_explicitly_saved_in_official_row(self):
        saved = 'model = "gpt-5.2"\nmodel_context_window = 128000\n'
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("UPDATE providers SET settings_config=? WHERE id='codex-official'",
                       (json.dumps({"config": saved}),))
        self.config.write_text(saved + 'model_catalog_json = "aisc-model-catalog.json"\n')
        self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
        self.sync()
        self.assertEqual(self.config.read_text(), saved)
        self.assertFalse(self.managed.exists())

    def test_inactive_saved_profile_keeps_its_generated_catalog(self):
        seed_provider(self.dir, "previous", {}, agent="codex", settings={
            "config": '[profiles.work]\nmodel_catalog_json = "./aisc-model-catalog.json"\n'})
        legacy = LEGACY_CATALOG.read_bytes()
        self.managed.write_bytes(legacy)
        self.config.write_text('model_catalog_json = "aisc-model-catalog.json"\n')
        self.sync()
        self.assertNotIn("model_catalog_json", tomllib.loads(self.config.read_text()))
        self.assertEqual(self.managed.read_bytes(), legacy)

    def test_destination_gets_a_catalog_while_an_inactive_profile_retains_its_copy(self):
        legacy = LEGACY_CATALOG.read_bytes()
        self.managed.write_bytes(legacy)
        seed_provider(self.dir, "prior", {}, agent="codex", settings={
            "config": '[profiles.work]\nmodel_catalog_json = "./aisc-model-catalog.json"\n'})
        doc = ('model = "destination-model"\nmodel_provider = "destination"\n'
               '[model_providers.destination]\nbase_url = "http://localhost"\n')
        seed_provider(self.dir, "destination", {}, agent="codex", settings={"config": doc})
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("UPDATE providers SET is_current = (id = 'destination')")
        self.config.write_text(doc)
        self.sync()
        mounted = Path(tomllib.loads(self.config.read_text())["model_catalog_json"])
        self.assertNotEqual(mounted, self.managed)
        self.assertEqual([m["slug"] for m in json.loads(mounted.read_bytes())["models"]],
                         ["destination-model"])
        self.sync("--live")
        self.assertEqual(Path(tomllib.loads(self.config.read_text())["model_catalog_json"]), mounted)
        self.assertEqual(self.managed.read_bytes(), legacy)
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("UPDATE providers SET is_current = (id = 'codex-official')")
        self.sync()
        self.assertNotIn("model_catalog_json", tomllib.loads(self.config.read_text()))
        self.assertEqual(self.managed.read_bytes(), legacy)

    def test_restart_preserves_live_third_party_mapping(self):
        saved = 'model_provider = "custom"\n[model_providers.custom]\nbase_url = "http://localhost"\n'
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("UPDATE providers SET id='custom', settings_config=?",
                       (json.dumps({"config": saved}),))
        live = 'model_catalog_json = "cc-switch-model-catalog.json"\n' + saved
        self.config.write_text(live)
        self.sync()
        self.sync("--live")
        self.assertEqual(self.config.read_text(), live)
        self.assertFalse(self.managed.exists())

    def test_startup_codex_native_port_repair_holds_catalog_write_lock(self):
        with catalog_test_db(self.dir / "aisc-model-routes.db") as db:
            db.execute("CREATE TABLE mode(agent TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT INTO mode VALUES('claude','direct'),('codex','direct')")
        self.config.write_text('model = "test"\n')
        seen = []
        def check_lock(agent):
            seen.append(agent)
            if agent == "codex":
                with catalog_test_db(self.dir / ".aisc-catalog-lock.sqlite", timeout=0) as db:
                    with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                        db.execute("BEGIN IMMEDIATE")
        with mock.patch.object(A, "_restore_native_port", side_effect=check_lock), redirect_stdout(io.StringIO()):
            self.assertEqual(A.main(["restore-ports"]), 0)
        self.assertEqual(seen, ["claude", "codex"])

    def test_official_sync_respects_user_catalog_and_window(self):
        self.managed.parent.joinpath("private").mkdir()
        for name in ("my-models.json", self.managed.name):
            user_catalog = self.managed.parent / "private" / name
            user_catalog.write_text("catalog sentinel", encoding="utf-8")
            self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
            original = (f"model_catalog_json = '{user_catalog.as_posix()}'\n"
                        'model_context_window = 900000\n')
            self.config.write_text(original, encoding="utf-8")
            self.sync("--live")
            self.assertEqual(self.config.read_text(encoding="utf-8"), original)
            self.assertEqual(user_catalog.read_text(encoding="utf-8"), "catalog sentinel")
            self.assertFalse(self.managed.exists())

    def test_official_sync_retains_cc_switch_pointer_without_evidence_of_ownership(self):
        upstream = self.dir / "cc-switch-model-catalog.json"
        upstream.write_text("third-party catalog", encoding="utf-8")
        self.config.write_text('model_catalog_json = "cc-switch-model-catalog.json"\n'
                               'model_context_window = 900000\n', encoding="utf-8")
        self.sync("--live")
        self.assertEqual(self.config.read_text(encoding="utf-8"),
                         'model_catalog_json = "cc-switch-model-catalog.json"\n'
                         'model_context_window = 900000\n')
        self.assertEqual(upstream.read_text(encoding="utf-8"), "third-party catalog")

    def test_official_sync_restores_native_model_discovery_after_upgrade(self):
        self.config.write_text(
            'model = "gpt-5.2"\n'
            f'model_catalog_json = "{self.managed.as_posix()}"\n'
            'model_context_window = 128000\n', encoding="utf-8")
        self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
        for flags in ((), ("--live",), ()):
            self.sync(*flags)
            self.assertFalse(self.managed.exists())
            self.assertEqual(self.config.read_text(encoding="utf-8").strip(),
                             'model = "gpt-5.2"')

    def test_cleaning_generated_catalog_only_removes_its_own_top_level_values(self):
        for window, expected_window in ((128000, None), (900000, 900000)):
            with self.subTest(window=window):
                self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
                profile = ('[profiles.work]\nmodel_context_window = 360000\n'
                           'web_search = "cached"\nmodel_catalog_json = "custom.json"\n')
                self.config.write_text(
                    'model_catalog_json = "aisc-model-catalog.json"\n'
                    f'model_context_window = {window}\n'
                    'model_auto_compact_token_limit = 75000\n'
                    'web_search = "disabled"\n' + profile, encoding="utf-8")
                self.sync()
                expected = ('model_auto_compact_token_limit = 75000\nweb_search = "disabled"\n' + profile)
                if expected_window:
                    expected = f'model_context_window = {expected_window}\n' + expected
                self.assertEqual(self.config.read_text(encoding="utf-8"), expected)

    def test_custom_file_with_managed_name_survives_with_or_without_alias(self):
        (self.dir / "private").mkdir()
        custom = b'{"models":[{"slug":"user-owned","context_window":345678}]}'
        for pointer in ("", "aisc-model-catalog.json", "private/../aisc-model-catalog.json"):
            with self.subTest(pointer=pointer):
                self.managed.write_bytes(custom)
                doc = f'model_catalog_json = "{pointer}"\n' if pointer else ""
                self.config.write_text(doc, encoding="utf-8")
                self.sync("--live")
                self.assertEqual(self.config.read_text(encoding="utf-8"), doc)
                self.assertEqual(self.managed.read_bytes(), custom)

    def test_profile_alias_keeps_legacy_and_current_catalogs(self):
        (self.dir / "private").mkdir()
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.config.write_text('model = "custom"\n', encoding="utf-8")
                A._apply_codex_model_catalog({"id": "custom"}, live=False)
                if legacy:
                    self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
                initial = self.managed.read_bytes()
                profile = '[profiles.work]\nmodel_catalog_json = "private/../aisc-model-catalog.json"\n'
                self.config.write_text('model_catalog_json = "aisc-model-catalog.json"\n' + profile,
                                       encoding="utf-8")
                self.sync("--live")
                self.assertEqual(self.managed.read_bytes(), initial)
                self.assertEqual(self.config.read_text(encoding="utf-8"), profile)

    def test_only_adapter_written_search_setting_is_reverted(self):
        for preexisting in (True, False):
            with self.subTest(preexisting=preexisting):
                doc = 'model = "custom"\n'
                if preexisting:
                    doc += 'web_search = "disabled"\n'
                self.config.write_text(doc, encoding="utf-8")
                row = {"id": "custom", "meta": {"apiFormat": "anthropic"}}
                A._apply_codex_model_catalog(row, live=False)
                self.assertEqual(tomllib.loads(self.config.read_text())["web_search"], "disabled")
                A._apply_codex_model_catalog(row, live=False)
                self.sync()
                self.assertEqual(self.config.read_text(), doc)

    def test_official_row_with_unused_provider_stays_native(self):
        doc = 'model = "gpt-5.2"\n[model_providers.spare]\nbase_url = "http://localhost/spare"\n'
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("update providers set settings_config=?", (json.dumps({"config": doc}),))
        self.config.write_text(doc, encoding="utf-8")
        with mock.patch.object(A, "_live_fetch_catalog_ids", side_effect=AssertionError):
            self.sync("--live")
        self.assertEqual(self.config.read_text(), doc)
        self.assertFalse(self.managed.exists())

    def test_same_provider_explicit_cc_switch_catalog_survives_restart(self):
        doc = ('model = "chosen"\nmodel_catalog_json = "cc-switch-model-catalog.json"\n'
               '[model_providers.custom]\nbase_url = "http://localhost"\n')
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("update providers set id='custom', settings_config=?", (json.dumps({"config": doc}),))
        self.config.write_text(doc, encoding="utf-8")
        upstream = self.dir / "cc-switch-model-catalog.json"
        upstream.write_text("custom", encoding="utf-8")
        self.sync("--live")
        self.assertEqual(self.config.read_text(), doc)
        self.assertEqual(upstream.read_text(), "custom")
        self.assertFalse(self.managed.exists())

    def test_edit_during_staging_invalidates_cleanup_including_unlink(self):
        self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
        self.config.write_text('model_catalog_json = "aisc-model-catalog.json"\n', encoding="utf-8")
        stage = A._stage_catalog_file

        def concurrent_edit(*args):
            staged = stage(*args)
            with self.config.open("a", encoding="utf-8") as f:
                f.write("model_auto_compact_token_limit = 75000\n")
            return staged

        with mock.patch.object(A, "_stage_catalog_file", side_effect=concurrent_edit):
            self.sync("--live")
        self.assertEqual(tomllib.loads(self.config.read_text()), {
            "model_catalog_json": self.managed.name, "model_auto_compact_token_limit": 75000})
        self.assertEqual(self.managed.read_bytes(), LEGACY_CATALOG.read_bytes())

    def test_late_response_with_same_id_and_live_config_observes_changed_row(self):
        doc = '[model_providers.custom]\nbase_url = "http://localhost"\n'
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("update providers set id='custom', settings_config=?",
                       (json.dumps({"config": doc}),))
        self.config.write_text(doc, encoding="utf-8")

        def edit_row(*args):
            with catalog_test_db(self.dir / "cc-switch.db") as db:
                db.execute("update providers set meta=?", ('{"apiFormat":"anthropic"}',))
            return ["late-result"]

        with mock.patch.object(A, "_live_fetch_catalog_ids", side_effect=edit_row):
            self.sync("--live")
        self.assertEqual(self.config.read_text(), doc)
        self.assertFalse(self.managed.exists())

    def test_late_empty_response_cannot_remove_new_catalog(self):
        doc = '[model_providers.a]\nbase_url = "http://localhost"\n'
        with catalog_test_db(self.dir / "cc-switch.db") as db:
            db.execute("update providers set id='a', settings_config=?", (json.dumps({"config": doc}),))
        self.config.write_text(doc, encoding="utf-8")
        self.managed.write_bytes(LEGACY_CATALOG.read_bytes())

        def switch_and_sync(*args):
            new_doc = 'model = "selected-b"\n' + doc
            with catalog_test_db(self.dir / "cc-switch.db") as db:
                db.execute("update providers set id='b', settings_config=?",
                           (json.dumps({"config": new_doc}),))
            self.config.write_text(new_doc, encoding="utf-8")
            self.sync()
            return []

        with mock.patch.object(A, "_live_fetch_catalog_ids", side_effect=switch_and_sync):
            self.sync("--live")
        self.assertEqual(tomllib.loads(self.config.read_text())["model"], "selected-b")
        self.assertEqual(json.loads(self.managed.read_bytes())["models"][0]["slug"], "selected-b")

    def test_profile_reference_added_after_unpin_cancels_unlink(self):
        self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
        self.config.write_text('model_catalog_json = "aisc-model-catalog.json"\n', encoding="utf-8")
        replace = Path.replace
        profile = '[profiles.work]\nmodel_catalog_json = "./aisc-model-catalog.json"\n'

        def unpin_then_reference(path, target):
            replace(path, target)
            if target == self.config:
                with self.config.open("a", encoding="utf-8") as f:
                    f.write(profile)

        with mock.patch.object(Path, "replace", unpin_then_reference):
            self.sync("--live")
        self.assertEqual(self.config.read_text(), profile)
        self.assertEqual(self.managed.read_bytes(), LEGACY_CATALOG.read_bytes())

    def test_mutation_and_publication_share_the_same_process_lock(self):
        # A separate SQLite connection cannot enter while either the CLI edit
        # or an atomic publish/unlink is in progress.
        def assert_locked():
            with catalog_test_db(self.dir / ".aisc-catalog-lock.sqlite", timeout=0) as db:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    db.execute("BEGIN IMMEDIATE")

        seed_provider(self.dir, "custom", {}, agent="codex")
        with mock.patch.object(A, "_merge_patch", side_effect=lambda *a: assert_locked() or {}) as merge:
            with mock.patch.object(A, "_cli_add"):
                A.op_edit("codex", "custom", {"patch": {"name": "new"}})
        merge.assert_called_once()
        self.managed.write_bytes(LEGACY_CATALOG.read_bytes())
        self.config.write_text('model_catalog_json = "aisc-model-catalog.json"\n', encoding="utf-8")
        replace, unlink = Path.replace, Path.unlink
        observed = []

        def publish(path, target):
            assert_locked()
            observed.append("config")
            return replace(path, target)

        def remove(path, **kwargs):
            if path == self.managed:
                assert_locked()
                observed.append("catalog")
            return unlink(path, **kwargs)

        with mock.patch.object(Path, "replace", publish), mock.patch.object(Path, "unlink", remove):
            self.sync()
        self.assertEqual(observed, ["config", "catalog"])


class CodexModelCatalogHookTests(unittest.TestCase):
    """codex-adapt 修复轮：切换后自动生成模型目录（零多余操作目标）——
    catalog 文件写入 + config.toml 顶层键注入/回收，所有权规则不碰
    cc-switch/用户的目录。"""

    def setUp(self):
        import os
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {"CC_SWITCH_CONFIG_DIR": str(self.dir)})
        env.start()
        self.addCleanup(env.stop)
        os.environ["CODEX_CONFIG_DIR"] = str(self.dir / ".codex")
        (self.dir / ".codex").mkdir(parents=True)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(os.environ.pop, "CODEX_CONFIG_DIR", None)

    def _config(self, text: str):
        (self.dir / ".codex" / "config.toml").write_text(text, encoding="utf-8")

    def _config_text(self) -> str:
        return (self.dir / ".codex" / "config.toml").read_text(encoding="utf-8")

    ROW = {"id": "deepseek", "settings_config": {}}

    def test_switch_writes_catalog_file_and_injects_key(self):
        self._config('model = "deepseek-v4-pro"\n\n[model_providers.deepseek]\nname = "deepseek"\n')
        A._apply_codex_model_catalog(self.ROW)
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        slugs = [m["slug"] for m in catalog["models"]]
        self.assertEqual(slugs, ["deepseek-v4-pro", "deepseek-v4-flash"])
        self.assertEqual(catalog["models"][0]["context_window"], 1_000_000)
        self.assertEqual(catalog["models"][0]["priority"], 1000)
        # serde-required fields present on every entry
        for entry in catalog["models"]:
            for key in ("slug", "display_name", "supported_reasoning_levels",
                        "shell_type", "visibility", "supported_in_api", "priority",
                        "truncation_policy", "base_instructions"):
                self.assertIn(key, entry)
        # codex's post-parse validation requires instructions; the value
        # mirrors cc-switch's own catalog (live-probed 2026-08-21)
        self.assertEqual(
            catalog["models"][0]["base_instructions"],
            "You are Codex, a coding agent. You and the user share the same "
            "workspace and collaborate to achieve the user's goals.",
        )
        # key injected top-level (before the first table header), absolute path
        text = self._config_text()
        self.assertIn(f'model_catalog_json = "{(self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).as_posix()}"', text)
        self.assertLess(text.index("model_catalog_json"), text.index("[model_providers"))
        # window fallback key also lands top-level; deepseek preset is
        # anthropic (S9a) → the dead web_search hosted tool is disabled
        self.assertIn("model_context_window = 1000000", text)
        self.assertIn('web_search = "disabled"', text)

    def test_live_model_1m_suffix_cleaned_to_catalog_slug(self):
        # the user's claude-convention typo ([1m]) is rewritten to the clean id
        self._config('model = "deepseek-v4-flash[1m]"\n')
        A._apply_codex_model_catalog(self.ROW)
        self.assertIn('model = "deepseek-v4-flash"', self._config_text())
        self.assertNotIn("[1m]", self._config_text())

    def test_custom_provider_gets_single_row_catalog_from_live_model(self):
        self._config('model = "my-custom-model"\n')
        A._apply_codex_model_catalog({"id": "custom-thing", "settings_config": {}})
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual([m["slug"] for m in catalog["models"]], ["my-custom-model"])
        self.assertEqual(catalog["models"][0]["context_window"], 128_000)
        self.assertIn("model_catalog_json", self._config_text())

    def test_switch_takes_over_a_stale_foreign_catalog(self):
        # PP r6 (live report 2026-09-03): config.toml pinned cc-switch's own
        # catalog file — written under the PREVIOUS provider via the TUI
        # mapping page. After switching providers that file is a stale list
        # of the OLD provider's models, yet the deference guard kept it
        # pinned. The switch/catalog-sync paths (override_foreign=True) take
        # over: our file, our key, the NEW provider's preset list.
        foreign = self.dir / ".codex" / "cc-switch-model-catalog.json"
        foreign.write_text(json.dumps({"models": [
            {"slug": "deepseek-v4-pro"}, {"slug": "deepseek-v4-flash"},
        ]}), encoding="utf-8")
        self._config(
            'model = "glm-5.3"\n'
            f'model_catalog_json = "{foreign.as_posix()}"\n'
            '\n[model_providers.zhipu]\nname = "zhipu"\n'
        )
        row = {"id": "zhipu", "settings_config": {}}
        # Default (no override) still DEFERS — the idempotent fast path keeps
        # the user's live TUI intent untouched.
        A._apply_codex_model_catalog(row)
        self.assertNotIn(A._CODEX_CATALOG_FILENAME, self._config_text())
        # The switch path's override takes over with the new provider's list.
        A._apply_codex_model_catalog(row, override_foreign=True)
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual([m["slug"] for m in catalog["models"]], ["glm-5.3"])
        self.assertIn(A._CODEX_CATALOG_FILENAME, self._config_text())
        self.assertNotIn("cc-switch-model-catalog.json", self._config_text())

    def test_catalog_sync_main_envelope_and_takeover(self):
        # PP r6: the catalog-sync main branch passes provider= to _envelope —
        # a live TypeError (the write landed, then the envelope crashed, so
        # every background --live refresh exited nonzero and silently).
        import os
        import sqlite3
        db_dir = self.dir / ".cc-switch"
        db_dir.mkdir(exist_ok=True)
        conn = sqlite3.connect(db_dir / "cc-switch.db")
        conn.execute(
            "CREATE TABLE providers (id TEXT, app_type TEXT, name TEXT, "
            "settings_config TEXT, is_current INTEGER, sort_index INTEGER, "
            "meta TEXT, notes TEXT, website_url TEXT, icon TEXT, "
            "icon_color TEXT)")
        settings = {"config": 'model = "glm-5.3"\n\n[model_providers.zhipu]\n'
                               'name = "zhipu"\n'
                               'base_url = "https://open.bigmodel.cn/api/anthropic"\n'}
        conn.execute(
            "INSERT INTO providers VALUES ('zhipu', 'codex', 'Zhipu', ?, "
            "1, 0, '{}', '', '', '', '')",
            (json.dumps(settings),))
        conn.commit()
        conn.close()
        with mock.patch.dict(
                os.environ,
                {"CC_SWITCH_CONFIG_DIR": str(db_dir),
                 "CODEX_CONFIG_DIR": str(self.dir / ".codex")}):
            self._config('model = "glm-5.3"\n')
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = A.main(["catalog-sync"])
        self.assertEqual(code, 0)
        envelope = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertTrue(envelope["ok"])
        self.assertEqual(envelope["provider"], "zhipu")
        self.assertIn(A._CODEX_CATALOG_FILENAME, self._config_text())

    # --- S9: live model catalog (spike 05) ----------------------------------

    LIVE_ROW = {
        "id": "deepseek",
        "settings_config": {},
        "settings": {"auth": {"OPENAI_API_KEY": "sk-live-9"}},
    }

    def _config_with_base(self):
        self._config(
            'model = "deepseek-v4-pro"\n\n'
            "[model_providers.deepseek]\n"
            'name = "deepseek"\n'
            'base_url = "https://api.deepseek.com"\n'
        )

    def test_curated_catalog_is_never_live_extended(self):
        """2026-09-18 user report: mapped ONE model, /model showed MANY —
        the live merge ran behind curated rows. The mapping table IS the
        contract: curated rows are never silently extended (the live fetch
        must not even fire)."""
        from unittest import mock

        self._config_with_base()
        with mock.patch.object(
            A, "_http_get_json", return_value=(200, {"data": [{"id": "deepseek-v4-next"}]})
        ) as http:
            A._apply_codex_model_catalog(self.LIVE_ROW)
        self.assertEqual(http.call_count, 0)
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(
            [m["slug"] for m in catalog["models"]],
            ["deepseek-v4-pro", "deepseek-v4-flash"],
        )

    def test_live_fetch_fills_an_empty_catalog(self):
        """The live merge's remaining job: a provider with NO curated rows,
        no template fallback, and no model line discovers its /model list
        on first contact — merge fills from scratch."""
        from unittest import mock

        # Provider block only — no `model =` line, so the live-model
        # fallback has nothing to pin and the merge owns the catalog.
        self._config(
            "[model_providers.custom-live]\n"
            'name = "custom-live"\n'
            'base_url = "https://api.deepseek.com"\n'
        )
        row = {
            "id": "custom-live",  # not a template → no preset catalog fallback
            "settings_config": {},
            "settings": {"auth": {"OPENAI_API_KEY": "fixture-copied"},
                         "config": '[model_providers.custom-live]\nbase_url="https://custom.invalid"\n'
                                   'api_key="fixture-current"'},
        }
        payload = {"data": [
            {"id": "deepseek-v4-next"},
            {"id": "text-embedding-3"},  # embedding junk — dropped
        ]}
        with mock.patch.object(
            A, "_http_get_json", return_value=(200, payload)
        ) as http:
            A._apply_codex_model_catalog(row)
        self.assertEqual(http.call_count, 1)
        self.assertEqual(http.call_args.args[0], "https://custom.invalid/v1/models")
        self.assertEqual(http.call_args.args[1]["Authorization"], "Bearer fixture-current")
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        slugs = [m["slug"] for m in catalog["models"]]
        self.assertIn("deepseek-v4-next", slugs)
        self.assertNotIn("text-embedding-3", slugs)

    def test_live_catalog_survives_a_non_utf8_system_encoding(self):
        log_path = self.dir / "catalog.log"
        real_open = open

        def system_open(path, mode, **kwargs):
            # Simulate Windows cp1252 when a caller omits an encoding.
            self.assertEqual(path, "/tmp/aisc-live-catalog.log")
            return real_open(log_path, mode, encoding=kwargs.get("encoding", "cp1252"))

        with mock.patch.object(A, "open", side_effect=system_open, create=True):
            self.test_live_fetch_fills_an_empty_catalog()
        self.assertIn("→ 2 ids", log_path.read_text(encoding="utf-8"))

    def test_live_catalog_survives_diagnostic_write_errors(self):
        for error in (OSError("diagnostic disk unavailable"),
                      UnicodeEncodeError("cp1252", "→", 0, 1, "not representable")):
            with self.subTest(error=type(error).__name__):
                log = mock.mock_open()
                log.return_value.write.side_effect = error
                with mock.patch.object(A, "open", log, create=True):
                    self.test_live_fetch_fills_an_empty_catalog()

    def test_catalog_default_reasoning_follows_config_effort(self):
        """D-7 (2026-09-19 user report 思考深度没有生效): the 思考深度
        dropdown writes config model_reasoning_effort — the generated
        catalog's per-model default must follow it unless the mapping cell
        declares its own default."""
        self._config(
            'model = "glm-5.3"\n'
            'model_reasoning_effort = "medium"\n\n'
            "[model_providers.zhipu]\n"
            'name = "zhipu"\n'
            'base_url = "https://open.bigmodel.cn/api/anthropic"\n'
        )
        row = {
            "id": "zhipu",
            "settings_config": {},
            "settings": {
                "auth": {"OPENAI_API_KEY": "sk-z-1"},
                "modelCatalog": {"models": [
                    {"model": "glm-5.3", "contextWindow": 1_000_000,
                     "reasoning_levels": ["minimal", "low", "medium", "high"]},
                ]},
            },
        }
        A._apply_codex_model_catalog(row, live=False)
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        entry = catalog["models"][0]
        self.assertEqual([lv["effort"] for lv in entry["supported_reasoning_levels"]],
                         ["minimal", "low", "medium", "high"])
        # No explicit cell default → the config effort IS the default.
        self.assertEqual(entry["default_reasoning_level"], "medium")
        # An EXPLICIT cell default beats the config value.
        row["settings"]["modelCatalog"]["models"][0]["default_reasoning_level"] = "low"
        A._apply_codex_model_catalog(row, live=False)
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(catalog["models"][0]["default_reasoning_level"], "low")

    def test_live_fetch_failure_keeps_the_static_catalog(self):
        from unittest import mock

        self._config_with_base()
        with mock.patch.object(A, "_http_get_json", return_value=(0, None)):
            A._apply_codex_model_catalog(self.LIVE_ROW)
        catalog = json.loads(
            (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(
            [m["slug"] for m in catalog["models"]],
            ["deepseek-v4-pro", "deepseek-v4-flash"],
        )

    def test_live_fetch_skipped_without_a_key(self):
        from unittest import mock

        self._config_with_base()
        row = {"id": "deepseek", "settings_config": {}}  # no auth key
        with mock.patch.object(A, "_http_get_json") as http:
            A._apply_codex_model_catalog(row)
        http.assert_not_called()

    def test_merge_caps_and_dedupes(self):
        static = [{"model": "m1", "contextWindow": 1_000_000}]
        merged = A._merge_live_catalog_models(
            static, ["m1"] + [f"gen-{i}" for i in range(80)]
        )
        self.assertEqual(len(merged), 1 + A._LIVE_APPEND_CAP)
        # S9c: version-descending — gen-49 is the highest among the
        # capped-50 appended (gen-0..49), so it sorts first.
        self.assertEqual(merged[0]["model"], "gen-49")
        self.assertIn("m1", [m["model"] for m in merged])  # still present
        self.assertEqual(merged[-1]["contextWindow"], 1_000_000)

    def test_official_switch_removes_our_key_and_file(self):
        self._config(
            'model_catalog_json = "%s"\n\n[t]\na = 1\n'
            % (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).as_posix()
        )
        (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).write_bytes(LEGACY_CATALOG.read_bytes())
        A._apply_codex_model_catalog(None)
        self.assertNotIn("model_catalog_json", self._config_text())
        self.assertFalse((self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).exists())

    def test_foreign_catalog_value_is_never_touched(self):
        foreign = 'model_catalog_json = "cc-switch-model-catalog.json"\n'
        self._config(foreign)
        A._apply_codex_model_catalog(self.ROW)
        self.assertIn("cc-switch-model-catalog.json", self._config_text())

    def test_row_without_model_or_catalog_removes_our_stale_key(self):
        self._config(
            'model_catalog_json = "%s"\n'
            % (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).as_posix()
        )
        (self.dir / ".codex" / A._CODEX_CATALOG_FILENAME).write_bytes(LEGACY_CATALOG.read_bytes())
        A._apply_codex_model_catalog({"id": "x", "settings_config": {}})
        self.assertNotIn("model_catalog_json", self._config_text())


if __name__ == "__main__":
    unittest.main()


class ProviderParityTests(AdapterTestCase):
    """PP (D-12, 2026-09-03): desktop-parity fields — upstream format,
    display columns, and the codex mapping catalog."""

    def test_api_format_priority_meta_over_preset_over_default(self):
        toml = ('model_provider = "d"\n[model_providers.d]\n'
                'base_url = "https://x"\n')
        # meta wins over everything
        row_meta = {"id": "deepseek", "settings": {"auth": {}, "config": toml},
                    "meta": {"apiFormat": "anthropic"}}
        self.assertEqual(A.resolve_api_format("codex", row_meta), "anthropic")
        # no meta -> preset declaration (deepseek preset says anthropic)
        row_preset = {"id": "deepseek", "settings": {"auth": {}, "config": toml},
                      "meta": {}}
        self.assertEqual(A.resolve_api_format("codex", row_preset), "anthropic")
        # unknown id (no preset) -> agent default
        row_unknown = {"id": "my-own", "settings": {"auth": {}, "config": toml},
                       "meta": {}}
        self.assertEqual(A.resolve_api_format("codex", row_unknown),
                         "openai_responses")
        self.assertEqual(A.resolve_api_format("claude", row_unknown), "anthropic")

    def test_provider_view_surfaces_pp_fields_secret_free(self):
        toml = ('model_provider = "d"\n[model_providers.d]\n'
                'base_url = "https://x"\n')
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {"OPENAI_API_KEY": "sk-secret-value-1"},
                                "config": toml,
                                "modelCatalog": {"models": [
                                    {"model": "m1", "contextWindow": 64000,
                                     "display_name": "M One"}]}},
                      meta={"apiFormat": "openai_chat"},
                      notes="my note", website_url="https://deepseek.com",
                      icon="star", icon_color="#ff0")
        views = A.op_list("codex")
        v = next(x for x in views if x["id"] == "deepseek")
        self.assertEqual(v["api_format"], "openai_chat")
        self.assertEqual(v["notes"], "my note")
        self.assertEqual(v["website_url"], "https://deepseek.com")
        self.assertEqual(v["icon"], "star")
        self.assertEqual(v["icon_color"], "#ff0")
        self.assertEqual(v["model_catalog"], [
            {"model": "m1", "display_name": "M One", "context_window": 64000}])
        # secret-free: no key anywhere in the view
        self.assertNotIn("sk-secret-value-1", json.dumps(views))

    def test_edit_patch_writes_format_and_display_columns_through_dance(self):
        self._install_dance_cli()
        seed_provider(self.dir, "kimi", {"ANTHROPIC_BASE_URL": "https://kimi"})
        seed_provider(self.dir, "zhipu", CLAUDE_ENV, is_current=True,
                      notes="old note", icon="old-icon")
        views = A.op_edit("claude", "zhipu", {"patch": {
            "api_format": "openai_responses",
            "notes": "new note",
            "icon": "zap",
            "icon_color": "#0f0",
        }})
        v = next(x for x in views if x["id"] == "zhipu")
        self.assertEqual(v["api_format"], "openai_responses")
        self.assertEqual(v["notes"], "new note")
        self.assertEqual(v["icon"], "zap")
        self.assertEqual(v["icon_color"], "#0f0")
        # (currency through the dance is covered by the EditDance suite; the
        # dance CLI does not flip db is_current on switch)

    def test_edit_rejects_unknown_api_format(self):
        seed_provider(self.dir, "zhipu", CLAUDE_ENV, is_current=True)
        with self.assertRaises(A.AdapterError) as ctx:
            A.op_edit("claude", "zhipu", {"patch": {"api_format": "grpc"}})
        self.assertIn("api_format", ctx.exception.message)

    def test_add_persists_extras(self):
        self._install_dance_cli()
        views = A.op_add("claude", {
            "mode": "custom", "id": "acme", "name": "Acme",
            "base_url": "https://acme", "api_key": "sk-acme-key-123",
            "api_format": "openai_chat",
            "notes": "acme note", "website_url": "https://acme.dev",
            "icon": "bolt", "icon_color": "#00f",
        })
        v = next(x for x in views if x["id"] == "acme")
        self.assertEqual(v["api_format"], "openai_chat")
        self.assertEqual(v["notes"], "acme note")
        self.assertEqual(v["website_url"], "https://acme.dev")
        self.assertEqual(v["icon"], "bolt")
        self.assertEqual(v["icon_color"], "#00f")

    def test_codex_edit_mapping_patch_replaces_catalog(self):
        self._install_dance_cli()
        toml = ('model_provider = "d"\n[model_providers.d]\n'
                'base_url = "https://x"\n')
        seed_provider(self.dir, "kimi", {}, agent="codex",
                      settings={"auth": {}, "config": toml + 'x = "k"\n'})
        seed_provider(self.dir, "deepseek", {}, agent="codex", is_current=True,
                      settings={"auth": {}, "config": toml,
                                "modelCatalog": {"models": [
                                    {"model": "old-model", "contextWindow": 1}]}})
        views = A.op_edit("codex", "deepseek", {"patch": {
            "model_catalog": {"models": [
                {"model": "new-a", "contextWindow": 128000,
                 "display_name": "A"},
                {"model": "", "contextWindow": 5},      # dropped: no model
                {"model": "new-b"},                     # default window
            ]},
        }})
        v = next(x for x in views if x["id"] == "deepseek")
        self.assertEqual(
            v["model_catalog"],
            [{"model": "new-a", "display_name": "A", "context_window": 128000},
             {"model": "new-b", "display_name": "", "context_window": 128000}],
        )


class B2AddFidelityTests(AdapterTestCase):
    """b2 (v2.1.14): add-page fidelity — the inline probe joins the template's
    declared OpenAI-side base, the snake_case catalog survives the first
    save, and claude preset rows get the same preset-base candidate codex
    rows already had."""

    def test_inline_probe_template_base_joins_candidates(self):
        # zhipu: the add form prefills the anthropic endpoint while the real
        # model list lives on the template's OpenAI side (/api/paas/v4).
        from unittest import mock

        def fake_fetch(base, key, timeout=15.0, bearer_only=False, log_path="", **_kw):
            if base == "https://open.bigmodel.cn/api/paas/v4":
                return ["glm-5.3", "glm-5.2"]
            return None

        with mock.patch.object(A, "_openai_compatible_models", side_effect=fake_fetch):
            result = A._fetch_models_inline(
                "codex", "https://open.bigmodel.cn/api/anthropic", "sk-x", "zhipu")
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], ["glm-5.3", "glm-5.2"])
        # Without the template hint the same probe fails closed.
        with mock.patch.object(A, "_openai_compatible_models", side_effect=fake_fetch):
            result = A._fetch_models_inline(
                "codex", "https://open.bigmodel.cn/api/anthropic", "sk-x")
        self.assertFalse(result["available"])

    def test_inline_probe_template_id_rides_stdin(self):
        # The request document carries template_id; main() threads it into
        # the inline probe (b2 wire change).
        from unittest import mock

        seen: list[str] = []
        with mock.patch.object(
            A, "_fetch_models_inline",
            side_effect=lambda agent, base, key, template_id="": (
                seen.append(template_id)
                or {"available": True, "models": ["m"], "message": ""}),
        ):
            buf = io.StringIO()
            with redirect_stdout(buf), mock.patch.object(
                sys, "stdin",
                io.StringIO(json.dumps({"base_url": "https://f.example",
                                        "api_key": "k",
                                        "template_id": "zhipu"})),
            ):
                code = A.main(["fetch-models", "--agent", "codex"])
        self.assertEqual(code, 0)
        envelope = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertTrue(envelope["ok"])
        self.assertEqual(seen, ["zhipu"])

    def test_claude_preset_row_uses_declared_openai_base(self):
        # b2: symmetric with the codex branch — the env (anthropic) base is
        # dead but the preset's declared OpenAI-side base serves the list.
        seed_provider(self.dir, "deepseek", {
            "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-live-abcdef123456",
        })
        self.cli.stub_stdout("Fetching…\nError: HTTP 401\n")  # CLI fallback dead

        def fake_http(url, headers, timeout):
            if url == "https://api.deepseek.com/v1/models":
                return 200, {"data": [{"id": "deepseek-v4-pro[1m]"}]}
            return 404, None

        orig_http = A._http_get_json
        A._http_get_json = fake_http
        try:
            result = A.op_fetch_models("claude", "deepseek")
        finally:
            A._http_get_json = orig_http
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], ["deepseek-v4-pro[1m]"])

    def test_custom_codex_add_accepts_snake_model_catalog(self):
        # b2 (H2): the UI's add request sends snake_case model_catalog; the
        # add path used to read only modelCatalog and silently dropped it.
        A.op_add("codex", {"mode": "custom", "id": "mine", "name": "Mine",
                           "base_url": "https://api.mine",
                           "model": "glm-5.3",
                           "model_catalog": {"models": [
                               {"model": "glm-5.3", "contextWindow": 200000}]}})
        sent = json.loads(self.cli.calls[0].stdin_text)
        self.assertIn("modelCatalog", sent)
        self.assertEqual(sent["modelCatalog"]["models"][0]["model"], "glm-5.3")
        self.assertIn('model = "glm-5.3"', sent["config"])


class B7PresetAddOverridesTests(AdapterTestCase):
    """b7 (user verdict, T3-1): the advanced mapping layer rides the PRESET
    (simple) add as overrides on the template baseline — cc-switch parity.
    This is the H2 root cause closed for real (the first save keeps it)."""

    def test_preset_claude_add_applies_env_role_overrides(self):
        A.op_add("claude", {
            "mode": "simple", "id": "deepseek", "provider": "deepseek",
            "base_url": "https://api.deepseek.com/anthropic",
            "api_key": "sk-live-abcdef123456",
            "env": {"ANTHROPIC_MODEL": "deepseek-v4-pro[1m]"},
        })
        sent = json.loads(self.cli.calls[0].stdin_text)
        env = sent["env"]
        self.assertEqual(env["ANTHROPIC_MODEL"], "deepseek-v4-pro[1m]")
        # the template baseline survives underneath the override
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://api.deepseek.com/anthropic")
        self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "sk-live-abcdef123456")

    def test_preset_codex_add_applies_model_and_catalog(self):
        A.op_add("codex", {
            "mode": "simple", "id": "zhipu", "provider": "zhipu",
            "base_url": "https://open.bigmodel.cn/api/anthropic",
            "api_key": "sk-zhipu-1",
            "model": "glm-5.3",
            "model_catalog": {"models": [{"model": "glm-5.3",
                                          "contextWindow": 200000}]},
        })
        sent = json.loads(self.cli.calls[0].stdin_text)
        self.assertIn('model = "glm-5.3"', sent["config"])
        # exactly ONE model line (the template default replaced, not doubled)
        self.assertEqual(sent["config"].count("model = "), 1)
        self.assertEqual(sent["modelCatalog"]["models"][0]["model"], "glm-5.3")


    def test_edit_dance_treats_written_row_as_success(self):
        """b8 (#4, user report): the CLI's failure heuristics can misfire
        AFTER writing the row — the old unconditional restore then tripped
        UNIQUE(id, app_type) as a raw "db restore failed". A written row
        means the re-add de-facto succeeded: continue the dance."""
        from unittest import mock

        self._install_dance_cli()
        seed_provider(self.dir, "zhipu", {
            "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/anthropic",
            "ANTHROPIC_AUTH_TOKEN": "sk-zhipu-key-2222",
        })
        real = A._cli_add

        def write_then_raise(*a, **k):
            real(*a, **k)
            raise A.AdapterError(
                A.ERR_BAD_REQUEST, "exit 1: stderr contained 'error' after write")

        with mock.patch.object(A, "_cli_add", side_effect=write_then_raise):
            rows = A.op_edit("claude", "zhipu", {
                "patch": {"model": "glm-5.2"}, "api_key": "sk-rotated-4444",
            })
        # No raise; the row survived with the NEW key (written by the CLI),
        # and the other row is untouched.
        row = next(r for r in rows if r["id"] == "zhipu")
        self.assertTrue(row["has_api_key"])
        self.assertIn("glm-5.2", json.dumps(row["role_env"]))


class FetchModelsProbePassthroughTests(unittest.TestCase):
    """b9 (#4, user report): cmd_cc_switch_fetch_models used to forward only
    {"api_key"} — the add-mode inline probe (base_url/template_id) reached
    the adapter EMPTY and died on the id gate. The whole probe document must
    pass through."""

    def test_add_mode_probe_document_forwards_in_full(self):
        from aisc.cli.commands import cc_switch as cs
        from aisc.application import cc_switch_provider as prov

        captured: dict = {}

        def fake_fetch(**kw):
            captured.update(kw)
            return {"available": False, "models": [], "message": ""}

        args = argparse.Namespace(runtime_id="rid-1", agent="claude",
                                  provider_id="", workspace=".")
        doc = json.dumps({
            "base_url": "https://open.bigmodel.cn/api/anthropic",
            "api_key": "sk-x", "template_id": "zhipu"})
        with mock.patch.object(prov, "fetch_models", side_effect=fake_fetch),                 mock.patch.object(sys, "stdin", io.StringIO(doc)):
            cs.cmd_cc_switch_fetch_models(args)
        self.assertEqual(captured["request"], {
            "base_url": "https://open.bigmodel.cn/api/anthropic",
            "api_key": "sk-x", "template_id": "zhipu"})

    def test_row_mode_without_stdin_forwards_none(self):
        from aisc.cli.commands import cc_switch as cs
        from aisc.application import cc_switch_provider as prov

        captured: dict = {}

        def fake_fetch(**kw):
            captured.update(kw)
            return {"available": False, "models": [], "message": ""}

        args = argparse.Namespace(runtime_id="rid-1", agent="claude",
                                  provider_id="zhipu", workspace=".")
        with mock.patch.object(prov, "fetch_models", side_effect=fake_fetch),                 mock.patch.object(sys, "stdin", io.StringIO("")):
            cs.cmd_cc_switch_fetch_models(args)
        self.assertIsNone(captured["request"])
