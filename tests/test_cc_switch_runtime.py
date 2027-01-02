"""Regression tests for the AISC/cc-switch runtime wiring."""

import io
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
SKILLS_HELPER_PATH = ROOT / "container" / "cc_switch_skills.py"
SKILLS_HELPER_SPEC = importlib.util.spec_from_file_location(
    "aisc_cc_switch_skills",
    SKILLS_HELPER_PATH,
)
assert SKILLS_HELPER_SPEC and SKILLS_HELPER_SPEC.loader
SKILLS_HELPER = importlib.util.module_from_spec(SKILLS_HELPER_SPEC)
SKILLS_HELPER_SPEC.loader.exec_module(SKILLS_HELPER)

PROVIDER_HELPER_PATH = ROOT / "container" / "lib" / "cc_switch_preset_providers.py"
PROVIDER_HELPER_SPEC = importlib.util.spec_from_file_location(
    "aisc_cc_switch_preset_providers",
    PROVIDER_HELPER_PATH,
)
assert PROVIDER_HELPER_SPEC and PROVIDER_HELPER_SPEC.loader
PROVIDER_HELPER = importlib.util.module_from_spec(PROVIDER_HELPER_SPEC)
PROVIDER_HELPER_SPEC.loader.exec_module(PROVIDER_HELPER)


