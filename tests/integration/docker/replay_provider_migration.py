"""Replay mixed legacy providers through real engines in a fresh offline container."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import replay_native_switch as replay


def scenario(agent, mode):
    replay.home = Path("/tmp/aisc-home")
    replay.install()
    (replay.cli / "cc-switch").replace(replay.cli / "cc-switch-real")
    (replay.cli / "cc-switch").symlink_to("/product/cc-switch-wrapper")
    models = replay.run("codex-real", "debug", "models", "--bundled").encode()
    replay.listen("official", 443, models, replay.tls_context())
    for name, port, key in (("A", 17701, "fixture-other"), ("B", 17702, "fixture-third-party")):
        replay.listen(name, port, models, check_auth=lambda headers, k=key: (
            headers.get("Authorization") == "Bearer " + k or headers.get("X-Api-Key") == k))
    (replay.home / ".claude/.claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True, "bypassPermissionsModeAccepted": True, "theme": "dark",
        "projects": {str(replay.workspace): {"hasTrustDialogAccepted": True}}}))
    replay.run("cc-switch", "-a", agent, "provider", "list")
    replay.run("cc-switch", "daemon", "start", "--detach")
    replay.run("cc-switch", "settings", "codex-history", "enable")
    replay.providers(agent)
    replay.switch(agent, "official")
    replay.fixture_login(agent)
    login = replay.home / (".codex/auth.json" if agent == "codex" else ".claude/.credentials.json")
    before = login.read_bytes(), login.stat().st_ino, login.stat().st_mtime_ns
    root = replay.home / ".cc-switch"
    db_path = root / "cc-switch.db"

    def op(operation, *flags, **payload):
        result = subprocess.run(["python3", "/product/aisc-cc-provider", operation, "--agent", agent, *flags],
                                input=json.dumps(payload), capture_output=True, text=True, timeout=30)
        assert not result.returncode, (operation, result.returncode)
        return json.loads(result.stdout)

    for pid in ("missing", "conflict", "disabled"):
        op("add", id=pid, name=pid, mode="custom", base_url="http://127.0.0.1:17703/v1",
           api_key="fixture-" + pid, model="legacy-" + pid)
    order = ["conflict", "pb", "missing", "pa", "disabled"]
    for pid in order:
        op("routing", action="eligibility", mode="routing", provider=pid,
           policy="disabled" if pid == "disabled" else "enabled", has_open_tabs=False)
    op("routing", action="reorder", order=order, has_open_tabs=False)

    def settings(db, pid):
        return json.loads(db.execute("SELECT settings_config FROM providers WHERE id=? AND app_type=?",
                                     (pid, agent)).fetchone()[0])

    # Simulate an old workspace. A valid TOML and its untrusted transport
    # mirror disagree. Missing and conflicting rows must stay untouched.
    legacy = {}
    with sqlite3.connect(db_path) as db:
        for pid in order:
            row = settings(db, pid)
            if agent == "codex":
                if pid in ("conflict", "missing"):
                    row["config"] = "\n".join(line for line in row["config"].splitlines()
                                              if not line.startswith("api_key"))
                    row["auth"] = {} if pid == "missing" else {"OPENAI_API_KEY": "fixture-other"}
                if pid == "pb":
                    row["auth"]["OPENAI_API_KEY"] = "fixture-other"
            elif pid == "missing":
                row["env"].pop("ANTHROPIC_AUTH_TOKEN")
            elif pid == "conflict":
                row["env"]["ANTHROPIC_API_KEY"] = "fixture-other"
            legacy[pid] = row
            db.execute("UPDATE providers SET settings_config=? WHERE id=? AND app_type=?",
                       (json.dumps(row), pid, agent))

    def verify():
        assert before == (login.read_bytes(), login.stat().st_ino, login.stat().st_mtime_ns)
        rows = {p["id"]: p for p in op("list", "--reveal-id", "conflict")["providers"]}
        assert all("api_key" not in p for p in rows.values())
        assert {pid for pid in order if rows[pid]["has_api_key"]} == {"pa", "pb", "disabled"}
        assert rows["pb"]["is_current"] and rows["pb"]["model"] == "demo-model"
        route = op("routing")["routing"]
        assert route["mode"] == mode and not route["sync_pending"]
        candidates = [p for p in route["providers"] if not p["official"]]
        assert [p["id"] for p in candidates] == ["pb", "pa", "disabled"]
        assert [p["policy"] for p in candidates] == ["enabled", "enabled", "disabled"]
        if mode == "routing":
            assert [p["id"] for p in candidates if p["queue_enabled"]] == ["pb", "pa"]
        with sqlite3.connect(db_path) as db:
            for pid in order:
                expected = legacy[pid]
                if agent == "codex" and pid == "pb":
                    expected = {**expected, "auth": {"OPENAI_API_KEY": "fixture-third-party"}}
                assert settings(db, pid) == expected, ("changed", pid)

    # A workspace that stopped on an unsafe row must not open an engine
    # against the stale worker, even if a native login remains available.
    with sqlite3.connect(db_path) as db:
        db.execute("UPDATE providers SET is_current=(id='conflict') WHERE app_type=?", (agent,))
    blocked = subprocess.run([agent, "--version"], text=True, capture_output=True, timeout=15)
    assert blocked.returncode and "conflict" in blocked.stderr and "API key" in blocked.stderr
    assert "fixture-" not in blocked.stderr
    with sqlite3.connect(db_path) as db:
        db.execute("UPDATE providers SET is_current=(id=?) WHERE app_type=?", (agent + "-official", agent))
    if mode == "direct":
        replay.switch(agent, "pb")
    else:
        op("routing", action="mode", mode="routing", has_open_tabs=False)
    verify()
    if agent == "codex":
        live = replay.home / ".codex/config.toml"
        original = live.read_text()
        count = len(replay.hits)
        for changed in (None, 'model_provider="openai"', original.replace("15702", "17701")):
            if changed is None:
                live.unlink()
            else:
                live.write_text(changed)
            try:
                result = subprocess.run(["codex", "exec", "--skip-git-repo-check", "blocked"],
                                        text=True, capture_output=True, timeout=25)
                assert result.returncode and "verify" in result.stderr and len(replay.hits) == count, (
                    "unexpected launch", result.returncode, len(replay.hits) - count)
            finally:
                live.write_text(original)
        verify()
    sid = replay.turn(agent, "B", managed=mode == "direct")
    verify()
    replay.run("cc-switch", "daemon", "stop")
    for directory in Path("/dev/shm").glob("aisc-codex-*"):
        directory.rename(directory.with_name("retired-" + directory.name))
    replay.run("cc-switch", "daemon", "start", "--detach")
    replay.run("python3", "/product/lib/cc_switch_preset_providers.py", "--config-dir", root,
               "--log", replay.root / "reconcile.log", "--reconcile", "--defer-routes")
    replay.run("cc-switch", "settings", "codex-history", "enable")
    op("restore-ports")
    verify()
    if agent == "codex":
        record, = (replay.home / ".codex/sessions").rglob(f"rollout-*-{sid}.jsonl")
        assert "Answer B" in record.read_text()
    replay.turn(agent, "B", sid, "B", managed=mode == "direct",
                prompt="Follow up in the original tab")
    verify()
    print("PASS", agent, mode, "B requests", len(replay.hits), "wrong", len(replay.auth_errors))


if __name__ == "__main__":
    scenario(*sys.argv[1:])
