"""Only run inside the isolated acceptance image, using synthetic configuration."""
import json
import os
import re
import sqlite3
import subprocess as sp
import time
import tomllib
from pathlib import Path

import pytest
from test_default_github_mcp import DEFAULT_MCP, DefaultGithubMcpTests


@pytest.mark.parametrize("agent", ["codex", "manual"])
def test_startup(agent, tmp_path, monkeypatch):
    fixture = DefaultGithubMcpTests()
    cc, project, home = fixture._layout(tmp_path)
    fixture._sync(cc, project, home)
    with sqlite3.connect(cc / "cc-switch.db") as db:
        db.execute("UPDATE mcp_servers SET server_config=? WHERE id='github'",
                   ('{"url":"https://api.githubcopilot.com/mcp/","bearer_token_env_var":"MOCK_GITHUB"}',))
    config = home / "config.toml"
    config.write_text('[mcp_servers.github]\ncommand=""\nargs=[]\nenv={}\ncwd="/"\n'
                      'url="https://api.githubcopilot.com/mcp/"\nbearer_token_env_var="MOCK_GITHUB"\n')
    for key, value in dict(CODEX_HOME=home, CODEX_CONFIG_DIR=home, CC_SWITCH_CONFIG_DIR=cc,
                           AISC_AGENT=agent, TERM="xterm-256color", NPM_CONFIG_PREFIX="/tmp/empty").items():
        monkeypatch.setenv(key, str(value))
    bad = sp.run(["codex-real", "mcp", "list"], capture_output=True, timeout=10)
    assert bad.returncode and b"url is not supported for stdio" in bad.stderr

    for attempt in range(2):
        if attempt:
            fixture._sync(cc, project, home)
            old = config.read_bytes()
            fixture._sync(cc, project, home)
            assert old == config.read_bytes()
        _open_codex(agent, attempt)
        github = tomllib.loads(config.read_text())["mcp_servers"]["github"]
        assert github == {"type": "http", "url": DEFAULT_MCP.OFFICIAL_URL,
                          "bearer_token_env_var": "MOCK_GITHUB"}


@pytest.mark.parametrize("agent", ["codex", "manual"])
def test_deleted_default_startup(agent, tmp_path, monkeypatch):
    cc, home = tmp_path / "cc-switch", tmp_path / "codex"
    home.mkdir()
    for key, value in dict(CODEX_HOME=home, CODEX_CONFIG_DIR=home, CC_SWITCH_CONFIG_DIR=cc,
                           AISC_AGENT=agent, TERM="xterm-256color", NPM_CONFIG_PREFIX="/tmp/empty").items():
        monkeypatch.setenv(key, str(value))
    proxy = ["cc-switch", "proxy", "-a", "codex"]
    sp.run([*proxy, "show"], check=True, capture_output=True, timeout=15)
    fixture = DefaultGithubMcpTests()
    assert fixture._sync(cc, tmp_path, home) == "installed"
    config = home / "config.toml"
    config.write_text('[mcp_servers.github]\ncommand=""\n'
                      'url="https://api.githubcopilot.com/mcp/"\nbearer_token_env_var="GITHUB_PAT_TOKEN"\n')
    with sqlite3.connect(cc / "cc-switch.db") as db:
        db.execute("DELETE FROM mcp_servers WHERE id='github'")
    sp.run([*proxy, "enable"], check=True, timeout=15)
    bad = sp.run(["codex-real", "mcp", "list"], capture_output=True, timeout=10)
    assert bad.returncode and b"url is not supported for stdio" in bad.stderr

    def backup():
        with sqlite3.connect(cc / "cc-switch.db") as db:
            return json.loads(db.execute(
                "SELECT original_config FROM proxy_live_backup WHERE app_type='codex'"
            ).fetchone()[0])["config"]

    assert "github" in tomllib.loads(backup())["mcp_servers"]
    _open_codex(agent, 0)
    before = (config.read_text(), backup())
    for text in before:
        assert "github" not in tomllib.loads(text).get("mcp_servers", {})
    for _ in range(2):
        assert fixture._sync(cc, tmp_path, home) == "deleted"
        assert before == (config.read_text(), backup())
    sp.run([*proxy, "disable"], check=True, timeout=15)
    assert "github" not in tomllib.loads(config.read_text()).get("mcp_servers", {})
    _open_codex(agent, 1)
    assert fixture._row(cc) is None
    assert "github" not in tomllib.loads(config.read_text()).get("mcp_servers", {})