class CcSwitchRuntimeTests(unittest.TestCase):
    def test_entrypoint_uses_scope_local_cc_switch_config_without_legacy_catalog(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")

        self.assertIn('CC_SWITCH_CONFIG_DIR="$TEMP_HOME/.cc-switch"', entrypoint)
        # Stage 7: project scope mounts the data root at /root/.cc-switch
        # (legacy /root/app layout stays as the old-host fallback).
        self.assertIn('CC_SWITCH_CONFIG_DIR="$PROJECT_CC_SWITCH_DIR"', entrypoint)
        self.assertIn('PROJECT_CC_SWITCH_DIR="/root/.cc-switch"', entrypoint)
        self.assertIn('PROJECT_CC_SWITCH_DIR="/root/app/.cc-switch"', entrypoint)
        self.assertIn("export CC_SWITCH_CONFIG_DIR", entrypoint)
        self.assertNotIn("PROVIDERS_JSON", entrypoint)
        self.assertNotIn("providers.json", entrypoint)
        self.assertNotIn("AISC_DIR", entrypoint)
        self.assertNotIn(".aisc/secrets", entrypoint)

    def test_entrypoint_starts_default_daemon_before_handoff(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")

        daemon_start = entrypoint.index("cc-switch daemon start")
        process_handoff = entrypoint.rindex('exec "$@"')
        self.assertLess(daemon_start, process_handoff)
        self.assertIn(
            'cc-switch daemon start --detach >"$CC_SWITCH_DAEMON_LOG" 2>&1',
            entrypoint,
        )
        self.assertNotIn(
            'cc-switch daemon start >"$CC_SWITCH_DAEMON_LOG" 2>&1 &',
            entrypoint,
        )
        readiness_check = entrypoint.index('CC_SWITCH_DAEMON_READY=1', daemon_start)
        # 复测第 2 轮（2026-08-21）：无条件 `proxy -a claude enable` 已被
        # preset 模块的 --reconcile 对账取代（proxy 跟随当前 provider）。
        reconcile = entrypoint.index(
            "cc_switch_preset_providers.py", daemon_start
        )
        self.assertLess(readiness_check, reconcile)
        self.assertIn("--reconcile", entrypoint)
        self.assertNotIn("cc-switch proxy -a claude enable", entrypoint)
        self.assertIn('if [ "$CC_SWITCH_DAEMON_READY" = "1" ]; then', entrypoint)

    def test_entrypoint_menu_opens_cc_switch_management_tui(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")

        menu_prompt = entrypoint.index('read -r -p "输入 1、2、3 或 4 [默认 1]: "')
        cc_switch_option = entrypoint.index(
            'echo "  4) cc-switch 打开 Provider、路由与 Skills 管理界面"'
        )
        cc_switch_handoff = entrypoint.index(
            '4) echo "▶️  启动 cc-switch 管理界面..."; exec cc-switch ;;'
        )

        self.assertLess(cc_switch_option, menu_prompt)
        self.assertLess(menu_prompt, cc_switch_handoff)

    def test_entrypoint_initializes_codex_provider_without_enabling_route(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")

        daemon_ready = entrypoint.index(
            'if [ "$CC_SWITCH_DAEMON_READY" = "1" ]; then'
        )
        current_check = entrypoint.index(
            "cc-switch -a codex provider current", daemon_ready
        )
        import_live = entrypoint.index(
            "cc-switch -a codex provider import-live", current_check
        )
        official_fallback = entrypoint.index(
            "cc-switch -a codex provider switch codex-official", import_live
        )

        self.assertIn('[ -s "$CODEX_CONFIG_DIR/config.toml" ]', entrypoint)
        self.assertLess(entrypoint.index("python3 /usr/local/bin/lib/model_routes.py"),
                        entrypoint.index("cc-switch proxy -a claude config"))
        self.assertIn('[ "$CODEX_PROVIDER_MODE" = "direct" ]', entrypoint[daemon_ready:current_check])
        self.assertLess(current_check, import_live)
        self.assertLess(import_live, official_fallback)
        codex_proxy_enable_commands = [
            line
            for line in entrypoint.splitlines()
            if line.strip().startswith("cc-switch proxy -a codex enable")
        ]
        self.assertEqual([], codex_proxy_enable_commands)
        # 两个 agent 的路由都由 --reconcile 按当前 provider 对账（复测第 2
        # 轮）：不再有「Codex 未自动启用」的提示——真实 provider 当前时
        # reconcile 会显式 enable。
        self.assertIn("--reconcile", entrypoint)

    def test_entrypoint_does_not_register_factory_skills(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")

        self.assertNotIn("cc_switch_skills.py", entrypoint)
        self.assertNotIn("CC_SWITCH_SKILLS_HOME", entrypoint)
        self.assertNotIn("cc-switch skills import-from-apps", entrypoint)
        self.assertNotIn("COPY container/cc-switch-skills/", dockerfile)
        self.assertNotIn(
            "COPY container/cc_switch_skills.py /usr/local/bin/lib/cc_switch_skills.py",
            dockerfile,
        )
        self.assertNotIn("/opt/aisc/skills/.aisc-bundle.sha256", dockerfile)

    def test_codex_wrapper_defaults_to_full_container_permissions(self):
        wrapper = (ROOT / "container" / "codex-wrapper").read_text(encoding="utf-8")

        self.assertIn("--dangerously-bypass-approvals-and-sandbox", wrapper)
        self.assertIn("--dangerously-bypass-hook-trust", wrapper)
        self.assertIn("has_permission_flag", wrapper)
        self.assertIn('exec codex-real "$@"', wrapper)

    def test_cc_switch_wrapper_maps_temp_scope_and_defaults_project_to_root_app(self):
        wrapper = (ROOT / "container" / "cc-switch-wrapper").read_text(
            encoding="utf-8"
        )
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")

        self.assertIn('export HOME="/tmp/aisc-home"', wrapper)
        self.assertIn('export HOME="/root/app"', wrapper)
        self.assertIn('command=(cc-switch-real)', wrapper)
        self.assertIn('exec "${command[@]}" "$@"', wrapper)
        self.assertIn(
            "COPY container/cc-switch-wrapper /usr/local/bin/cc-switch", dockerfile
        )
        self.assertIn("/usr/local/bin/cc-switch-real", dockerfile)

    def test_entrypoint_runs_as_sandboxed_root_without_permission_churn(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")

        self.assertIn('export IS_SANDBOX="${IS_SANDBOX:-1}"', entrypoint)
        self.assertIn('CC_SWITCH_CONFIG_DIR="$PROJECT_CC_SWITCH_DIR"', entrypoint)
        self.assertNotIn("chown -R", entrypoint)
        self.assertNotIn("cleanup_permissions", entrypoint)

    def test_docker_image_contains_copyable_codex_factory_directory(self):
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")

        self.assertIn("/opt/aisc/factory/.codex/config.toml", dockerfile)
        self.assertNotIn("COPY container/_bundle/skills/", dockerfile)
        self.assertIn("COPY container/global-claude.md /opt/aisc/factory/.codex/AGENTS.md", dockerfile)
        self.assertIn("WORKDIR /root/app", dockerfile)
        self.assertIn('ENV PATH="/opt/aisc/venv/bin:${PATH}"', dockerfile)
        self.assertIn("ENV IS_SANDBOX=1", dockerfile)
        self.assertIn("USER root", dockerfile)
        self.assertNotIn("USER AISC", dockerfile)
        self.assertNotIn("/home/AISC", dockerfile)
        self.assertNotIn(
            "codex --version >/dev/null 2>&1 || true",
            dockerfile,
        )

    def test_run_plan_uses_root_mounts_without_user_override(self):
        from aisc.domain.models import RunPlan

        argv = RunPlan(
            workspace="/tmp/workspace",
            name="aisc-test",
        ).docker_argv

        self.assertNotIn("--user", argv)
        self.assertIn("/tmp/workspace:/root/app", argv)
        self.assertNotIn("/tmp/workspace/.aisc:/root/app/.aisc", argv)

    def test_legacy_cs_provider_catalog_and_secret_store_are_removed(self):
        removed = (
            "container/claude-switch",
            "config/providers.json",
            "src/aisc/adapters/config_source.py",
            "src/aisc/adapters/secret_store.py",
            "src/aisc/application/provider_service.py",
            # Note: src/aisc/cli/commands/provider.py is intentionally NOT here --
            # S0.4 re-adds it for `aisc provider current` (contract §七), a
            # different, secret-free observability command. The legacy
            # cs/secret_store infrastructure it guards is still covered below.
        )
        for relative_path in removed:
            self.assertFalse((ROOT / relative_path).exists(), relative_path)

        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")
        self.assertNotIn("/usr/local/bin/cs", dockerfile)
        self.assertNotIn("container/claude-switch", dockerfile)

    def test_quick_switch_delegates_directly_to_cc_switch(self):
        from aisc.cli.commands.container import _build_switch_argv

        argv = _build_switch_argv("aisc-test", "deepseek")
        self.assertEqual(
            argv[-7:],
            ["--", "cc-switch", "-a", "claude", "provider", "switch", "deepseek"],
        )
        self.assertNotIn("cs", argv)

    def test_provider_key_command_opens_editor_without_secret_argv(self):
        from aisc.cli.commands.container import _build_provider_edit_argv

        argv = _build_provider_edit_argv("aisc-test", "codex", "deepseek")

        self.assertEqual(
            argv[-7:],
            ["--", "cc-switch", "-a", "codex", "provider", "edit", "deepseek"],
        )
        self.assertNotIn("set-key", argv)

    def test_provider_key_command_rejects_positional_secret(self):
        from aisc.cli.main import _build_parser

        with patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                _build_parser().parse_args(
                    ["provider", "set-key", "deepseek", "secret-must-not-be-accepted"]
                )

        self.assertEqual(raised.exception.code, 2)

    def test_aisc_config_schema_no_longer_owns_provider_or_auth(self):
        from aisc.schemas.config_schema import validate_config

        issues = validate_config(
            {
                "schema_version": 1,
                "provider": {
                    "id": "legacy",
                    "auth": {"secret_ref": "provider:legacy"},
                },
            }
        )
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].reason_code, "unknown_key")

    def test_docker_exec_wrapper_preserves_cc_switch_runtime_paths(self):
        from aisc.cli.commands.container import _SCOPE_WRAPPER

        for name in (
            "CLAUDE_CONFIG_DIR",
            "CC_SWITCH_CONFIG_DIR",
            "CODEX_CONFIG_DIR",
            "CODEX_HOME",
        ):
            self.assertIn(f"{name}=*", _SCOPE_WRAPPER)
            self.assertIn(name, _SCOPE_WRAPPER.rsplit("export ", 1)[1])
        self.assertNotIn("AISC_DIR", _SCOPE_WRAPPER)
        self.assertNotIn("PROVIDERS_JSON", _SCOPE_WRAPPER)

    @unittest.skipUnless(os.name == "posix", "scope wrapper reads /proc/1/environ (Linux containers)")
    def test_docker_exec_wrapper_restores_literal_values(self):
        from aisc.cli.commands.container import _SCOPE_WRAPPER

        values = {
            "CLAUDE_CONFIG_DIR": "/tmp/claude config",
            "CC_SWITCH_CONFIG_DIR": "/tmp/.aisc/.cc-switch",
            "CODEX_CONFIG_DIR": "/tmp/codex config",
            "CODEX_HOME": "/tmp/codex config",
        }
        environ = b"\0".join(
            f"{key}={value}".encode() for key, value in values.items()
        ) + b"\0"
        with tempfile.NamedTemporaryFile() as source:
            source.write(environ)
            source.flush()
            proc = subprocess.run(
                [
                    "bash", "-c", _SCOPE_WRAPPER, "aisc-scope",
                    source.name, "--", "bash", "-c",
                    'printf "%s\\n" "$CC_SWITCH_CONFIG_DIR" "$CODEX_CONFIG_DIR"',
                ],
                check=False,
                capture_output=True,
                text=True,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout.splitlines(),
            [
                values["CC_SWITCH_CONFIG_DIR"],
                values["CODEX_CONFIG_DIR"],
            ],
        )

    @unittest.skipUnless(shutil.which("node"), "node is required")
    def test_clash_yaml_gets_loopback_rules_before_existing_rules(self):
        builder = ROOT / "container" / "mihomo-build-config.js"
        source_text = """mixed-port: 7890
proxies: []
proxy-groups: []
rules:
  - DOMAIN,example.com,PROXY
  - MATCH,DIRECT
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source.yaml"
            output = Path(temp_dir) / "config.yaml"
            source.write_text(source_text, encoding="utf-8")

            proc = subprocess.run(
                ["node", str(builder), str(source), str(output)],
                check=False,
                capture_output=True,
                text=True,
            )
            rendered = output.read_text(encoding="utf-8") if output.exists() else ""

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rendered.count("IP-CIDR,127.0.0.0/8,DIRECT"), 1)
        self.assertEqual(rendered.count("DOMAIN-KEYWORD,localhost,DIRECT"), 1)
        self.assertLess(
            rendered.index("IP-CIDR,127.0.0.0/8,DIRECT"),
            rendered.index("DOMAIN,example.com,PROXY"),
        )
        self.assertIn("tun:\n  enable: true", rendered)


class CcSwitchProviderPresetTests(unittest.TestCase):
    def _create_v5_database(self, config_dir: Path, *, reject_id: str = "") -> None:
        check = f"CHECK (id != '{reject_id}')" if reject_id else ""
        db = sqlite3.connect(config_dir / "cc-switch.db")
        db.execute(
            f"""
            CREATE TABLE providers (
                id TEXT NOT NULL {check},
                app_type TEXT NOT NULL,
                name TEXT NOT NULL,
                settings_config TEXT NOT NULL,
                website_url TEXT,
                category TEXT,
                created_at INTEGER NOT NULL,
                sort_index INTEGER NOT NULL DEFAULT 0,
                notes TEXT,
                icon TEXT,
                icon_color TEXT,
                meta TEXT,
                is_current INTEGER NOT NULL DEFAULT 0,
                in_failover_queue INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (id, app_type)
            )
            """
        )
        db.commit()
        db.close()

    def test_migration_stamps_independent_agent_markers(self):
        """D-6.7: the default action is the deprovision migration — it
        stamps per-agent markers and never inserts provider rows."""
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir = Path(temp_dir)
            self._create_v5_database(config_dir)
            log = io.StringIO()

            for agent in ("claude", "codex"):
                removed = PROVIDER_HELPER.migrate_deprovisioned(
                    config_dir, agent, PROVIDER_HELPER.preset_revision(agent), log
                )
                self.assertEqual(removed, 0)

            db = sqlite3.connect(config_dir / "cc-switch.db")
            rows = db.execute(
                "SELECT app_type FROM providers"
            ).fetchall()
            db.close()

            claude_marker = PROVIDER_HELPER.marker_path(config_dir, "claude")
            codex_marker = PROVIDER_HELPER.marker_path(config_dir, "codex")

            self.assertEqual(rows, [])  # nothing seeded — templates are add-only
            self.assertTrue(claude_marker.name.endswith("-claude.sha256"))
            self.assertTrue(codex_marker.name.endswith("-codex.sha256"))
            self.assertTrue(claude_marker.is_file() and codex_marker.is_file())

    def test_claude_presets_point_at_anthropic_endpoints(self):
        # DeepSeek/Zhipu/Kimi expose a dedicated /anthropic endpoint distinct
        # from their OpenAI base_url; the claude template must prefer it so
        # Claude Code speaks the Messages API to the right URL.
        expected = {
            "deepseek": "https://api.deepseek.com/anthropic",
            "zhipu": "https://open.bigmodel.cn/api/anthropic",
            "kimi": "https://api.moonshot.cn/anthropic",
        }
        by_id = {p["id"]: p for p in PROVIDER_HELPER.PRESET_PROVIDERS}
        for provider_id, anthropic_url in expected.items():
            settings = PROVIDER_HELPER._settings_config("claude", by_id[provider_id])
            self.assertEqual(settings["env"]["ANTHROPIC_BASE_URL"], anthropic_url)

        # S9a: volcengine now HAS a documented anthropic endpoint; the
        # claude side points at it like every other template.
        volc = by_id["volcengine-ark"]
        settings = PROVIDER_HELPER._settings_config("claude", volc)
        self.assertEqual(
            settings["env"]["ANTHROPIC_BASE_URL"],
            "https://ark.cn-beijing.volces.com/api/v3/anthropic",
        )

    def test_codex_presets_speak_responses_to_the_local_router(self):
        # S9a (2026-08-29 ruling): every template's codex upstream is the
        # ANTHROPIC endpoint — codex still speaks Responses to the local
        # router, which translates to Anthropic Messages upstream.
        for provider in PROVIDER_HELPER.PRESET_PROVIDERS:
            settings = PROVIDER_HELPER._settings_config("codex", provider)
            self.assertIn('wire_api = "responses"', settings["config"])
        deepseek = next(p for p in PROVIDER_HELPER.PRESET_PROVIDERS if p["id"] == "deepseek")
        self.assertIn(
            'base_url = "https://api.deepseek.com/anthropic"',
            PROVIDER_HELPER._settings_config("codex", deepseek)["config"],
        )
        for provider in PROVIDER_HELPER.PRESET_PROVIDERS:
            settings = PROVIDER_HELPER._settings_config("codex", provider)
            self.assertNotIn("disable_response_storage", settings["config"])

    def test_template_set_is_six_with_dual_codesome(self):
        """D-1/D-6: six templates; codesome splits into two product lines;
        the old single 'codesome' row id and 'codex-claude' are gone from
        the template set (they live only in the migration's retired map)."""
        ids = {p["id"] for p in PROVIDER_HELPER.PRESET_PROVIDERS}
        self.assertEqual(
            ids,
            {"deepseek", "volcengine-ark", "zhipu", "kimi",
             "codesome-v3", "codesome-2in1"},
        )
        self.assertEqual(len(PROVIDER_HELPER.PRESET_PROVIDERS), 6)
        # The migration's retired map carries the full historical set.
        for retired in ("codex-claude", "deepseek", "volcengine-ark",
                        "zhipu", "kimi", "codesome"):
            self.assertIn(retired, PROVIDER_HELPER.RETIRED_PROVIDER_IDS)

    def _seed_provider(self, config_dir, agent, provider_id, name,
                       settings_json, *, is_current=0, notes="",
                       sort_index=0):
        db = sqlite3.connect(config_dir / "cc-switch.db")
        db.execute(
            "INSERT INTO providers (id, app_type, name, settings_config, "
            "website_url, category, created_at, sort_index, notes, icon, "
            "icon_color, meta, is_current, in_failover_queue) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (provider_id, agent, name, settings_json, "https://example/v1",
             "custom", 1, sort_index, notes, None, None, "{}", is_current, 0),
        )
        db.commit()
        db.close()
        return settings_json

    def test_migration_preserves_configured_presets_and_user_rows(self):
        """A legacy preset becomes user data once configured."""
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir = Path(temp_dir)
            self._create_v5_database(config_dir)
            # Old seeded deepseek rows (both agents) still carrying the
            # preset endpoint fingerprint.
            self._seed_provider(
                config_dir, "claude", "deepseek", "DeepSeek",
                json.dumps({"env": {
                    "ANTHROPIC_BASE_URL": "https://api.deepseek.com/v1",
                    "ANTHROPIC_MODEL": "deepseek-chat",
                    "ANTHROPIC_API_KEY": "sk-user-claude-secret",
                }}), is_current=1, notes="old",
            )
            self._seed_provider(
                config_dir, "codex", "deepseek", "DeepSeek",
                json.dumps({"config": (
                    'model_provider = "deepseek"\n'
                    'model = "deepseek-chat"\n'
                    '[model_providers.deepseek]\n'
                    'name = "deepseek"\n'
                    'base_url = "https://api.deepseek.com/v1"\n'
                    'wire_api = "responses"\n'
                    'api_key = "sk-user-codex-secret"\n'
                ), "auth": {"OPENAI_API_KEY": "sk-user-codex-secret"}}),
                is_current=1, notes="old",
            )
            # A row the user created themselves — never a preset id.
            self._seed_provider(
                config_dir, "claude", "my-relay", "My Relay",
                json.dumps({"env": {
                    "ANTHROPIC_BASE_URL": "https://user.example/anthropic",
                }}), notes="mine",
            )

            log = io.StringIO()
            for agent in ("claude", "codex"):
                removed = PROVIDER_HELPER.migrate_deprovisioned(
                    config_dir, agent,
                    PROVIDER_HELPER.preset_revision(agent), log,
                )
                self.assertEqual(removed, 0)

            db = sqlite3.connect(config_dir / "cc-switch.db")
            remaining = {
                (r[0], r[1]): r[2] for r in db.execute(
                    "SELECT id, app_type, notes FROM providers"
                )
            }
            db.close()

        self.assertEqual(remaining[("deepseek", "claude")], "old")
        self.assertEqual(remaining[("deepseek", "codex")], "old")
        self.assertEqual(remaining[("my-relay", "claude")], "mine")

    def test_migration_removes_retired_codex_claude(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir = Path(temp_dir)
            self._create_v5_database(config_dir)
            self._seed_provider(
                config_dir, "claude", "codex-claude", "Codex Claude",
                json.dumps({"env": {
                    "ANTHROPIC_BASE_URL": "https://api.codex.so/v1",
                    "ANTHROPIC_MODEL": "claude-opus-5",
                }}), sort_index=1,
            )

            log = io.StringIO()
            removed = PROVIDER_HELPER.migrate_deprovisioned(
                config_dir, "claude",
                PROVIDER_HELPER.preset_revision("claude"), log,
            )
            db = sqlite3.connect(config_dir / "cc-switch.db")
            remaining = {
                r[0] for r in db.execute(
                    "SELECT id FROM providers WHERE app_type='claude'"
                )
            }
            db.close()

        self.assertEqual(removed, 1)
        self.assertNotIn("codex-claude", remaining)
        # No seeding: nothing else appears after the migration.
        self.assertEqual(remaining, set())

    def test_migration_keeps_repurposed_retired_id(self):
        # A user who repurposed the codex-claude id with their own relay must
        # not have it deleted (fingerprint no longer matches codex.so).
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir = Path(temp_dir)
            self._create_v5_database(config_dir)
            self._seed_provider(
                config_dir, "claude", "codex-claude", "My Relay",
                json.dumps({"env": {
                    "ANTHROPIC_BASE_URL": "https://my-own-relay.example/v1",
                }}), is_current=1, notes="mine",
            )

            log = io.StringIO()
            removed = PROVIDER_HELPER.migrate_deprovisioned(
                config_dir, "claude",
                PROVIDER_HELPER.preset_revision("claude"), log,
            )
            db = sqlite3.connect(config_dir / "cc-switch.db")
            row = db.execute(
                "SELECT is_current, notes FROM providers "
                "WHERE id='codex-claude' AND app_type='claude'"
            ).fetchone()
            db.close()

        self.assertEqual(removed, 0)
        self.assertIsNotNone(row)
        self.assertEqual(row[0], 1)
        self.assertEqual(row[1], "mine")

    def test_incompatible_provider_schema_fails_without_marker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir = Path(temp_dir)
            db = sqlite3.connect(config_dir / "cc-switch.db")
            db.execute("CREATE TABLE providers (id TEXT, agent TEXT)")
            db.commit()
            db.close()

            with self.assertRaisesRegex(RuntimeError, "schema is incompatible"):
                PROVIDER_HELPER.migrate_deprovisioned(
                    config_dir,
                    "claude",
                    PROVIDER_HELPER.preset_revision("claude"),
                    io.StringIO(),
                )

            marker_exists = PROVIDER_HELPER.marker_path(
                config_dir, "claude"
            ).exists()

        self.assertFalse(marker_exists)


class CcSwitchSkillSyncTests(unittest.TestCase):
    def _create_layout(
        self,
        root: Path,
        *,
        revision: str = "bundle-v1",
        states: dict[str, tuple[bool, bool]] | None = None,
        create_targets: bool = True,
    ) -> tuple[Path, Path, Path]:
        config_dir = root / ".cc-switch"
        skills_home = root / "home"
        bundle_dir = root / "bundle"
        config_dir.mkdir()
        bundle_dir.mkdir()
        (bundle_dir / SKILLS_HELPER.REVISION_FILE).write_text(
            f"{revision}\n",
            encoding="utf-8",
        )
        (config_dir / SKILLS_HELPER.MARKER_FILE).write_text(
            f"{revision}\n",
            encoding="utf-8",
        )

        for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS:
            (bundle_dir / name).mkdir()
            (bundle_dir / name / "SKILL.md").write_text(name, encoding="utf-8")
            (config_dir / "skills" / name).mkdir(parents=True)

        db = sqlite3.connect(config_dir / "cc-switch.db")
        db.execute(
            """
            CREATE TABLE skills (
                id TEXT PRIMARY KEY,
                name TEXT,
                description TEXT,
                directory TEXT,
                repo_owner TEXT,
                repo_name TEXT,
                repo_branch TEXT,
                enabled_claude INTEGER,
                enabled_codex INTEGER,
                installed_at INTEGER,
                updated_at INTEGER
            )
            """
        )
        states = states if states is not None else {
            name: (True, True) for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS
        }
        for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS:
            if name not in states:
                continue
            enabled_claude, enabled_codex = states[name]
            db.execute(
                """
                INSERT INTO skills (
                    id, name, enabled_claude, enabled_codex
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    f"aisc:{name}",
                    name,
                    int(enabled_claude),
                    int(enabled_codex),
                ),
            )
            if create_targets and enabled_claude:
                (skills_home / ".claude" / "skills" / name).mkdir(parents=True)
            if create_targets and enabled_codex:
                (skills_home / ".codex" / "skills" / name).mkdir(parents=True)
        db.commit()
        db.close()
        return config_dir, skills_home, bundle_dir

    def _run_sync_main(self, config_dir, skills_home, bundle_dir, run_cc_switch, *, mode="auto"):
        stdout = io.StringIO()
        with (
            patch.object(SKILLS_HELPER, "_try_acquire_lock", return_value=(None, True)),
            patch.object(SKILLS_HELPER, "_run_cc_switch", side_effect=run_cc_switch),
            patch.object(SKILLS_HELPER.sys, "stdout", stdout),
        ):
            result = SKILLS_HELPER.main([
                "--config-dir", str(config_dir), "--skills-home", str(skills_home),
                "--bundle-dir", str(bundle_dir), "--log", str(config_dir / "sync.log"),
                "--mode", mode,
            ])
        return result, stdout.getvalue()

    def _copy_enabled_targets(self, config_dir, skills_home):
        def run(args, log, *, check):
            if args != ["skills", "sync"]:
                return
            connection = sqlite3.connect(config_dir / "cc-switch.db")
            rows = connection.execute("SELECT name, enabled_claude, enabled_codex FROM skills").fetchall()
            connection.close()
            for name, claude, codex in rows:
                for agent, enabled in ((".claude", claude), (".codex", codex)):
                    if enabled:
                        shutil.copytree(
                            config_dir / "skills" / name,
                            skills_home / agent / "skills" / name,
                            dirs_exist_ok=True,
                        )
        return run

    def test_empty_database_installs_all_factory_skills_dual_enabled(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir), states={})
            result, output = self._run_sync_main(
                config_dir, skills_home, bundle_dir,
                self._copy_enabled_targets(config_dir, skills_home),
            )
            self.assertEqual((result, output), (0, "synced\n"))
            self.assertEqual(SKILLS_HELPER._load_skill_states(config_dir / "cc-switch.db"), {
                name: (True, True) for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS
            })
            for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS:
                for agent in (".claude", ".codex"):
                    self.assertEqual(
                        (skills_home / agent / "skills" / name / "SKILL.md").read_text(encoding="utf-8"),
                        name,
                    )

    def test_uninstalled_skill_reinstalls_dual_enabled_and_preserves_another_off_choice(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            states = {name: (True, True) for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS}
            states["caveman"] = (True, False)
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir), states=states)
            connection = sqlite3.connect(config_dir / "cc-switch.db")
            connection.execute("DELETE FROM skills WHERE name='caveman-stats'")
            connection.commit()
            connection.close()
            shutil.rmtree(config_dir / "skills" / "caveman-stats")
            for agent in (".claude", ".codex"):
                shutil.rmtree(skills_home / agent / "skills" / "caveman-stats")
            result, output = self._run_sync_main(
                config_dir, skills_home, bundle_dir,
                self._copy_enabled_targets(config_dir, skills_home),
            )
            self.assertEqual((result, output), (0, "synced\n"))
            self.assertEqual(SKILLS_HELPER._load_skill_states(config_dir / "cc-switch.db"), states)
            for agent in (".claude", ".codex"):
                self.assertTrue((skills_home / agent / "skills" / "caveman-stats" / "SKILL.md").is_file())
            self.assertFalse((skills_home / ".codex" / "skills" / "caveman").exists())

    def test_failed_content_sync_preserves_prior_revision_and_retries(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir))
            marker = config_dir / SKILLS_HELPER.MARKER_FILE
            (bundle_dir / SKILLS_HELPER.REVISION_FILE).write_text("bundle-v2\n", encoding="utf-8")

            def fail(args, log, *, check):
                if args == ["skills", "sync-method", "copy"]:
                    raise subprocess.CalledProcessError(1, ["cc-switch", *args])

            result, output = self._run_sync_main(config_dir, skills_home, bundle_dir, fail)
            self.assertEqual(result, 1)
            self.assertNotIn("synced", output)
            self.assertEqual(marker.read_text(encoding="utf-8"), "bundle-v1\n")
            result, output = self._run_sync_main(
                config_dir, skills_home, bundle_dir,
                self._copy_enabled_targets(config_dir, skills_home),
            )
            self.assertEqual((result, output), (0, "synced\n"))
            self.assertEqual(marker.read_text(encoding="utf-8"), "bundle-v2\n")

    def test_matching_marker_with_missing_rows_rehydrates_only_missing_defaults(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            states = {
                name: ((True, False), (False, True), (False, False))[i % 3]
                for i, (name, *_) in enumerate(SKILLS_HELPER.BUNDLED_SKILLS)
            }
            missing = ("caveman", "caveman-help", "caveman-stats")
            for name in missing:
                del states[name]
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir), states=states)
            required, reason = SKILLS_HELPER.sync_required(
                config_dir=config_dir, skills_home=skills_home,
                bundle_dir=bundle_dir, revision="bundle-v1",
            )
            self.assertTrue(required)
            self.assertIn("registration missing", reason)
            result, output = self._run_sync_main(
                config_dir, skills_home, bundle_dir,
                self._copy_enabled_targets(config_dir, skills_home),
            )
            self.assertEqual((result, output), (0, "synced\n"))
            expected = {**states, **{name: (True, True) for name in missing}}
            self.assertEqual(SKILLS_HELPER._load_skill_states(config_dir / "cc-switch.db"), expected)
            for name in missing:
                for agent in (".claude", ".codex"):
                    self.assertTrue((skills_home / agent / "skills" / name / "SKILL.md").is_file())
            # A restart with the matching marker must not rewrite metadata.
            connection = sqlite3.connect(config_dir / "cc-switch.db")
            before = connection.execute("SELECT * FROM skills ORDER BY id").fetchall()
            connection.close()
            with patch.object(SKILLS_HELPER, "time") as clock:
                result, output = self._run_sync_main(
                    config_dir, skills_home, bundle_dir,
                    lambda *a, **k: self.fail("current install should not invoke cc-switch"),
                )
            self.assertEqual((result, output), (0, "current\n"))
            clock.time.assert_not_called()
            connection = sqlite3.connect(config_dir / "cc-switch.db")
            self.assertEqual(connection.execute("SELECT * FROM skills ORDER BY id").fetchall(), before)
            connection.close()

    def test_content_upgrade_preserves_mixed_choices_and_updates_enabled_targets(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            states = {
                name: ((True, False), (False, True), (False, False))[i % 3]
                for i, (name, *_) in enumerate(SKILLS_HELPER.BUNDLED_SKILLS)
            }
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir), states=states)
            (bundle_dir / SKILLS_HELPER.REVISION_FILE).write_text("bundle-v2\n", encoding="utf-8")
            for name in states:
                (bundle_dir / name / "SKILL.md").write_text(f"updated {name}", encoding="utf-8")
            result, output = self._run_sync_main(
                config_dir, skills_home, bundle_dir,
                self._copy_enabled_targets(config_dir, skills_home),
            )
            self.assertEqual((result, output), (0, "synced\n"))
            self.assertEqual(SKILLS_HELPER._load_skill_states(config_dir / "cc-switch.db"), states)
            for name, state in states.items():
                for agent, enabled in zip((".claude", ".codex"), state):
                    target = skills_home / agent / "skills" / name
                    if enabled:
                        self.assertEqual((target / "SKILL.md").read_text(encoding="utf-8"), f"updated {name}")
                    else:
                        self.assertFalse(target.exists())

    def test_auto_mode_skips_when_revision_registration_and_targets_are_current(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir))

            required, reason = SKILLS_HELPER.sync_required(
                config_dir=config_dir,
                skills_home=skills_home,
                bundle_dir=bundle_dir,
                revision="bundle-v1",
            )

        self.assertFalse(required)
        self.assertEqual(reason, "current")

    def test_disabled_skills_do_not_require_targets_or_get_reenabled(self):
        states = {
            name: (False, False) for name, *_ in SKILLS_HELPER.BUNDLED_SKILLS
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir, skills_home, bundle_dir = self._create_layout(
                Path(temp_dir),
                states=states,
                create_targets=False,
            )

            required, reason = SKILLS_HELPER.sync_required(
                config_dir=config_dir,
                skills_home=skills_home,
                bundle_dir=bundle_dir,
                revision="bundle-v1",
            )
            SKILLS_HELPER._register_skills(config_dir)
            db = sqlite3.connect(config_dir / "cc-switch.db")
            persisted_states = db.execute(
                "SELECT enabled_claude, enabled_codex FROM skills"
            ).fetchall()
            db.close()

        self.assertFalse(required)
        self.assertEqual(reason, "current")
        self.assertTrue(persisted_states)
        self.assertEqual(set(persisted_states), {(0, 0)})

    def test_missing_enabled_target_requires_sync(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir, skills_home, bundle_dir = self._create_layout(
                Path(temp_dir),
                create_targets=False,
            )

            required, reason = SKILLS_HELPER.sync_required(
                config_dir=config_dir,
                skills_home=skills_home,
                bundle_dir=bundle_dir,
                revision="bundle-v1",
            )

        self.assertTrue(required)
        self.assertEqual(reason, "Claude target missing: caveman")

    def test_changed_bundle_revision_requires_sync(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir, skills_home, bundle_dir = self._create_layout(Path(temp_dir))

            required, reason = SKILLS_HELPER.sync_required(
                config_dir=config_dir,
                skills_home=skills_home,
                bundle_dir=bundle_dir,
                revision="bundle-v2",
            )

        self.assertTrue(required)
        self.assertEqual(reason, "bundled skills revision changed")

    def test_successful_sync_writes_marker_after_cc_switch_commands(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir, skills_home, bundle_dir = self._create_layout(root)
            marker = config_dir / SKILLS_HELPER.MARKER_FILE
            marker.unlink()
            log_path = root / "skills.log"

            with log_path.open("w", encoding="utf-8") as log, patch.object(
                SKILLS_HELPER,
                "_run_cc_switch",
            ) as run_cc_switch:
                SKILLS_HELPER.synchronize(
                    config_dir=config_dir,
                    bundle_dir=bundle_dir,
                    revision="bundle-v2",
                    log=log,
                    skills_home=skills_home,
                )

            calls = [call.args[0] for call in run_cc_switch.call_args_list]
            marker_content = marker.read_text(encoding="utf-8")

        self.assertEqual(
            calls,
            [
                ["skills", "list"],
                ["skills", "sync-method", "copy"],
            ],
        )
        self.assertEqual(marker_content, "bundle-v2\n")

    def test_failed_cc_switch_sync_does_not_write_current_marker(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir, skills_home, bundle_dir = self._create_layout(root)
            marker = config_dir / SKILLS_HELPER.MARKER_FILE
            marker.unlink()
            log_path = root / "skills.log"

            with log_path.open("w", encoding="utf-8") as log, patch.object(
                SKILLS_HELPER,
                "_run_cc_switch",
                side_effect=[
                    None,
                    subprocess.CalledProcessError(1, ["cc-switch", "skills", "sync-method", "copy"]),
                ],
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    SKILLS_HELPER.synchronize(
                        config_dir=config_dir,
                        bundle_dir=bundle_dir,
                        revision="bundle-v2",
                        log=log,
                        skills_home=skills_home,
                    )

            marker_exists = marker.exists()

        self.assertFalse(marker_exists)

    def test_unlocked_first_install_claims_missing_skills_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / ".cc-switch"
            skills_home = root / "home"
            config_dir.mkdir()
            log = io.StringIO()
            prompt = io.StringIO()

            approved = SKILLS_HELPER._approve_unlocked_sync(
                config_dir=config_dir,
                skills_home=skills_home,
                input_stream=io.StringIO(),
                prompt_stream=prompt,
                log=log,
            )

            claimed = (config_dir / "skills").is_dir()

        self.assertTrue(approved)
        self.assertTrue(claimed)
        self.assertEqual(prompt.getvalue(), "")
        self.assertIn("claimed .cc-switch/skills", log.getvalue())

    def test_unusable_lock_file_selects_confirmation_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_dir = Path(temp_dir) / ".cc-switch"
            config_dir.mkdir()
            (config_dir / SKILLS_HELPER.LOCK_FILE).mkdir()
            log = io.StringIO()

            lock, locked = SKILLS_HELPER._try_acquire_lock(
                config_dir=config_dir,
                log=log,
            )

        self.assertIsNone(lock)
        self.assertFalse(locked)
        self.assertIn("confirmation fallback", log.getvalue())

    def test_unlocked_existing_host_skills_accepts_yes(self):
        class InteractiveInput(io.StringIO):
            def isatty(self):
                return True

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / ".cc-switch"
            skills_home = root / "home"
            (config_dir / "skills").mkdir(parents=True)
            (skills_home / ".claude" / "skills").mkdir(parents=True)
            (skills_home / ".codex" / "skills").mkdir(parents=True)
            log = io.StringIO()
            prompt = io.StringIO()

            approved = SKILLS_HELPER._approve_unlocked_sync(
                config_dir=config_dir,
                skills_home=skills_home,
                input_stream=InteractiveInput("YES\n"),
                prompt_stream=prompt,
                log=log,
            )

        self.assertTrue(approved)
        self.assertIn(str(config_dir / "skills"), prompt.getvalue())
        self.assertIn(str(skills_home / ".claude" / "skills"), prompt.getvalue())
        self.assertIn(str(skills_home / ".codex" / "skills"), prompt.getvalue())
        self.assertIn("[y/N]", prompt.getvalue())

    def test_unlocked_partial_host_skills_still_prompts_and_defaults_no(self):
        class InteractiveInput(io.StringIO):
            def isatty(self):
                return True

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / ".cc-switch"
            skills_home = root / "home"
            config_dir.mkdir()
            (skills_home / ".claude" / "skills").mkdir(parents=True)
            log = io.StringIO()
            prompt = io.StringIO()

            approved = SKILLS_HELPER._approve_unlocked_sync(
                config_dir=config_dir,
                skills_home=skills_home,
                input_stream=InteractiveInput("\n"),
                prompt_stream=prompt,
                log=log,
            )

        self.assertFalse(approved)
        self.assertIn(str(skills_home / ".claude" / "skills"), prompt.getvalue())
        self.assertNotIn(str(skills_home / ".codex" / "skills"), prompt.getvalue())
        self.assertIn("declined", log.getvalue())

    def test_unlocked_noninteractive_existing_skills_declines_without_prompt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / ".cc-switch"
            skills_home = root / "home"
            (config_dir / "skills").mkdir(parents=True)
            log = io.StringIO()
            prompt = io.StringIO()

            approved = SKILLS_HELPER._approve_unlocked_sync(
                config_dir=config_dir,
                skills_home=skills_home,
                input_stream=io.StringIO("y\n"),
                prompt_stream=prompt,
                log=log,
            )

        self.assertFalse(approved)
        self.assertEqual(prompt.getvalue(), "")
        self.assertIn("non-interactive", log.getvalue())

    def test_unlocked_non_directory_skills_path_fails_safely(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / ".cc-switch"
            skills_home = root / "home"
            config_dir.mkdir()
            (config_dir / "skills").write_text("not a directory", encoding="utf-8")

            with self.assertRaises(NotADirectoryError):
                SKILLS_HELPER._approve_unlocked_sync(
                    config_dir=config_dir,
                    skills_home=skills_home,
                    input_stream=io.StringIO(),
                    prompt_stream=io.StringIO(),
                    log=io.StringIO(),
                )

    def test_always_mode_still_requires_unlocked_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_dir = root / ".cc-switch"
            skills_home = root / "home"
            bundle_dir = root / "bundle"
            log_path = root / "skills.log"
            bundle_dir.mkdir()
            (bundle_dir / SKILLS_HELPER.REVISION_FILE).write_text(
                "bundle-v2\n",
                encoding="utf-8",
            )
            stdout = io.StringIO()

            with (
                patch.object(
                    SKILLS_HELPER,
                    "_try_acquire_lock",
                    return_value=(None, False),
                ),
                patch.object(
                    SKILLS_HELPER,
                    "sync_required",
                    return_value=(False, "current"),
                ),
                patch.object(
                    SKILLS_HELPER,
                    "_approve_unlocked_sync",
                    return_value=False,
                ) as approve,
                patch.object(SKILLS_HELPER, "synchronize") as synchronize,
                patch.object(SKILLS_HELPER.sys, "stdout", stdout),
            ):
                result = SKILLS_HELPER.main(
                    [
                        "--config-dir",
                        str(config_dir),
                        "--skills-home",
                        str(skills_home),
                        "--bundle-dir",
                        str(bundle_dir),
                        "--log",
                        str(log_path),
                        "--mode",
                        "always",
                    ]
                )

        self.assertEqual(result, 0)
        self.assertEqual(stdout.getvalue(), "declined\n")
        approve.assert_called_once()
        synchronize.assert_not_called()


class CcSwitchRevealTests(unittest.TestCase):
    """2.1.11 P1: edit-time explicit key view — `list --reveal-id <id>`
    emits the FULL api_key for that row only; every other row (and every
    other snapshot) stays secret-free."""

    @classmethod
    def setUpClass(cls):
        from importlib.machinery import SourceFileLoader
        path = str(ROOT / "container" / "aisc-cc-provider")
        spec = importlib.util.spec_from_file_location(
            "aisc_cc_provider_adapter", path,
            loader=SourceFileLoader("aisc_cc_provider_adapter", path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cls.adapter = mod

    @staticmethod
    def _row(pid="acme", token="sk-test-1234567890"):
        return {
            "id": pid, "name": pid.title(), "is_current": False,
            "settings": {"env": {"ANTHROPIC_AUTH_TOKEN": token,
                                  "ANTHROPIC_BASE_URL": "https://api.example"}},
        }

    def test_reveal_emits_full_key_only_for_the_named_row(self):
        view = self.adapter.provider_view("claude", self._row(), reveal=True)
        self.assertEqual(view["api_key"], "sk-test-1234567890")
        self.assertTrue(view["has_api_key"])
        self.assertIn("****", view["api_key_mask"])  # mask still present

    def test_default_view_stays_secret_free(self):
        view = self.adapter.provider_view("claude", self._row())
        self.assertNotIn("api_key", view)
        self.assertIn("****", view["api_key_mask"])

    def test_reveal_without_secret_emits_nothing(self):
        row = self._row()
        row["settings"]["env"].pop("ANTHROPIC_AUTH_TOKEN")
        view = self.adapter.provider_view("claude", row, reveal=True)
        self.assertNotIn("api_key", view)
        self.assertFalse(view["has_api_key"])

    def test_chain_carries_reveal_id(self):
        """Source contract: host CLI parser → application argv → container
        adapter argparse/dispatch all carry the reveal id."""
        adapter_src = (ROOT / "container" / "aisc-cc-provider").read_text(encoding="utf-8")
        self.assertIn('"--reveal-id"', adapter_src)
        self.assertIn("op_list(args.agent, reveal_id=args.reveal_id)", adapter_src)

        app_src = (ROOT / "src/aisc/application/cc_switch_provider.py").read_text(encoding="utf-8")
        self.assertIn('argv.extend(["--reveal-id", reveal_id])', app_src)

        cli_src = (ROOT / "src/aisc/cli/commands/cc_switch.py").read_text(encoding="utf-8")
        self.assertIn('reveal_id=getattr(args, "reveal_id", None)', cli_src)

        main_src = (ROOT / "src/aisc/cli/main.py").read_text(encoding="utf-8")
        self.assertIn('"--reveal-id"', main_src)


class CcSwitchProviderTransportTests(unittest.TestCase):
    """b19 (HANDTEST T2): the host→container transport contract.

    T2's ``cc-switch provider routing failed: usage: aisc-cc-provider ...``
    came from a v2.2.0-era container adapter whose argparse ``op`` choices
    lacked ``routing`` — NOT from the scope wrapper (the wrapper's
    ``shift; shift`` hands the op/agent through verbatim). These seams pin
    that shape and turn the stale-image rejection into an actionable error.
    """

    RUNTIME = "00000000-0000-4000-8000-000000000000"

    @staticmethod
    def _fake_executor(stdout="", stderr="", exit_code=0):
        from aisc.domain.models import ProcessResult

        class Fake:
            def __init__(self):
                self.calls = []

            def run_captured(self, argv, *, timeout=None, input_text=None):
                self.calls.append((list(argv), input_text))
                return ProcessResult(stdout=stdout, stderr=stderr,
                                     exit_code=exit_code)

        return Fake()

    def test_host_op_contract_is_a_subset_of_adapter_argparse_choices(self):
        """Keeps host ``_OPS`` and the adapter's positional choices from
        drifting apart again (the T2 failure mode)."""
        import re
        from aisc.application.cc_switch_provider import _OPS as host_ops

        source = (ROOT / "container" / "aisc-cc-provider").read_text(encoding="utf-8")
        match = re.search(
            r'parser\.add_argument\("op", choices=\[(.*?)\]', source, re.S)
        self.assertIsNotNone(match)
        choices = set(re.findall(r'"([a-z-]+)"', match.group(1)))
        self.assertLessEqual(set(host_ops), choices)

    def test_routing_exec_argv_keeps_op_and_agent_after_the_adapter(self):
        from aisc.application import cc_switch_provider as app

        executor = self._fake_executor(
            stdout='{"schema": "aisc.cc-switch-provider/v1", "ok": true, "routing": {}}')
        request = {"action": "get", "api_key": "sk-must-stay-on-stdin"}
        with patch.object(app, "resolve_running_container", return_value="ctr"):
            result = app._exec_adapter(
                self.RUNTIME, Path(tempfile.mkdtemp()), executor,
                "routing", "claude", None, request)
        self.assertEqual(result["routing"], {})
        argv, stdin_text = executor.calls[0]
        self.assertEqual(argv[:3], ["exec", "-i", "ctr"])
        self.assertEqual(argv[3:6], ["bash", "-c", app._SCOPE_WRAPPER])
        self.assertEqual(
            argv[6:],
            ["aisc-scope", "/proc/1/environ", "--",
             "/usr/local/bin/aisc-cc-provider", "routing", "--agent", "claude"],
        )
        self.assertEqual(json.loads(stdin_text), request)
        self.assertNotIn("sk-must-stay-on-stdin", " ".join(argv))

    @unittest.skipUnless(os.name == "posix", "scope wrapper reads a NUL environ file")
    def test_application_scope_wrapper_passes_routing_argv_verbatim(self):
        """End-to-end proof that ``shift; shift`` does NOT eat the op: the
        wrapper execs ``aisc-cc-provider routing --agent claude`` intact."""
        from aisc.application.cc_switch_provider import _SCOPE_WRAPPER

        values = {
            "CLAUDE_CONFIG_DIR": "/tmp/claude config",
            "CC_SWITCH_CONFIG_DIR": "/tmp/.aisc/.cc-switch",
            "CODEX_CONFIG_DIR": "/tmp/codex config",
            "CODEX_HOME": "/tmp/codex config",
        }
        environ = b"\0".join(
            f"{key}={value}".encode() for key, value in values.items()
        ) + b"\0"
        with tempfile.NamedTemporaryFile() as source:
            source.write(environ)
            source.flush()
            proc = subprocess.run(
                ["bash", "-c", _SCOPE_WRAPPER, "aisc-scope", source.name, "--",
                 "bash", "-c", 'printf "%s\\n" "$@"', "aisc-cc-provider",
                 "routing", "--agent", "claude"],
                check=False, capture_output=True, text=True,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.splitlines(), ["routing", "--agent", "claude"])

    def test_stale_container_cannot_apply_provider_switch(self):
        from aisc.application import cc_switch_provider as app
        from aisc.domain.models import CliError

        executor = self._fake_executor(stderr="usage: aisc-cc-provider\n"
            "aisc-cc-provider: error: unrecognized arguments: --require-provider-isolation", exit_code=2)
        with patch.object(app, "resolve_running_container", return_value="ctr"):
            with self.assertRaises(CliError) as raised:
                app._exec_adapter(self.RUNTIME, ROOT, executor, "switch", "codex", "relay", None)
        self.assertEqual(raised.exception.error_code, "AISC_ERR_CC_SWITCH_ADAPTER_UNSUPPORTED")
        self.assertEqual(len(executor.calls), 1)
        self.assertIn("--require-provider-isolation", executor.calls[0][0])

    def test_stale_container_adapter_raises_actionable_upgrade_error(self):
        from aisc.application import cc_switch_provider as app
        from aisc.domain.models import CliError

        # The exact argparse boundary a v2.2.0-era adapter prints: no
        # ``routing`` choice, exit 2, no JSON envelope.
        stale_stderr = (
            "usage: aisc-cc-provider [-h] [--agent {claude,codex}] [--id ID]\n"
            "                        [--since SINCE] [--reveal-id REVEAL_ID] [--live]\n"
            "                        {list,add,edit,switch,delete,usage,fetch-models,"
            "catalog-sync,shim-heal,templates}\n"
            "aisc-cc-provider: error: argument op: invalid choice: 'routing' "
            "(choose from 'list', 'add', 'edit', 'switch', 'delete', 'usage', "
            "'fetch-models', 'catalog-sync', 'shim-heal', 'templates')\n"
        )
        executor = self._fake_executor(stderr=stale_stderr, exit_code=2)
        with patch.object(app, "resolve_running_container", return_value="ctr"):
            with self.assertRaises(CliError) as raised:
                app._exec_adapter(
                    self.RUNTIME, Path(tempfile.mkdtemp()), executor,
                    "routing", "claude", None, {"action": "get"})
        self.assertEqual(raised.exception.exit_code, 21)  # PROVIDER_STATUS_FAILED
        self.assertEqual(raised.exception.error_code,
                         "AISC_ERR_CC_SWITCH_ADAPTER_UNSUPPORTED")
        self.assertNotIn("usage: aisc-cc-provider", raised.exception.message)
        self.assertIn("重建运行时镜像", raised.exception.message)


class ContainerToolUpdateContractTests(unittest.TestCase):
    """b1 (2.1.16 反馈 #10): 容器内 codex/claude 自更新 EEXIST 修复契约。

    出厂 wrapper 占据 /usr/local/bin/{codex,claude}；CLI 内 npm install -g
    自更新必须重定向到 toolchain prefix，且 wrapper 永远先于更新二进制被
    PATH 解析（注入不旁路）。详见 docs/plans/2.1.16-dev-plans/b1-container-tool-update.md。
    """

    def test_codex_wrapper_resolves_toolchain_bins_before_factory_real(self):
        wrapper = (ROOT / "container" / "codex-wrapper").read_text(encoding="utf-8")

        # 解析顺序：会话 prefix → 持久 toolchain → 临时 toolchain
        self.assertIn('${NPM_CONFIG_PREFIX:-/nonexistent}/bin/codex', wrapper)
        self.assertIn('/opt/aisc/toolchain/npm-global/bin/codex', wrapper)
        self.assertIn('/tmp/aisc-toolchain/npm-global/bin/codex', wrapper)
        # 命中即 exec，并保持默认全权限 flag 注入
        self.assertIn('exec "$real_bin" "$@"', wrapper)
        # 全部未命中回退出厂二进制
        self.assertIn('exec codex-real "$@"', wrapper)

    def test_claude_wrapper_resolves_toolchain_bins_before_factory_real(self):
        wrapper = (ROOT / "container" / "claude-wrapper").read_text(encoding="utf-8")

        self.assertIn('${NPM_CONFIG_PREFIX:-/nonexistent}/bin/claude', wrapper)
        self.assertIn('/opt/aisc/toolchain/npm-global/bin/claude', wrapper)
        self.assertIn('/tmp/aisc-toolchain/npm-global/bin/claude', wrapper)
        self.assertIn('exec "$real_bin" "$skip_perm" "$@"', wrapper)
        self.assertIn('exec claude-real "$@"', wrapper)

    def test_dockerfile_redirects_global_npm_prefix_to_toolchain_layout(self):
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")

        self.assertIn('ENV NPM_CONFIG_PREFIX="/opt/aisc/toolchain/npm-global"', dockerfile)
        # PATH：toolchain bin 最前；npm-global/cargo 追加在系统路径之后，
        # 保证 /usr/local/bin wrapper 优先于自更新二进制被解析。
        self.assertIn(
            'ENV PATH="/opt/aisc/toolchain/bin:${PATH}:'
            '/opt/aisc/factory-npm/bin:/opt/aisc/toolchain/npm-global/bin:/opt/aisc/toolchain/cargo/bin"',
            dockerfile,
        )
        self.assertIn("mkdir -p /opt/aisc/toolchain", dockerfile)

    def test_dockerfile_normalizes_factory_real_bins_for_both_install_paths(self):
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")

        # 离线直装与在线 npm -g 两种出厂形态统一 readlink 归一，不再依赖
        # /usr/local/bin 上存在原名二进制的 mv。
        self.assertIn('readlink -f "$(command -v claude)"', dockerfile)
        self.assertIn('readlink -f "$(command -v codex)"', dockerfile)
        self.assertNotIn("mv /usr/local/bin/claude /usr/local/bin/claude-real", dockerfile)
        self.assertNotIn("mv /usr/local/bin/codex /usr/local/bin/codex-real", dockerfile)
        self.assertIn("COPY container/claude-wrapper /usr/local/bin/claude", dockerfile)
        self.assertIn("COPY container/codex-wrapper /usr/local/bin/codex", dockerfile)

    def test_entrypoint_keeps_wrappers_ahead_of_toolchain_globals(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")

        self.assertIn('export PATH="$TC/bin:$PATH:$TC/npm-global/bin:$TC/cargo/bin"', entrypoint)
        self.assertNotIn('export PATH="$TC/bin:$TC/npm-global/bin:$TC/cargo/bin:$PATH"', entrypoint)

@unittest.skipUnless(os.name == "posix" and all(shutil.which(x) for x in
                     ("bash", "node", "flock", "timeout")), "Linux toolchain")
class CodexProjectMountUpdateShadowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        prefix = self.root / "npm-global"
        scope = prefix / "lib/node_modules/@openai"
        entry = scope / "codex/bin/codex.js"
        entry.parent.mkdir(parents=True)
        (scope / "codex/package.json").write_text("{}")
        self.platform = scope / "codex-linux-x64/package.json"
        self.platform.parent.mkdir()
        self.platform.write_text('{"version":"fixture"}')
        entry.write_text("""
const version = require("@openai/codex-linux-x64/package.json").version;
if (process.argv[2] === "--version") console.log(version);
else {
    console.log("updated", ...process.argv.slice(2));
    process.exit(Number(process.env.TASK_EXIT || "0"));
}
""")
        entry.chmod(0o755)
        (prefix / "bin").mkdir()
        (prefix / "bin/codex").symlink_to(entry)
        factory = self.root / "codex-real"
        factory.write_text("""#!/bin/bash
if [ "$1" = --version ]; then echo factory-1; exit 0; fi
echo "factory $*"
exit "${FACTORY_EXIT:-0}"
""")
        factory.chmod(0o755)
        self.env = dict(os.environ, NPM_CONFIG_PREFIX=str(prefix), CODEX_CONFIG_DIR=temp.name,
                        NODE_PATH="", PATH=f"{temp.name}:{os.environ['PATH']}")
        self.cache = self.root / "shadow"
        self.wrapper = (ROOT / "container/codex-wrapper").read_text(encoding="utf-8").replace(
            "/opt/aisc/toolchain", temp.name).replace("/run/aisc/codex-packages", str(self.cache)
        ).replace("/usr/local/bin/lib/env-inject.sh", "/dev/null")

    def launch(self, args=("-s", "read-only", "hello"), **env):
        return subprocess.run(["bash", "-c", self.wrapper, "codex", *args],
                              cwd=self.root, env={**self.env, **env}, timeout=8,
                              text=True, capture_output=True)

    def test_default_permissions_apply_to_update_and_fallback(self):
        self.assertEqual(self.launch(args=()).stdout,
                         "updated --dangerously-bypass-approvals-and-sandbox\n")
        self.platform.unlink()
        shutil.rmtree(self.cache)
        self.assertEqual(self.launch(args=()).stdout,
                         "factory --dangerously-bypass-approvals-and-sandbox\n")

    def test_shadow_resolves_sibling_platform_package(self):
        for _ in range(2):
            result = self.launch()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "updated -s read-only hello\n")


    def assert_factory(self, result):
        self.assertEqual(result.stdout, "factory -s read-only hello\n", result.stderr)
        self.assertIn("factory-1", result.stderr)

    def test_missing_platform_falls_back_once_then_retries(self):
        self.platform.unlink()
        result = self.launch(FACTORY_EXIT="17")
        self.assert_factory(result)
        self.assertEqual(result.returncode, 17)
        self.platform.write_text('{"version":"repaired"}')
        self.assertEqual(self.launch().stdout, "updated -s read-only hello\n")

    def test_same_version_rebuilds_broken_cached_platform(self):
        self.assertEqual(self.launch().returncode, 0)
        cached = next(self.cache.rglob("codex-linux-x64/package.json"))
        cached.unlink()
        self.assertEqual(self.launch().stdout, "updated -s read-only hello\n")

    def test_concurrent_first_start(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(self.launch) for _ in range(2)]
            for future in futures:
                self.assertEqual(future.result().stdout, "updated -s read-only hello\n")

    def test_failed_copy_and_unavailable_factory(self):
        copy = self.root / "cp"
        copy.write_text("#!/bin/bash\nexit 1\n")
        copy.chmod(0o755)
        self.assert_factory(self.launch())
        (self.root / "codex-real").write_text("#!/bin/bash\nexit 1\n")
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("also unavailable", result.stderr)

    def test_no_replay_after_task_failure_or_cancel(self):
        for status in (1, 130):
            result = self.launch(TASK_EXIT=str(status))
            self.assertEqual(result.returncode, status)
            self.assertEqual(result.stdout, "updated -s read-only hello\n")

    def test_opt_in_bounded_startup_log(self):
        log = self.root / "aisc-startup.log"
        self.assertEqual(self.launch().returncode, 0)
        self.assertFalse(log.exists())
        shutil.rmtree(self.cache)
        self.platform.write_text('{"version":"codex-cli 1.2.3"}')
        result = self.launch(AISC_CODEX_DIAGNOSTICS="1", AISC_AGENT="codex",
                             OPENAI_API_KEY="sensitive", args=("secret-prompt",))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = log.read_text()
        for field in ("entry=workbench", "stage=lock", "stage=copy", "stage=probe",
                      "elapsed_ms=", "version=1.2.3", "stage=exec-update"):
            self.assertIn(field, data)
        self.assertIn("version=1.2.3", data.splitlines()[-1])
        self.assertNotIn("secret", data)
        self.assertNotIn("sensitive", data)
        log.write_text("x" * 65536)
        self.platform.unlink()
        shutil.rmtree(self.cache)
        self.assert_factory(self.launch(AISC_CODEX_DIAGNOSTICS="1"))
        self.assertLess(log.stat().st_size, 65536)
        self.assertIn("stage=fallback-probe", log.read_text())
        self.assertIn("stage=exec-factory", log.read_text())
        self.assertIn("entry=manual", log.read_text())

    def test_log_destination_failure_is_nonfatal(self):
        target = self.root / "unrelated"
        target.write_text("untouched")
        (self.root / "aisc-startup.log").symlink_to(target)
        self.assertEqual(self.launch(AISC_CODEX_DIAGNOSTICS="1").returncode, 0)
        self.assertEqual(target.read_text(), "untouched")

    def test_install_lock_timeout(self):
        import fcntl
        self.cache.mkdir()
        with (self.cache / "install.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.wrapper = self.wrapper.replace("wait_seconds=120", "wait_seconds=1")
            result = self.launch()
            self.assert_factory(result)
            self.assertIn("lock", result.stderr)
        self.assertEqual(self.launch().returncode, 0)

    def test_copy_timeout_then_retry(self):
        copy = self.root / "cp"
        copy.write_text("#!/bin/bash\nsleep 4\n")
        copy.chmod(0o755)
        self.wrapper = self.wrapper.replace("wait_seconds=120", "wait_seconds=1")
        result = self.launch()
        self.assert_factory(result)
        self.assertIn("copy", result.stderr)
        copy.unlink()
        self.assertEqual(self.launch().stdout, "updated -s read-only hello\n")


class ResolvedCcSwitchAssetPresetTests(unittest.TestCase):
    def test_resolved_cc_switch_asset_must_not_consume_a_stale_preset(self):
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn('if [ -f "/tmp/dl/${CC_SWITCH_ASSET_NAME}" ]; then ccs_preset="/tmp/dl/${CC_SWITCH_ASSET_NAME}"; fi', dockerfile)
        # Resolver pin v5.11.3 + staged v5.10.5 once fell into the glob fallback
        # and failed sha256; a resolved build must download the exact asset.
        self.assertNotIn('else ccs_preset="$(ls /tmp/dl/cc-switch-cli-', dockerfile)
