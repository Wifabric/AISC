#!/usr/bin/env python3
"""Idempotent registration for the official hosted GitHub MCP server.

The cc-switch SQLite database remains the extension SSOT. This helper owns only
the fresh ``github`` row that AISC creates; a pre-existing row (or a live
``github`` entry without an SSOT row) is treated as user configuration and is
never replaced.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import tempfile
import tomllib
import datetime
from pathlib import Path
from typing import Any, TextIO

SERVER_ID = "github"
DEFAULT_TAG = "aisc-default"
MARKER_FILE = ".aisc-default-github-mcp.json"
OFFICIAL_URL = "https://api.githubcopilot.com/mcp/"
DEFAULT_TOKEN_ENV = "GITHUB_PAT_TOKEN"
DEFAULT_CONFIG = {
    "type": "http",
    "url": OFFICIAL_URL,
    "bearer_token_env_var": DEFAULT_TOKEN_ENV,
}
DESCRIPTION = "GitHub 官方 MCP：管理仓库、Issues、PR、Actions 等 GitHub 上下文。"
HOMEPAGE = "https://github.com/github/github-mcp-server"
DOCS = "https://github.com/github/github-mcp-server#remote-github-mcp-server"


def _marker_path(config_dir: Path) -> Path:
    return config_dir / MARKER_FILE


def _write_marker(config_dir: Path) -> None:
    _atomic_write(
        _marker_path(config_dir),
        json.dumps({
            "schema": "aisc.default-mcp/v1",
            "server_id": SERVER_ID,
            "url": OFFICIAL_URL,
        }, indent=2) + "\n",
        mode=0o600,
    )


def _connect(config_dir: Path) -> sqlite3.Connection:
    return sqlite3.connect(config_dir / "cc-switch.db", timeout=10)


def _tags(value: Any) -> list[str]:
    if not isinstance(value, str):
        return []
    return [tag.strip() for tag in value.split(",") if tag.strip()]


def _read_row(config_dir: Path) -> tuple[Any, ...] | None:
    connection = _connect(config_dir)
    try:
        return connection.execute(
            "SELECT server_config, enabled_claude, enabled_codex, tags "
            "FROM mcp_servers WHERE id=?",
            (SERVER_ID,),
        ).fetchone()
    finally:
        connection.close()


def _insert_default(config_dir: Path) -> None:
    connection = _connect(config_dir)
    try:
        connection.execute(
            "INSERT INTO mcp_servers ("
            "id, name, server_config, description, homepage, docs, tags,"
            "enabled_claude, enabled_codex"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1)",
            (
                SERVER_ID, "GitHub", json.dumps(DEFAULT_CONFIG, separators=(",", ":")),
                DESCRIPTION, HOMEPAGE, DOCS, f"{DEFAULT_TAG},{SERVER_ID}",
            ),
        )
        connection.commit()
        _write_marker(config_dir)
    finally:
        connection.close()

def _json_document(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _live_has_custom(project_dir: Path, codex_config_dir: Path) -> bool:
    claude = _json_document(project_dir / ".mcp.json").get("mcpServers")
    if isinstance(claude, dict) and SERVER_ID in claude:
        return True
    codex_path = codex_config_dir / "config.toml"
    try:
        text = codex_path.read_text(encoding="utf-8")
    except OSError:
        return False
    return SERVER_ID in tomllib.loads(text).get("mcp_servers", {})


def _atomic_write(path: Path, text: str, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n',
                                         dir=path.parent, prefix=path.name+'.', delete=False) as output:
            temporary = Path(output.name)
            if mode is not None:
                os.chmod(temporary, mode)
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _sync_claude(project_dir: Path, server: dict[str, Any], enabled: bool) -> None:
    path = project_dir / ".mcp.json"
    document = _json_document(path)
    servers = document.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    if enabled:
        entry = dict(servers.get(SERVER_ID) or {})
        entry.update(type="http", url=str(server.get("url", "")))
        headers = server.get("headers")
        if isinstance(headers, dict) and headers:
            entry["headers"] = headers
        servers[SERVER_ID] = entry
    else:
        servers.pop(SERVER_ID, None)
    if servers:
        document["mcpServers"] = servers
    else:
        document.pop("mcpServers", None)
    if document:
        _atomic_write(path, json.dumps(document, indent=2, ensure_ascii=False) + "\n", mode=0o600)
    elif path.exists():
        path.unlink()


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _toml_value(value: Any) -> str:
    if isinstance(value, str):
        return _toml_string(value)
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, list):
        return '[' + ', '.join(_toml_value(v) for v in value) + ']'
    if isinstance(value, dict):
        return '{ ' + ', '.join(_toml_string(k)+' = '+_toml_value(v) for k, v in value.items()) + ' }'
    raise ValueError('Unsupported MCP TOML value')


def _official_http(entry: Any) -> bool:
    return (isinstance(entry, dict) and entry.get("url") == OFFICIAL_URL
            and entry.get("type", "http") == "http" and entry.get("command", "") == "")


def _owned(config_dir: Path, tags: str) -> bool:
    marker = _json_document(_marker_path(config_dir))
    return DEFAULT_TAG in _tags(tags) or (
        marker.get("schema") == "aisc.default-mcp/v1" and marker.get("server_id") == SERVER_ID
        and marker.get("url") == OFFICIAL_URL
    )


def _managed_codex(live: Any, server: dict[str, Any]) -> bool:
    # A URL/marker alone does not identify a cc-switch projection.
    if not _official_http(live) or live.get("enabled") is False:
        return False
    for key, value in live.items():
        if key in ("type", "url", "command", "args", "env", "cwd", "enabled"):
            continue
        if key == "bearer_token_env_var" and value == DEFAULT_TOKEN_ENV:
            continue
        if key == "http_headers" and value == server.get("headers"):
            continue
        if value != server.get(key):
            return False
    return True


def _normalize(server: dict[str, Any]) -> dict[str, Any]:
    # cc-switch 5.13 treats a missing transport in SQLite as stdio, even for URLs.
    result = dict(server, type="http")
    for key in ("command", "args", "env", "cwd"):
        result.pop(key, None)
    return result


def repair_codex(config_dir: Path, codex_dir: Path) -> None:
    """Migrate an owned record without ever seeding a missing server or agent."""
    path = codex_dir / "config.toml"
    db = config_dir / "cc-switch.db"
    if not db.is_file() or db.is_symlink() or not path.is_file() or path.is_symlink():
        return
    row = _read_row(config_dir)
    if not row or not row[2] or not _owned(config_dir, row[3]):
        return
    server = json.loads(row[0])
    text = path.read_text(encoding="utf-8")
    document = tomllib.loads(text)
    live = document.get("mcp_servers", {}).get(SERVER_ID)
    if not _official_http(server) or not _managed_codex(live, server):
        return
    normalized = _normalize(server)
    if normalized != server:
        connection = _connect(config_dir)
        try:
            with connection:
                updated = connection.execute(
                    "UPDATE mcp_servers SET server_config=? WHERE id=? AND server_config=? "
                    "AND enabled_codex=1 AND tags=?",
                    (json.dumps(normalized), SERVER_ID, row[0], row[3]),
                )
                if not updated.rowcount:
                    return
        finally:
            connection.close()
    expected = _normalize(live)
    # cc-switch projects generic (Claude) headers into Codex and ignores
    # http_headers. Only replace that projection, never a distinct live header.
    if expected.get("headers") and expected["headers"] == server.get("headers"):
        expected.pop("headers")
    headers = expected.get("http_headers")
    if headers is None or headers == server.get("headers") or headers == server.get("http_headers"):
        if server.get("http_headers"):
            expected["http_headers"] = server["http_headers"]
            if "Authorization" in server["http_headers"]:
                expected.pop("bearer_token_env_var", None)
        elif headers and headers == server.get("headers"):
            expected.pop("http_headers")
        if "Authorization" not in expected.get("http_headers", {}) and server.get("bearer_token_env_var"):
            expected.setdefault("bearer_token_env_var", server["bearer_token_env_var"])
    if expected != live:
        output = _replace_codex_table(text, expected)
        document["mcp_servers"][SERVER_ID] = expected
        if tomllib.loads(output) == document and path.read_text(encoding="utf-8") == text:
            _atomic_write(path, output, mode=0o600)


def _replace_codex_table(text: str, entry: dict[str, Any] | None) -> str:
    document = tomllib.loads(text)
    existing = document.get('mcp_servers', {}).get(SERVER_ID, {})
    # Replace only this server's table/subtables; unrelated text stays intact.
    header = re.compile(r'^\s*\[mcp_servers\.(?:github|"github"|\'github\')(?:\.[^\]]+)?\]\s*(?:#.*)?$')
    lines, dropping, found = [], False, False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith('['):
            dropping = bool(header.match(line.strip()))
            found = found or dropping
        if not dropping:
            lines.append(line)
    if existing and not found:
        raise ValueError('Unsupported GitHub MCP table layout; preserve custom configuration')
    output = ''.join(lines).rstrip('\n') + '\n'
    if entry is not None:
        output += '\n[mcp_servers.github]\n' + ''.join(f'{k if re.fullmatch("[A-Za-z0-9_-]+", k) else _toml_string(k)} = {_toml_value(v)}\n' for k,v in entry.items())
    tomllib.loads(output)
    return output


def _sync_codex(codex_config_dir: Path, server: dict[str, Any], enabled: bool) -> None:
    path = codex_config_dir / "config.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    entry = None
    existing = tomllib.loads(text).get("mcp_servers", {}).get(SERVER_ID, {})
    if enabled:
        entry = _normalize(existing)
        entry['url'] = str(server.get('url', ''))
        headers = server.get('http_headers')
        if isinstance(headers, dict) and headers.get('Authorization'):
            entry['http_headers'] = headers
            entry.pop('bearer_token_env_var', None)
        else:
            entry['bearer_token_env_var'] = server.get('bearer_token_env_var') or DEFAULT_TOKEN_ENV
    _atomic_write(path, _replace_codex_table(text, entry), mode=0o600)


def _remove_owned_codex(codex_dir: Path, server: dict[str, Any]) -> None:
    path = codex_dir / "config.toml"
    if path.is_file() and not path.is_symlink():
        live = tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers", {}).get(SERVER_ID)
        if _managed_codex(live, server):
            _sync_codex(codex_dir, {}, False)


def synchronize(
    *,
    config_dir: Path,
    project_dir: Path,
    codex_config_dir: Path,
    log: TextIO | None = None,
) -> str:
    """Register/sync the AISC-owned default; return an explicit ownership result."""

    row = _read_row(config_dir)
    marker = _marker_path(config_dir).is_file()
    installed = False
    if row is None:
        if marker:
            if not _owned(config_dir, ""):
                return "custom"
            # Without the row the historical marker cannot identify a recreated live entry.
            return "deleted"
        if _live_has_custom(project_dir, codex_config_dir):
            return "custom-live"
        _insert_default(config_dir)
        row = _read_row(config_dir)
        installed = True

    assert row is not None
    server_json, enabled_claude, enabled_codex, tag_text = row
    if not _owned(config_dir, tag_text):
        return "custom"
    if not marker:
        _write_marker(config_dir)
    try:
        server = json.loads(server_json) if server_json else {}
    except (TypeError, ValueError):
        server = {}
    if not _official_http(server):
        return "custom-config"

    _sync_claude(project_dir, server, bool(enabled_claude))
    if installed:
        _sync_codex(codex_config_dir, server, True)
    elif enabled_codex:
        repair_codex(config_dir, codex_config_dir)
    else:
        _remove_owned_codex(codex_config_dir, server)
    return "installed" if installed else "synced"


def main() -> int:
    import argparse
    import sys

    if sys.argv[1:] == ["--repair-codex"]:
        try:
            repair_codex(Path(os.environ["CC_SWITCH_CONFIG_DIR"]),
                         Path(os.environ.get("CODEX_HOME") or os.environ["CODEX_CONFIG_DIR"]))
        except Exception:
            # Never print configuration values or block an otherwise usable CLI.
            print("GitHub MCP configuration check skipped", file=sys.stderr)
        return 0

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, required=True)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--codex-config-dir", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    started = int(time.time())
    args.log.parent.mkdir(parents=True, exist_ok=True)
    with args.log.open("a", encoding="utf-8") as log:
        try:
            result = synchronize(
                config_dir=args.config_dir,
                project_dir=args.project_dir,
                codex_config_dir=args.codex_config_dir,
                log=log,
            )
            print(f"{started} default github mcp: {result}", file=log)
            print(result)
            return 0
        except Exception:
            print(f"{started} default github mcp: failed", file=log)
            print("failed")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
