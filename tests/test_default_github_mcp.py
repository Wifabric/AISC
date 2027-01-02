"""Default official GitHub MCP registration and ownership rules."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import subprocess
import sys
import tomllib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "container" / "lib" / "default_mcp.py"

spec = importlib.util.spec_from_file_location("aisc_default_mcp", MODULE_PATH)
assert spec and spec.loader
DEFAULT_MCP = importlib.util.module_from_spec(spec)
spec.loader.exec_module(DEFAULT_MCP)


class DefaultGithubMcpWiringTests(unittest.TestCase):
    def test_image_contains_default_mcp_helper(self):
        dockerfile = (ROOT / "container" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn(
            "COPY container/lib/default_mcp.py /usr/local/bin/lib/default_mcp.py",
            dockerfile,
        )

    def test_entrypoint_does_not_seed_default_mcp(self):
        entrypoint = (ROOT / "container" / "entrypoint.sh").read_text(encoding="utf-8")
        self.assertNotIn("default_mcp.py", entrypoint)
        self.assertNotIn("CC_SWITCH_DEFAULT_MCP_LOG", entrypoint)


class DefaultGithubMcpTests(unittest.TestCase):
    def _layout(self, root: Path):
        config_dir = root / "cc-switch"
        project_dir = root / "project"
        codex_dir = root / "codex"
        config_dir.mkdir()
        project_dir.mkdir()
        codex_dir.mkdir()
        db = sqlite3.connect(config_dir / "cc-switch.db")
        db.execute("""
            CREATE TABLE mcp_servers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, server_config TEXT NOT NULL,
                description TEXT, homepage TEXT, docs TEXT, tags TEXT NOT NULL DEFAULT '[]',
                enabled_claude BOOLEAN NOT NULL DEFAULT 0,
                enabled_codex BOOLEAN NOT NULL DEFAULT 0,
                enabled_gemini BOOLEAN NOT NULL DEFAULT 0,
                enabled_grokbuild BOOLEAN NOT NULL DEFAULT 0,
                enabled_opencode BOOLEAN NOT NULL DEFAULT 0,
                enabled_mcode BOOLEAN NOT NULL DEFAULT 0,
                enabled_agy BOOLEAN NOT NULL DEFAULT 0,
                enabled_kimi BOOLEAN NOT NULL DEFAULT 0,
                enabled_hermes BOOLEAN NOT NULL DEFAULT 0,
                enabled_pi BOOLEAN NOT NULL DEFAULT 0
            )
        """)
        db.commit()
        db.close()
        return config_dir, project_dir, codex_dir

    def _row(self, config_dir: Path):
        db = sqlite3.connect(config_dir / "cc-switch.db")
        row = db.execute(
            "SELECT server_config, enabled_claude, enabled_codex, tags FROM mcp_servers WHERE id='github'"
        ).fetchone()
        db.close()
        return row

    def _sync(self, config_dir, project_dir, codex_dir):
        return DEFAULT_MCP.synchronize(
            config_dir=config_dir,
            project_dir=project_dir,
            codex_config_dir=codex_dir,
        )

    def test_fresh_runtime_installs_official_mcp_and_writes_both_agents(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            result = self._sync(config_dir, project_dir, codex_dir)

            self.assertEqual(result, "installed")
            server_config, claude, codex, tags = self._row(config_dir)
            self.assertEqual(json.loads(server_config), {
                "url": "https://api.githubcopilot.com/mcp/",
                "type": "http",
                "bearer_token_env_var": "GITHUB_PAT_TOKEN",
            })
            self.assertTrue(claude)
            self.assertTrue(codex)
            self.assertIn("aisc-default", tags)
            claude_doc = json.loads((project_dir / ".mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(claude_doc["mcpServers"]["github"], {
                "type": "http", "url": "https://api.githubcopilot.com/mcp/",
            })
            codex_text = (codex_dir / "config.toml").read_text(encoding="utf-8")
            self.assertIn('[mcp_servers.github]', codex_text)
            self.assertIn('type = "http"', codex_text)
            self.assertIn('url = "https://api.githubcopilot.com/mcp/"', codex_text)
            self.assertIn('bearer_token_env_var = "GITHUB_PAT_TOKEN"', codex_text)
            self.assertNotIn('command', codex_text)

    def test_codex_config_drops_stdio_keys_from_existing_github_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            self._sync(config_dir, project_dir, codex_dir)
            # cc-switch 曾写出带空 command 的 stdio 形态条目；codex >=0.174.0 见 command 即拒绝 url。
            (codex_dir / "config.toml").write_text(
                '[mcp_servers.github]\n'
                'command = ""\n'
                'args = []\n'
                'env = {}\n'
                'cwd = "/tmp"\n'
                'url = "https://api.githubcopilot.com/mcp/"\n',
                encoding="utf-8",
            )

            self.assertEqual(self._sync(config_dir, project_dir, codex_dir), "synced")

            codex_text = (codex_dir / "config.toml").read_text(encoding="utf-8")
            self.assertIn('[mcp_servers.github]', codex_text)
            self.assertIn('url = "https://api.githubcopilot.com/mcp/"', codex_text)
            for key in ("command", "args", "env", "cwd"):
                self.assertNotIn(f"{key} =", codex_text)

    @unittest.skipUnless(sys.platform == "linux", "Linux container wrappers")
    def test_both_launchers_repair_historical_cc_switch_output_before_exec(self):
        with tempfile.TemporaryDirectory() as temp:
            config, project, codex = self._layout(Path(temp))
            # Both launchers verify the selected provider before repairing MCP.
            with contextlib.closing(sqlite3.connect(config / "cc-switch.db")) as db:
                db.executescript("""
                    CREATE TABLE providers (
                        id TEXT, app_type TEXT, settings_config TEXT,
                        is_current INTEGER, in_failover_queue INTEGER
                    );
                    CREATE TABLE proxy_config (app_type TEXT PRIMARY KEY, auto_failover_enabled INTEGER);
                    INSERT INTO providers VALUES ('codex-official', 'codex', '{}', 1, 0);
                """)
            self._sync(config, project, codex)
            wrapper = (ROOT / "container/codex-wrapper").read_text().replace(
                "/usr/local/bin/lib", str(MODULE_PATH.parent))
            binary = Path(temp) / "codex-real"
            binary.write_text("#!/bin/bash\n! grep -q command \"$CODEX_HOME/config.toml\"\n")
            binary.chmod(0o755)
            path = codex / "config.toml"
            for agent in ("codex", "manual"):
                with self.subTest(agent=agent):
                    with contextlib.closing(sqlite3.connect(config / "cc-switch.db")) as db:
                        db.execute("UPDATE mcp_servers SET server_config=?", (json.dumps({
                            "url": DEFAULT_MCP.OFFICIAL_URL, "bearer_token_env_var": "MY_ENV",
                        }),))
                        db.commit()
                    path.write_text('[mcp_servers.github]\ncommand=""\nargs=[]\nenv={}\ncwd="/"\n'
                                    'url="https://api.githubcopilot.com/mcp/"\n'
                                    'bearer_token_env_var="MY_ENV"\n[features]\nkeep=true\n')
                    env = dict(os.environ, AISC_AGENT=agent, CODEX_HOME=str(codex),
                               CODEX_CONFIG_DIR=str(codex), CC_SWITCH_CONFIG_DIR=str(config),
                               NPM_CONFIG_PREFIX=temp, PATH=temp + ":" + os.environ["PATH"])
                    result = subprocess.run(["bash", "-c", wrapper], env=env, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn(b"MY_ENV", result.stderr + result.stdout)
                    self.assertEqual(json.loads(self._row(config)[0])["type"], "http")
                    live = tomllib.loads(path.read_text())
                    self.assertTrue(live["features"]["keep"])
                    self.assertEqual(live["mcp_servers"]["github"], {
                        "type": "http", "url": DEFAULT_MCP.OFFICIAL_URL,
                        "bearer_token_env_var": "MY_ENV",
                    })

    def test_resync_and_startup_leave_custom_disabled_or_deleted_entries_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            config, project, codex = self._layout(Path(temp))
            self._sync(config, project, codex)
            path = codex / "config.toml"
            official = 'url="https://api.githubcopilot.com/mcp/"\n'
            for fields in ('url="https://custom.example/mcp"\ncommand=""\n',
                           'command="stdio"\n', official + 'command="real"\n',
                           official + 'enabled=false\ncommand=""\n', ''):
                with self.subTest(fields=fields):
                    text = '[mcp_servers.github]\n' + fields if fields else 'model="keep"\n'
                    path.write_text(text)
                    DEFAULT_MCP.repair_codex(config, codex)
                    self._sync(config, project, codex)
                    self.assertEqual(path.read_text(), text)
            (config / DEFAULT_MCP.MARKER_FILE).unlink()
            with contextlib.closing(sqlite3.connect(config / "cc-switch.db")) as db:
                db.execute("UPDATE mcp_servers SET tags='[]'")
                db.commit()
            text = '[mcp_servers.github]\n' + official + 'command=""\n'
            path.write_text(text)
            DEFAULT_MCP.repair_codex(config, codex)
            self.assertEqual(self._sync(config, project, codex), "custom")
            self.assertEqual(path.read_text(), text)

    def test_repeated_sync_restores_codex_auth_after_cc_switch_projects_claude_headers(self):
        with tempfile.TemporaryDirectory() as temp:
            config, project, codex = self._layout(Path(temp))
            self._sync(config, project, codex)
            server = {"url": DEFAULT_MCP.OFFICIAL_URL,
                      "headers": {"Authorization": "Bearer synthetic-claude"},
                      "http_headers": {"Authorization": "Bearer synthetic-codex"}}
            with contextlib.closing(sqlite3.connect(config / "cc-switch.db")) as db:
                db.execute("UPDATE mcp_servers SET server_config=?", (json.dumps(server),))
                db.commit()
            path = codex / "config.toml"
            path.write_text('[mcp_servers.github]\ncommand=""\n'
                            'url="https://api.githubcopilot.com/mcp/"\n'
                            'headers={Authorization="Bearer synthetic-claude"}\n'
                            'http_headers={Authorization="Bearer synthetic-claude"}\n'
                            'bearer_token_env_var="GITHUB_PAT_TOKEN"\n')
            for _ in range(2):
                self._sync(config, project, codex)
                self.assertEqual(tomllib.loads(path.read_text())["mcp_servers"]["github"],
                                 dict(type="http", url=server["url"], http_headers=server["http_headers"]))
                self.assertEqual(json.loads(self._row(config)[0]), dict(server, type="http"))

    def test_personal_auth_survives_managed_sync_and_deletion(self):
        with tempfile.TemporaryDirectory() as temp:
            config, project, codex = self._layout(Path(temp))
            self._sync(config, project, codex)
            path = codex / "config.toml"
            for state in ("managed", "disabled", "deleted"):
                with contextlib.closing(sqlite3.connect(config / "cc-switch.db")) as db:
                    if state == "deleted":
                        db.execute("DELETE FROM mcp_servers")
                    else:
                        server = {"url": DEFAULT_MCP.OFFICIAL_URL,
                                  "http_headers": {"Authorization": "Bearer synthetic"}}
                        db.execute("UPDATE mcp_servers SET server_config=?, enabled_codex=?",
                                   (json.dumps(server), state == "managed"))
                    db.commit()
                for auth in ('http_headers={X="mine"}', 'bearer_token_env_var="PERSONAL"'):
                    with self.subTest(state=state, auth=auth):
                        text = '[mcp_servers.github]\nurl="https://api.githubcopilot.com/mcp/"\n' + auth + '\n'
                        path.write_text(text)
                        DEFAULT_MCP.repair_codex(config, codex)
                        self._sync(config, project, codex)
                        self.assertEqual(path.read_text(), text)

    def test_invalid_marker_cannot_remove_an_unowned_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            config, project, codex = self._layout(Path(temp))
            (config / DEFAULT_MCP.MARKER_FILE).write_text("{}")
            path = codex / "config.toml"
            text = '[mcp_servers.github]\nurl="https://api.githubcopilot.com/mcp/"\n'
            path.write_text(text)
            self._sync(config, project, codex)
            self.assertEqual(path.read_text(), text)

    def test_existing_custom_database_row_is_never_replaced_or_synced(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            db = sqlite3.connect(config_dir / "cc-switch.db")
            db.execute(
                "INSERT INTO mcp_servers (id,name,server_config,tags,enabled_claude,enabled_codex) "
                "VALUES ('github','github','{\"url\":\"https://custom.example/mcp\"}','mine',1,0)"
            )
            db.commit(); db.close()
            (project_dir / ".mcp.json").write_text(json.dumps({
                "mcpServers": {"github": {"type": "http", "url": "https://custom.example/mcp"}}
            }), encoding="utf-8")
            (codex_dir / "config.toml").write_text(
                '[mcp_servers.github]\nurl = "https://custom.example/mcp"\n', encoding="utf-8")

            result = self._sync(config_dir, project_dir, codex_dir)

            self.assertEqual(result, "custom")
            self.assertEqual(self._row(config_dir)[0], '{"url":"https://custom.example/mcp"}')
            self.assertIn("custom.example", (project_dir / ".mcp.json").read_text(encoding="utf-8"))
            self.assertIn("custom.example", (codex_dir / "config.toml").read_text(encoding="utf-8"))

    def test_disabled_default_removes_only_its_live_entries_and_preserves_others(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            db = sqlite3.connect(config_dir / "cc-switch.db")
            db.execute(
                "INSERT INTO mcp_servers (id,name,server_config,tags,enabled_claude,enabled_codex) "
                "VALUES ('github','github','{\"url\":\"https://api.githubcopilot.com/mcp/\"}',"
                "'aisc-default,github',0,0)"
            )
            db.commit(); db.close()
            (project_dir / ".mcp.json").write_text(json.dumps({
                "keep": 1,
                "mcpServers": {
                    "other": {"type": "http", "url": "https://other"},
                    "github": {"type": "http", "url": "https://api.githubcopilot.com/mcp/"},
                },
            }), encoding="utf-8")
            (codex_dir / "config.toml").write_text(
                'retain = true\n\n[mcp_servers.other]\nurl = "https://other"\n\n'
                '[mcp_servers.github]\nurl = "https://api.githubcopilot.com/mcp/"\n',
                encoding="utf-8")

            result = self._sync(config_dir, project_dir, codex_dir)

            self.assertEqual(result, "synced")
            claude_doc = json.loads((project_dir / ".mcp.json").read_text(encoding="utf-8"))
            self.assertNotIn("github", claude_doc["mcpServers"])
            self.assertIn("other", claude_doc["mcpServers"])
            codex_text = (codex_dir / "config.toml").read_text(encoding="utf-8")
            self.assertNotIn("[mcp_servers.github]", codex_text)
            self.assertIn("retain = true", codex_text)
            self.assertIn("[mcp_servers.other]", codex_text)

    def test_cc_switch_clearing_tags_does_not_lose_aisc_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            self._sync(config_dir, project_dir, codex_dir)
            db = sqlite3.connect(config_dir / "cc-switch.db")
            db.execute("UPDATE mcp_servers SET enabled_claude=0, tags='[]' WHERE id='github'")
            db.commit(); db.close()

            self.assertEqual(self._sync(config_dir, project_dir, codex_dir), "synced")
            self.assertFalse((project_dir / ".mcp.json").exists())
            self.assertIn("[mcp_servers.github]", (codex_dir / "config.toml").read_text(encoding="utf-8"))

    def test_deleted_default_conflict_removed_from_live_on_sync_or_startup(self):
        with tempfile.TemporaryDirectory() as temp:
            cc, project, home = self._layout(Path(temp))
            self._sync(cc, project, home)
            with contextlib.closing(sqlite3.connect(cc / "cc-switch.db")) as db:
                db.execute("DELETE FROM mcp_servers")
                db.commit()
            path = home / "config.toml"
            other = '# keep\n[mcp_servers.local]\ncommand="local"\n'
            for startup in (True, False):
                with self.subTest(startup=startup):
                    path.write_text('[mcp_servers.github]\ncommand=""\n'
                                    'url="https://api.githubcopilot.com/mcp/"\n'
                                    'bearer_token_env_var="GITHUB_PAT_TOKEN"\n' + other)
                    if startup:
                        DEFAULT_MCP.repair_codex(cc, home)
                    else:
                        self.assertEqual(self._sync(cc, project, home), "deleted")
                    self.assertEqual(tomllib.loads(path.read_text()), tomllib.loads(other))
                    self.assertIsNone(self._row(cc))

    def test_deleted_default_backup_repair_is_independent_and_repeatable(self):
        with tempfile.TemporaryDirectory() as temp:
            cc, project, home = self._layout(Path(temp))
            self._sync(cc, project, home)
            path = home / "config.toml"
            payload = {"auth": {"OPENAI_API_KEY": "synthetic"},
                       "config": 'model="keep"\n[mcp_servers.github]\ncommand=""\n'
                                 'url="https://api.githubcopilot.com/mcp/"\n'}
            with contextlib.closing(sqlite3.connect(cc / "cc-switch.db")) as db:
                db.execute("DELETE FROM mcp_servers")
                db.execute("CREATE TABLE proxy_live_backup (app_type TEXT PRIMARY KEY, "
                           "original_config TEXT NOT NULL, backed_up_at TEXT NOT NULL)")
                db.execute("INSERT INTO proxy_live_backup VALUES ('claude', ?, 'then')",
                           (json.dumps(payload),))
                for startup in (True, False):
                    with self.subTest(startup=startup):
                        path.unlink(missing_ok=True)
                        db.execute("INSERT OR REPLACE INTO proxy_live_backup VALUES ('codex', ?, 'then')",
                                   (json.dumps(payload),))
                        db.commit()
                        if startup:
                            DEFAULT_MCP.repair_codex(cc, home)
                        else:
                            self.assertEqual(self._sync(cc, project, home), "deleted")
                        self.assertFalse(path.exists())
                        rows = dict(db.execute("SELECT app_type,original_config FROM proxy_live_backup"))
                        self.assertEqual(rows["claude"], json.dumps(payload))
                        restored = json.loads(rows["codex"])
                        self.assertEqual(restored, dict(payload, config='model="keep"\n'))
                        path.write_text(restored["config"])
                        self.assertEqual(self._sync(cc, project, home), "deleted")
                        self.assertEqual(path.read_text(), restored["config"])
                        self.assertIsNone(self._row(cc))

    def test_deleted_default_does_not_claim_custom_or_disabled_live_or_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            cc, project, home = self._layout(Path(temp))
            self._sync(cc, project, home)
            path = home / "config.toml"
            conflict = '[mcp_servers.github]\nurl="https://api.githubcopilot.com/mcp/"\ncommand=""\n'
            with contextlib.closing(sqlite3.connect(cc / "cc-switch.db")) as db:
                db.execute("DELETE FROM mcp_servers")
                db.execute("CREATE TABLE proxy_live_backup (app_type TEXT PRIMARY KEY, "
                           "original_config TEXT NOT NULL, backed_up_at TEXT NOT NULL)")
                for text in (conflict.replace('command=""', 'command="real"'),
                             conflict.replace('command=""', ''), conflict.replace('githubcopilot', 'custom'),
                             conflict + 'enabled=false\n', conflict + 'http_headers={X="personal"}\n',
                             conflict + 'bearer_token_env_var="PERSONAL"\n', conflict + 'args=["foo"]\n',
                             conflict + 'env={A="B"}\n', conflict + 'cwd="/personal"\n',
                             conflict + 'startup_timeout_sec=40\n', 'malformed = ['):
                    with self.subTest(text=text):
                        path.write_text(text)
                        payload = json.dumps({"config": text})
                        db.execute("INSERT OR REPLACE INTO proxy_live_backup VALUES ('codex', ?, 'then')",
                                   (payload,))
                        db.commit()
                        DEFAULT_MCP.repair_codex(cc, home)
                        self.assertEqual(self._sync(cc, project, home), "deleted")
                        self.assertEqual(path.read_text(), text)
                        self.assertEqual(db.execute("SELECT original_config FROM proxy_live_backup").fetchone(),
                                         (payload,))
                path.unlink()
                (cc / DEFAULT_MCP.MARKER_FILE).unlink()
                db.execute("UPDATE proxy_live_backup SET original_config=?", (json.dumps({"config": conflict}),))
                db.commit()
                (project / ".mcp.json").unlink()
                self.assertEqual(self._sync(cc, project, home), "custom-live")
                self.assertIsNone(self._row(cc))
                self.assertFalse(path.exists())

    def test_marker_without_row_means_user_deleted_and_is_not_reinstalled(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            self._sync(config_dir, project_dir, codex_dir)
            db = sqlite3.connect(config_dir / "cc-switch.db")
            db.execute("DELETE FROM mcp_servers WHERE id='github'")
            db.commit(); db.close()
            (project_dir / ".mcp.json").unlink()

            self.assertEqual(self._sync(config_dir, project_dir, codex_dir), "deleted")
            self.assertIsNone(self._row(config_dir))
            self.assertFalse((project_dir / ".mcp.json").exists())

    def test_existing_default_row_preserves_user_switches_on_resync(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            self._sync(config_dir, project_dir, codex_dir)
            db = sqlite3.connect(config_dir / "cc-switch.db")
            db.execute("UPDATE mcp_servers SET enabled_claude=0, enabled_codex=1 WHERE id='github'")
            db.commit(); db.close()

            self.assertEqual(self._sync(config_dir, project_dir, codex_dir), "synced")
            self.assertEqual(self._row(config_dir)[1:3], (0, 1))
            self.assertFalse((project_dir / ".mcp.json").exists())
            codex_text = (codex_dir / "config.toml").read_text(encoding="utf-8")
            self.assertIn("[mcp_servers.github]", codex_text)

    def test_custom_live_github_without_ssot_is_not_claimed(self):
        with tempfile.TemporaryDirectory() as temp:
            config_dir, project_dir, codex_dir = self._layout(Path(temp))
            (project_dir / ".mcp.json").write_text(json.dumps({
                "mcpServers": {"github": {"type": "http", "url": "https://custom.example"}}
            }), encoding="utf-8")

            result = self._sync(config_dir, project_dir, codex_dir)
            self.assertEqual(result, "custom-live")
            self.assertIsNone(self._row(config_dir))
