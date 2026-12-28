"""Resolve credentials only from the selected provider, never from live login state."""
import json
import os
import sqlite3
import sys
import tomllib
from contextlib import closing
from pathlib import Path
from typing import Any


def claude_key(env):
    """A secondary Claude key must agree with the primary when both exist."""
    values = [env.get(k) for k in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY") if env.get(k)]
    if not values or any(not isinstance(value, str) or value != values[0] for value in values):
        return ""
    key = values[0].strip()
    if key in {"PROXY_MANAGED", "AISC_PROXY_PLACEHOLDER"} or key.startswith(("sk-ant-oat", "sk-ant-ort")):
        return ""
    return key


def _selected_codex_provider(config, row_id):
    providers = config.get("model_providers")
    if not isinstance(providers, dict) or row_id == "codex-official":
        return {}
    selected = config.get("model_provider")
    if selected is not None:
        return providers.get(selected, {}) if isinstance(selected, str) else {}
    if row_id in providers:
        return providers[row_id]
    return next(iter(providers.values())) if len(providers) == 1 else {}


def codex_fields(settings: dict[str, Any], pid: str) -> dict[str, str]:
    """Only the chosen TOML provider owns a key. cc-switch may mirror the
    current live auth.OPENAI_API_KEY onto any row, including the official one."""
    fields = {"base_url": "", "model": "", "api_key": ""}
    config_text = settings.get("config")
    toml: dict[str, Any] = {}
    if isinstance(config_text, str) and config_text:
        try:
            toml = tomllib.loads(config_text)
        except Exception:
            toml = {}
    fields["model"] = str(toml.get("model") or "")
    entry = _selected_codex_provider(toml, pid)
    if isinstance(entry, dict):
        fields["base_url"] = str(entry.get("base_url") or "")
        key = entry.get("api_key")
        providers = toml.get("model_providers", {})
        # Imported rows can use an alias such as "custom". A competing
        # definition for this same row makes that alias ambiguous.
        if isinstance(providers, dict) and pid in providers and toml.get("model_provider", pid) != pid:
            return fields
        if (fields["base_url"] and isinstance(key, str)
                and key.strip() not in {"", "PROXY_MANAGED", "AISC_PROXY_PLACEHOLDER"}):
            fields["api_key"] = key.strip()
    return fields


def sync_codex(db_path, pid, settings):
    """Repair the cc-switch transport copy without overwriting a concurrent edit."""
    own = codex_fields(settings, pid)["api_key"]
    auth = settings.get("auth", {})
    if not own or not isinstance(auth, dict):
        raise ValueError(f"{pid}: enter this provider's API key")
    if auth.get("OPENAI_API_KEY") == own:
        return
    updated = {**settings, "auth": {**auth, "OPENAI_API_KEY": own}}
    with closing(sqlite3.connect(db_path, timeout=15)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        query = "SELECT settings_config FROM providers WHERE id=? AND app_type='codex'"
        old = db.execute(query, (pid,)).fetchone()
        if not old or json.loads(old[0]) != settings:
            raise ValueError(f"{pid}: provider changed, refresh and retry")
        db.execute("UPDATE providers SET settings_config=? WHERE id=? AND app_type='codex'",
                   (json.dumps(updated, ensure_ascii=False, separators=(",", ":")), pid))
        saved = db.execute(query, (pid,)).fetchone()
        if not saved or json.loads(saved[0]) != updated:
            raise ValueError(f"{pid}: could not verify the API key update")
    settings["auth"] = updated["auth"]


def verify_launch(agent):
    """Do not let a failed startup repair fall through to a stale worker."""
    root = os.environ.get("CC_SWITCH_CONFIG_DIR")
    if not root or not (path := Path(root) / "cc-switch.db").is_file():
        return
    try:
        with closing(sqlite3.connect(path, timeout=5)) as db:
            rows = db.execute("""
                SELECT id, settings_config FROM providers
                WHERE app_type=? AND (is_current=1 OR
                    (in_failover_queue=1 AND EXISTS (
                        SELECT 1 FROM proxy_config WHERE app_type=? AND auto_failover_enabled=1)))
            """, (agent, agent)).fetchall()
        for pid, raw in rows:
            settings = json.loads(raw)
            if agent == "codex":
                fields = codex_fields(settings, pid)
                if not fields["base_url"] and pid in ("codex-official", "default"):
                    continue
                key = fields["api_key"]
                if key and settings.get("auth", {}).get("OPENAI_API_KEY") == key:
                    continue
            else:
                env = settings.get("env", {})
                if not env.get("ANTHROPIC_BASE_URL") or claude_key(env):
                    continue
            raise SystemExit(f"{pid}: verify this provider's API key and retry")
    except (ValueError, TypeError, AttributeError, sqlite3.Error):
        raise SystemExit(f"Could not verify {agent} provider credentials") from None


if __name__ == "__main__":
    verify_launch(sys.argv[1])
