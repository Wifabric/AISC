"""Upgrade through the adapter's public settings and startup boundaries."""
from contextlib import closing
import json
import sqlite3
import tomllib
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_cc_switch_provider_adapter import create_db, seed_provider

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container/lib"))
import model_routes as routes
import cc_switch_preset_providers as presets
import io


def test_new_workspace_starts_direct_for_both_engines(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    for agent in ("claude", "codex"):
        assert routes.control(agent, {})["mode"] == "direct"
        assert routes.policy(agent) == "direct"
        with pytest.raises(routes.RouteError):
            routes.control(agent, {"action": "mode", "mode": "aggregate"})


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_empty_route_returns_to_official_without_relogin(tmp_path, monkeypatch, agent):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_CONFIG_DIR", str(tmp_path))
    assert routes.control(agent, {})["mode"] == "direct"
    create_db(tmp_path)
    seed_provider(tmp_path, agent + "-official", {}, agent=agent, is_current=True)
    login = tmp_path / ("auth.json" if agent == "codex" else ".credentials.json")
    login.write_text('{"tokens":{"access_token":"fixture"}}')
    api = routes.adapter()["sync_native_queue"].__globals__
    monkeypatch.setitem(api, "_cli", lambda *args, **kw: None)
    monkeypatch.setitem(api, "native_proxy_state", lambda name: (api["NATIVE_PORTS"][name], False, False))
    monkeypatch.setitem(api, "run_cli", lambda *args: subprocess.CompletedProcess([], 0, "Failover queue is empty."))

    def endpoint():
        if agent == "claude":
            return json.loads((tmp_path / "settings.json").read_text())["env"].get("ANTHROPIC_BASE_URL")
        config = tomllib.loads((tmp_path / "config.toml").read_text())
        return config["model_providers"].get(config.get("model_provider"), {}).get("base_url")

    routes.control(agent, {"action": "mode", "mode": "routing"})
    assert endpoint().startswith("http://127.0.0.1:")
    routes.control(agent, {"action": "mode", "mode": "direct"})
    assert not endpoint()
    if agent == "claude":
        assert "ANTHROPIC_AUTH_TOKEN" not in json.loads((tmp_path / "settings.json").read_text())["env"]
    assert login.read_text() == '{"tokens":{"access_token":"fixture"}}'


@pytest.fixture
def native(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    log = []
    monkeypatch.setitem(routes.adapter(), "sync_native_queue", lambda agent, ids, **kw: log.append((agent, ids)))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    return log


def seed(root, agent, pid, current=False, **meta):
    config = ('model_provider = "api"\n[model_providers.api]\n'
              'base_url = "https://example.invalid"\napi_key = "fixture"\n')
    seed_provider(root, pid, {"ANTHROPIC_BASE_URL": "https://example.invalid",
                              "ANTHROPIC_AUTH_TOKEN": "fixture"}, agent=agent,
                  settings={"config": config} if agent == "codex" else None,
                  is_current=current, meta=meta)


@pytest.mark.parametrize("agent,other", [("claude", "codex"), ("codex", "claude")])
@pytest.mark.parametrize("other_mode", ["routing", "direct"])
def test_upgrade_only_active_legacy_pool(tmp_path, native, agent, other, other_mode):
    create_db(tmp_path)
    for engine in (agent, other):
        seed(tmp_path, engine, "A", current=True, aiscRoutingPolicy="disabled")
        seed(tmp_path, engine, "B", aiscRoutingPolicy="enabled")
        seed(tmp_path, engine, "C", aiscAggregatePolicy="enabled")
    with routes.state() as db:
        db.execute("INSERT INTO mode VALUES(?, 'aggregate')", (agent,))
        db.execute("INSERT INTO provider_order VALUES(?, 0, 'C')", (agent,))
        db.execute("INSERT INTO mode VALUES(?, ?)", (other, other_mode))
    assert routes.control(agent, {})["sync_pending"] and not native
    assert routes.control(agent, {})["retries_left"] == 3
    assert routes.restore_native_route(agent)
    settings = routes.control(agent, {})
    assert settings["mode"] == "routing"
    assert [p["id"] for p in settings["providers"] if p["enabled"]] == ["C", "A"]
    assert native == [(agent, ["C", "A"])]
    untouched = routes.control(other, {})
    assert untouched["mode"] == other_mode
    assert [p["id"] for p in untouched["providers"] if p["enabled"]] == (
        ["B"] if other_mode == "routing" else ["A"])
    assert len(native) == 1
    routes.control(agent, {"action": "reorder", "order": ["A", "B", "C"]})
    routes.control(agent, {"action": "eligibility", "provider": "C", "policy": "disabled"})
    assert routes.restore_native_route(agent)
    assert native[-2:] == [(agent, ["A"]), (agent, ["A"])]


@pytest.mark.parametrize("failover", [False, True])
def test_startup_with_only_old_provider_db(tmp_path, native, failover):
    create_db(tmp_path)
    for agent in ("claude", "codex"):
        seed(tmp_path, agent, "A", current=True, aiscAggregatePolicy="disabled")
        seed(tmp_path, agent, "B", aiscRoutingPolicy="enabled")
        seed_provider(tmp_path, agent+"-official", {}, agent=agent,
                      meta={"aiscAggregatePolicy": "enabled"})
    with closing(sqlite3.connect(tmp_path / "cc-switch.db")) as db, db:
        db.execute("UPDATE providers SET in_failover_queue=1 WHERE id='B'")
        db.execute("INSERT INTO proxy_config VALUES('claude',?)", (failover,))
    assert routes.restore_native_route("claude")
    assert routes.restore_native_route("codex")
    assert native == [("claude", ["B"] if failover else []), ("codex", [])]
    assert routes.restore_native_route("codex")
    assert native[-1] == ("codex", [])
    assert not any(row["enabled"] for row in routes.control("codex", {})["providers"])


def test_pending_upgrade_retries_the_frozen_membership(tmp_path, native, monkeypatch):
    create_db(tmp_path)
    seed(tmp_path, "claude", "A", current=True)
    seed(tmp_path, "claude", "B")

    def fail(agent, ids, **kw):
        assert ids == ["A"]
        with closing(sqlite3.connect(tmp_path / "cc-switch.db")) as db, db:
            db.execute("UPDATE providers SET is_current=(id='B')")
        raise OSError("daemon unavailable")

    with monkeypatch.context() as patch:
        patch.setitem(routes.adapter(), "sync_native_queue", fail)
        with pytest.raises(OSError):
            routes.restore_native_route("claude")
    routes.control("claude", {})
    routes.control("claude", {})
    assert not native
    assert routes.restore_native_route("claude")
    assert native == [("claude", ["A"])]
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(other))
    assert routes.control("claude", {})["mode"] == "direct"


@pytest.mark.parametrize("action,expected", [
    ({"action": "eligibility", "provider": "A", "policy": "disabled"}, ["B"]),
    ({"action": "reorder", "order": ["B", "A"]}, ["B", "A"]),
])
def test_get_preserves_interrupted_queue_change_until_explicit_sync(tmp_path, native, monkeypatch, action, expected):
    create_db(tmp_path)
    seed(tmp_path, "claude", "A", current=True, aiscAggregatePolicy="enabled")
    seed(tmp_path, "claude", "B", aiscAggregatePolicy="enabled")
    assert routes.restore_native_route("claude")
    assert native == [("claude", ["A", "B"])]

    def fail(agent, ordered, **kw):
        assert ordered == expected
        raise OSError("daemon unavailable")

    with monkeypatch.context() as patch:
        patch.setitem(routes.adapter(), "sync_native_queue", fail)
        with pytest.raises(OSError):
            routes.control("claude", action)
        assert routes.control("claude", {})["sync_pending"]
    assert routes.control("claude", {})["sync_pending"]
    assert routes.restore_native_route("claude")
    result = routes.control("claude", {})
    assert not result.get("sync_pending")
    assert [p["id"] for p in result["providers"] if p["enabled"]] == expected
    routes.control("claude", {})
    assert native == [("claude", ["A", "B"]), ("claude", expected)]


@pytest.mark.parametrize("correction", [
    {"action": "eligibility", "provider": "B", "policy": "disabled"},
    {"action": "mode", "mode": "direct"},
])
def test_bad_candidate_can_be_disabled_or_bypassed(tmp_path, native, monkeypatch, correction):
    create_db(tmp_path)
    seed(tmp_path, "claude", "A", current=True)
    seed(tmp_path, "claude", "B")
    routes.control("claude", {})
    api = routes.adapter()
    monkeypatch.setitem(api, "op_switch", lambda agent, target: native.append((agent, target)))

    def sync(agent, ordered, **kw):
        if "B" in ordered:
            raise routes.RouteError("B rejected")
        native.append((agent, ordered))

    monkeypatch.setitem(api, "sync_native_queue", sync)
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "eligibility", "provider": "B", "policy": "enabled"})
    pending = routes.control("claude", {})
    assert pending["sync_pending"] and pending["mode"] == "routing"
    assert [p["id"] for p in pending["providers"] if p["enabled"]] == ["A", "B"]
    settings = routes.control("claude", correction)
    assert not settings.get("sync_pending")
    assert native[-1] == ("claude", "A" if settings["mode"] == "direct" else ["A"])
    assert routes.control("claude", {}) == settings