def _open_codex(agent, attempt):
    command = "codex" if agent == "codex" else "bash --norc -c codex"
    tmux = ["tmux", "-L", f"{agent}{attempt}"]
    sp.run([*tmux, "new-session", "-d", "-x", "132", "-y", "38", command + "; sleep 3"], check=True)
    try:
        for _ in range(120):
            out = sp.check_output([*tmux, "capture-pane", "-p"], text=True).lower()
            assert "url is not supported for stdio" not in out
            if any(msg in out for msg in ("welcome to codex", "sign in with chatgpt",
                                           "openai codex", "sign in to codex")):
                break
            time.sleep(.1)
        else:
            pytest.fail("no Codex welcome screen")
    finally:
        sp.run([*tmux, "kill-server"])


@pytest.mark.parametrize("fault", ["lock", "copy"])
def test_fallback(fault, tmp_path, monkeypatch):
    import fcntl

    prefix = Path("/opt/aisc/toolchain/npm-global")
    monkeypatch.setenv("CODEX_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setenv("NPM_CONFIG_PREFIX", str(prefix))
    log = tmp_path / "aisc-startup.log"
    version = sp.check_output(["codex", "--version"], timeout=15)
    assert not log.exists()
    monkeypatch.setenv("AISC_CODEX_DIAGNOSTICS", "1")
    downloads = Path("/qa/container/downloads")
    scope = prefix / "lib/node_modules/@openai"
    for package, pattern in [("codex", "codex-0*.tgz"), ("codex-linux-x64", "codex-linux-x64-*.tgz")]:
        archive, = downloads.glob(pattern)
        dest = scope / package
        dest.mkdir(parents=True, exist_ok=True)
        sp.run(["tar", "xzf", archive, "-C", dest, "--strip-components=1"], check=True)
    (prefix / "bin").mkdir(parents=True, exist_ok=True)
    entry = scope / "codex/bin/codex.js"
    entry.chmod(0o755)
    (prefix / "bin/codex").symlink_to(entry)
    lock = Path("/run/aisc/codex-packages/install.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as handle, monkeypatch.context() as patch:
        if fault == "lock":
            fcntl.flock(handle, fcntl.LOCK_EX)
        else:
            fake = tmp_path / "cp"
            fake.write_text("#!/bin/sh\nexec sleep 130\n")
            fake.chmod(0o755)
            patch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
        patch.setenv("AISC_AGENT", "codex")
        assert sp.check_output(["codex", "--version"], timeout=155) == version
    for agent in ("manual", "codex"):
        monkeypatch.setenv("AISC_AGENT", agent)
        assert sp.check_output(["codex", "--version"], timeout=30) == version
    content = log.read_text()
    assert log.stat().st_size < 65536
    elapsed = int(re.search(rf"stage={fault} elapsed_ms=(\d+)", content)[1])
    assert 119000 <= elapsed < 130000
    status = 71 if fault == "lock" else 72
    assert f"stage=fallback-{fault} elapsed_ms=0 status={status}" in content
    assert re.findall(r"entry=(\w+) stage=exec-(\w+)", content) == [
        ("workbench", "factory"), ("manual", "update"), ("workbench", "update")]

    print("EVIDENCE=" + json.dumps({"elapsed_ms": elapsed, "fallback_status": status}))
