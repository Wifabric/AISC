"""Synthetic pre-upgrade data and assertions after each real project boot."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tomllib

from codex_startup import _open_codex
from test_default_github_mcp import DefaultGithubMcpTests

root = Path("/root/app")
cc = root / ".cc-switch"
home = root / ".codex"
case, phase = sys.argv[1:]
agents = ("claude", "codex")


def seed():
    cc.mkdir()
    os.environ.update(CC_SWITCH_CONFIG_DIR=str(cc), CODEX_HOME=str(home), CODEX_CONFIG_DIR=str(home))
    for pid in "ABC":
        subprocess.run(["cc-switch", "-a", "claude", "provider", "add", "--id", pid, "--name", pid,
                        "--base-url", "http://127.0.0.1:19333", "--api-key", "fixture-" + pid],
                       check=True, capture_output=True)
    with sqlite3.connect(cc / "cc-switch.db") as db:
        for pid in "abc":
            cfg = (f'model_provider = "{pid}"\n[model_providers.{pid}]\nname = "{pid}"\n'
                   f'base_url = "http://127.0.0.1:19333/v1"\napi_key = "fixture-{pid}"\nwire_api = "responses"\n')
            db.execute("INSERT INTO providers(id,app_type,name,settings_config,category) VALUES(?,?,?,?,?)",
                       (pid, "codex", pid, json.dumps({"config": cfg, "auth": {}}), "custom"))
        for pid, policy in zip("ABC", ("inherit", "disabled", "enabled")):
            meta = {"aiscAggregatePolicy": "disabled" if case == "empty" else policy,
                    "aiscRoutingPolicy": "enabled" if pid == "B" else "disabled"}
            db.execute("UPDATE providers SET meta=?, is_current=? WHERE id in (?,?)",
                       (json.dumps(meta), pid == "A", pid, pid.lower()))
    with sqlite3.connect(cc / "aisc-model-routes.db") as db:
        db.execute("CREATE TABLE mode(agent TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE provider_order(agent TEXT, seq INTEGER, pid TEXT, PRIMARY KEY(agent, pid))")
        for agent in agents:
            if case != "implicit":
                mode = "direct" if case == "single" and agent == "codex" else "aggregate"
                db.execute("INSERT INTO mode VALUES(?,?)", (agent, mode))
            order = "CBA" if agent == "claude" else "cba"
            db.executemany("INSERT INTO provider_order VALUES(?,?,?)",
                           [(agent, i, pid) for i, pid in enumerate(order)])
    if case == "single":
        home.mkdir(exist_ok=True)
        assert DefaultGithubMcpTests()._sync(cc, root, home) == "installed"
        with sqlite3.connect(cc / "cc-switch.db") as db:
            db.execute("DELETE FROM mcp_servers WHERE id='github'")
        (home / "config.toml").write_text('[mcp_servers.github]\ncommand=""\n'
                                          'url="https://api.githubcopilot.com/mcp/"\n'
                                          'bearer_token_env_var="GITHUB_PAT_TOKEN"\n')
        subprocess.run(["cc-switch", "proxy", "-a", "codex", "enable"], check=True)
        bad = subprocess.run(["codex-real", "mcp", "list"], capture_output=True)
        assert bad.returncode and b"url is not supported for stdio" in bad.stderr


def routing(agent, **action):
    return json.loads(subprocess.check_output(["aisc-cc-provider", "routing", "--agent", agent],
                                              input=json.dumps(action), text=True))["routing"]


def check():
    assert Path(os.environ["CC_SWITCH_CONFIG_DIR"]) == cc
    observed = {}
    with sqlite3.connect(cc / "aisc-model-routes.db") as db:
        modes = dict(db.execute("SELECT agent,value FROM mode"))
    for agent in agents:
        direct = case == "fresh" or (case == "single" and agent == "codex")
        assert modes[agent] == ("direct" if direct else "routing"), modes
        settings = routing(agent, action="get")
        assert settings["mode"] == modes[agent]
        observed[agent] = {"mode": modes[agent]}
        if direct:
            continue
        ids = [row["id"].upper() for row in settings["providers"] if row["enabled"]]
        assert ids == ([] if case == "empty" else list("CA" if phase == "first" else "AC")), ids
        observed[agent]["enabled"] = ids
        if ids and phase == "first":
            routing(agent, action="reorder", order=list("ABC" if agent == "claude" else "abc"))
    if case == "single":
        for attempt, entry in enumerate(("codex", "manual")):
            os.environ["AISC_AGENT"] = entry
            _open_codex(entry, attempt)
            assert "github" not in tomllib.loads((home / "config.toml").read_text()).get("mcp_servers", {})
        assert DefaultGithubMcpTests()._row(cc) is None
        observed["codex"]["welcome"] = ["codex", "manual"]
    print("EVIDENCE=" + json.dumps(observed))


if phase == "seed":
    seed()
else:
    check()