def test_native_moves_preserve_metadata_and_reordered_pool_after_restart(tmp_path, monkeypatch):
    """CLI 5.13 rewrites the moved rows, dropping unrecognized metadata."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    create_db(tmp_path)
    seed(tmp_path, "claude", "A", aiscAggregatePolicy="enabled", custom={"keep": 1})
    seed(tmp_path, "claude", "B", current=True, aiscAggregatePolicy="disabled")
    seed(tmp_path, "claude", "C", aiscAggregatePolicy="enabled")
    queue = ["A", "C"]

    def cli(args, **kw):
        if args[3] == "move":
            with closing(sqlite3.connect(tmp_path / "cc-switch.db")) as db, db:
                db.execute("UPDATE providers SET meta='{}' WHERE id IN ('A', 'C')")
            queue.reverse()

    def listed(args, *unused):
        return subprocess.CompletedProcess(args, 0, "".join(
            f"│ {i} ┆ {pid} ┆ test\n" for i, pid in enumerate(queue)))

    api = routes.adapter()["sync_native_queue"].__globals__
    monkeypatch.setitem(api, "_cli", cli)
    monkeypatch.setitem(api, "_cli_switch", lambda *args: None)
    monkeypatch.setitem(api, "run_cli", listed)
    monkeypatch.setitem(api, "_tcp_listening", lambda *args, **kwargs: True)
    monkeypatch.setitem(api, "native_proxy_state", lambda agent: (15701, True, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    assert routes.restore_native_route("claude")
    with monkeypatch.context() as patch:
        patch.setitem(api, "_cli", lambda *args, **kw: None)  # move silently ignored
        with pytest.raises(routes.RouteError, match="queue"):
            routes.control("claude", {"action": "reorder", "order": ["C", "B", "A"]})
    routes.control("claude", {})
    assert queue == ["A", "C"]
    assert routes.restore_native_route("claude")
    assert queue == ["C", "A"]
    rows = routes.control("claude", {})["providers"]
    assert [row["id"] for row in rows if row["enabled"]] == ["C", "A"]
    meta = {r["id"]: r["meta"] for r in api["read_snapshot"]("claude")}
    assert meta["A"]["custom"] == {"keep": 1}
    assert meta["B"]["aiscRoutingPolicy"] == "disabled"

def test_bounded_retries_apply_saved_order_without_read_resets(tmp_path, native, monkeypatch):
    create_db(tmp_path)
    for pid in "AB":
        seed(tmp_path, "claude", pid, aiscAggregatePolicy="enabled")

    def offline(agent, ordered, **kw):
        native.append(ordered)
        raise OSError("daemon unavailable Bearer private-fixture")

    with monkeypatch.context() as patch:
        patch.setitem(routes.adapter(), "sync_native_queue", offline)
        with pytest.raises(OSError):
            routes.control("claude", {"action": "reorder", "order": ["B", "A"]})
        for remaining in (3, 2, 1, 0, 0):
            status = routes.control("claude", {})
            assert "private-fixture" not in json.dumps(status)
            assert status["retries_left"] == remaining
            assert routes.control("claude", {"action": "auto_retry"})["sync_pending"]
        assert native == [["B", "A"]] * 4
    assert not routes.control("claude", {"action": "retry"})["sync_pending"]
    assert not routes.control("claude", {"action": "auto_retry"})["sync_pending"]
    assert native[4:] == [("claude", ["B", "A"])]


def test_waiting_retry_pauses_until_tabs_close(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    create_db(tmp_path)
    seed(tmp_path, "claude", "A", current=True)
    api = routes.adapter()
    checks = []

    def legacy(name):
        checks.append(name)
        return (15721, True, True)

    monkeypatch.setitem(api["sync_native_queue"].__globals__, "native_proxy_state", legacy)
    assert routes.control("claude", {"action": "retry"})["sync_state"] == "waiting_tabs"
    assert routes.control("claude", {"action": "auto_retry"})["sync_state"] == "waiting_tabs"
    assert checks == ["claude"]
    assert routes.control("claude", {"action": "retry", "has_open_tabs": True})["sync_pending"]
    assert checks == ["claude", "claude"]
    monkeypatch.setitem(api, "sync_native_queue", lambda *args, **kw: True)
    monkeypatch.setattr(routes, "check_entrypoint", lambda *args: None)
    assert not routes.control("claude", {"action": "resume", "has_open_tabs": False})["sync_pending"]


def test_patrol_protects_tabs_and_continues_after_one_engine_fails(tmp_path, native, monkeypatch):
    create_db(tmp_path)
    for name in ("claude", "codex"):
        seed(tmp_path, name, "A", current=True)
        routes.prepare_upgrade(name)

    def sync(agent, ordered, *, has_open_tabs):
        native.append((agent, has_open_tabs))
        if agent == "claude":
            raise OSError("daemon unavailable")
        return True

    monkeypatch.setitem(routes.adapter(), "sync_native_queue", sync)
    presets.reconcile_runtime_state(tmp_path, io.StringIO())
    assert native == [("claude", True), ("codex", True)]
    assert routes.control("claude", {})["retries_left"] == 3
    assert not routes.control("codex", {})["sync_pending"]


def test_cold_start_has_one_attempt_per_engine_and_three_retries(tmp_path, native, monkeypatch):
    create_db(tmp_path)
    for name in ("claude", "codex"):
        seed(tmp_path, name, "A", current=True)
        routes.prepare_upgrade(name)

    def sync(agent, ordered, *, has_open_tabs):
        native.append((agent, has_open_tabs))
        if agent == "claude":
            raise OSError("daemon unavailable")
        return True

    monkeypatch.setitem(routes.adapter(), "sync_native_queue", sync)
    presets.reconcile_runtime_state(tmp_path, io.StringIO(), defer_routes=True)
    assert routes.adapter()["main"](["restore-ports"]) != 0
    assert native == [("claude", False), ("codex", False)]
    assert not routes.control("codex", {})["sync_pending"]
    for left in (3, 2, 1, 0, 0):
        assert routes.control("claude", {})["retries_left"] == left
        routes.control("claude", {"action": "auto_retry", "has_open_tabs": False})
    assert native.count(("claude", False)) == 4


@pytest.mark.parametrize("message,detail", [
    ("Cannot verify claude failover queue", "Cannot verify claude failover queue"),
    ("Cannot verify empty claude failover queue", "Cannot verify empty claude failover queue"),
    ("claude provider switch failed (exit 19): Bearer secret", "claude provider switch failed (exit 19)"),
    ("Cannot verify claude CLI endpoint on port 15701", "Cannot verify claude CLI endpoint on port 15701"),
    ("Route sync incomplete", "Route sync incomplete"),
])
def test_failure_shows_safe_operation_without_stderr(tmp_path, native, monkeypatch, message, detail):
    create_db(tmp_path)
    seed(tmp_path, "claude", "A", current=True)

    def fail(*args, **kw):
        raise routes.RouteError(message + " /home/private")

    monkeypatch.setitem(routes.adapter(), "sync_native_queue", fail)
    status = routes.control("claude", {"action": "retry"})
    assert status["sync_detail"] == "cc-switch: " + detail
