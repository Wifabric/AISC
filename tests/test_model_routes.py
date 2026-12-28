"""Routing uses explicit model IDs, request-scoped choices and the native stream boundary."""
import json
import importlib.util
from pathlib import Path

import pytest

container = Path(__file__).resolve().parents[1] / "container"
spec = importlib.util.spec_from_file_location("routes", container / "lib/model_routes.py")
routes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(routes)


def test_invalid_default_cannot_reappear_as_official_in_routing():
    row = dict(id="default", name="default", settings={}, is_current=True, meta={}, invalid_settings=True)
    assert not routes.official_candidates("codex", snapshot=[row])


def test_codex_mirrored_or_subscription_credentials_cannot_enter_queue(monkeypatch):
    settings = {"auth": {"OPENAI_API_KEY": "other-row"},
                "config": 'model = "m"\n[model_providers.api]\nbase_url = "https://example.invalid"\n'}
    row = dict(id="api", name="api", settings=settings, is_current=True, meta={})
    api = {**routes.adapter(), "read_snapshot": lambda agent: [row]}
    monkeypatch.setattr(routes, "adapter", lambda: api)
    assert routes.catalog("codex") == ({}, True)
    settings["config"] += 'api_key = "own-key"\n'
    providers, _ = routes.catalog("codex")
    assert providers["api"][0]["api_key"] == "own-key"
    settings["auth"]["tokens"] = {"access_token": "native-only"}
    assert not routes.catalog("codex")[0]


def test_factory_command_migration_only_removes_unmodified_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CC_SWITCH_CONFIG_DIR", raising=False)
    command = tmp_path / "commands" / "models.md"
    command.parent.mkdir()
    factory = (
        '---\n'
        'description: 列出聚合候选池所有启用供应商的模型去重并集（不标注来源）\n'
        'allowed-tools: Bash(aisc-model-list:*)\n'
        'argument-hint: [可选：要切换到的模型名]\n'
        '---\n'
        '聚合模式模型并集（所有启用供应商去重、不标注来源）：\n'
        '\n'
        '!`aisc-model-list`\n'
        '\n'
        '把上面的输出整理成简洁的模型列表呈现给用户，**不要标注模型来自哪个供应商**（同名已去重）。若用户提供了模型名 `$ARGUMENTS`，提示其用 `/model <模型名>` 切换；后续请求会经既有聚合派发（`_aggregate`）交给提供该模型的供应商，同名时按供应商排序第 1 优先。\n'
    )
    command.write_text(factory + "user edits", encoding="utf-8")
    routes.refresh_claude_picker()
    assert command.read_text(encoding="utf-8") == factory + "user edits"
    command.write_bytes(factory.encode())
    routes.refresh_claude_picker()
    assert not command.exists()
    routes.refresh_claude_picker()


def _fake_adapter(rows):
    """Observe mode-policy writes without touching the real cc-switch DB.

    `catalog` is monkeypatched, so translate the persisted meta keys back to
    the view keys the real catalog exposes."""
    keys = {"aiscRoutingPolicy": "routing_policy"}

    def merge(_agent, pid, extra):
        rows[pid][0].update({keys.get(k, k): v for k, v in extra.items()})
    return {"_db_merge_meta": merge, "read_snapshot": lambda agent: [],
            "op_switch": lambda agent, pid: None,
            "sync_native_queue": lambda agent, ordered, **kw: None}


def test_legacy_writes_are_rejected_without_changing_routing(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A"), ["m"])
            for pid in ["A", "B", "C"]}
    monkeypatch.setattr(routes, "catalog", lambda agent, **kw: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))
    for action in ("pending", "decide", "save"):
        with pytest.raises(routes.RouteError, match="Unknown routing operation"):
            routes.control("claude", {"action": action, "model": "m", "mode": "routing",
                                      "targets": ["A"]})
    assert "rules" not in routes.control("claude", {})
    routes.control("claude", {"action": "mode", "mode": "routing"})
    # Multi-select: B and C both join the routing pool independently.
    for pid in ("B", "C"):
        routes.control("claude", {"action": "eligibility", "mode": "routing",
                                  "provider": pid, "policy": "enabled"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]} == {
        "A": True, "B": True, "C": True}
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "mode", "mode": "aggregate"})
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "eligibility", "mode": "aggregate",
                                  "provider": "C", "policy": "disabled"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]} == {
        "A": True, "B": True, "C": True}


def test_official_subscription_is_displayed_but_direct_only(tmp_path, monkeypatch):
    """Official subscription credentials never enter the native routing queue."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    official = {
        "id": "claude-official", "name": "Claude Official", "category": "official",
        "queued": False, "is_current": True, "sort_index": 0,
        "settings": {"env": {"ANTHROPIC_MODEL": "official-model",
                             "ANTHROPIC_AUTH_TOKEN": "subscription-secret"}},
        "meta": {}, "notes": "", "website_url": "", "icon": "anthropic", "icon_color": "",
    }
    third = {
        "id": "third", "name": "Third", "category": "", "queued": False,
        "is_current": False, "sort_index": 1,
        "settings": {"env": {"ANTHROPIC_BASE_URL": "https://third.example",
                             "ANTHROPIC_MODEL": "m", "ANTHROPIC_AUTH_TOKEN": "k"}},
        "meta": {}, "notes": "", "website_url": "", "icon": "", "icon_color": "",
    }
    merged = []
    api = {**routes.adapter(),
           "read_snapshot": lambda agent: [official, third] if agent == "claude" else [],
           "op_switch": lambda agent, pid: None,
           "_db_merge_meta": lambda agent, pid, extra: merged.append((pid, extra))}
    monkeypatch.setattr(routes, "adapter", lambda: api)
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)

    settings = routes.control("claude", {"action": "get"})
    by_id = {p["id"]: p for p in settings["providers"]}
    assert "claude-official" in by_id
    assert by_id["claude-official"]["models"] == ["official-model"]
    assert by_id["claude-official"]["official"] is True
    assert settings["mode"] == "direct"
    assert by_id["claude-official"]["enabled"] is True
    official_view = routes.official_candidates("claude")["claude-official"][0]
    assert not routes.eligible(official_view, "routing")
    assert not routes.eligible(official_view, "aggregate")
    # Credentials stay cc-switch-hosted and secret-free on the scheduling view.
    assert "api_key" not in official_view
    assert "subscription-secret" not in json.dumps(official_view)

    # Neither the eligibility toggle nor a routing rule may admit official.
    for pool in ("routing", "aggregate"):
        with pytest.raises(routes.RouteError):
            routes.control("claude", {"action": "eligibility", "mode": pool,
                                      "provider": "claude-official", "policy": "enabled"})
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "save", "mode": "routing",
                                  "model": "official-model", "targets": ["claude-official"]})
    assert not merged

    # Direct mode still selects the official row.
    routes.control("claude", {"action": "mode", "mode": "direct"})
    by_id = {p["id"]: p for p in routes.control("claude", {})["providers"]}
    assert by_id["claude-official"]["enabled"] is True
    assert by_id["claude-official"]["current"] is True

    # Subscription credentials never enter the routing catalog.
    assert "claude-official" not in routes.catalog("claude")[0]


def test_disabled_policy_stops_the_current_provider_from_the_pool(tmp_path, monkeypatch):
    """误3: 停用 = 移出候选, even for the cc-switch current row.

    `eligible()` used to OR in `is_current` unconditionally, so the current
    Provider could never leave the routing candidate pool."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "cur"), ["m"])
            for pid in ["cur", "other"]}
    monkeypatch.setattr(routes, "catalog", lambda agent, **kw: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))

    # The current row is eligible by default.
    routes.control("claude", {"action": "mode", "mode": "routing"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]}["cur"] is True

    # Disabling it removes it from the pool despite `is_current`.
    routes.control("claude", {"action": "eligibility", "mode": "routing",
                              "provider": "cur", "policy": "disabled"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]}["cur"] is False

    # Direct mode is unaffected: the same row is still the single current.
    routes.pin_direct("claude")
    direct = {p["id"]: p for p in routes.control("claude", {})["providers"]}
    assert direct["cur"]["current"] is True
    assert direct["cur"]["enabled"] is True


def _ordered_rows(tmp_path, monkeypatch):
    """Three third-party rows, all routing eligible for model `m`."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A",
                       routing_policy="enabled"), ["m"])
            for pid in ["A", "B", "C"]}
    monkeypatch.setattr(routes, "catalog", lambda agent, **kw: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))
    return rows


def test_reorder_persists_and_control_returns_list_order(tmp_path, monkeypatch):
    _ordered_rows(tmp_path, monkeypatch)
    routes.control("claude", {"action": "reorder", "order": ["C", "A", "B"]})
    assert [p["id"] for p in routes.control("claude", {})["providers"]] == ["C", "A", "B"]
    # A fresh connection/read still sees the persisted order.
    assert [p["id"] for p in routes.control("claude", {"action": "get"})["providers"]] == ["C", "A", "B"]
    # Invalid members are rejected and leave the stored order intact.
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "reorder", "order": ["A", "A"]})
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "reorder", "order": ["Z"]})
    assert [p["id"] for p in routes.control("claude", {})["providers"]] == ["C", "A", "B"]


def test_routing_mode_needs_only_active_ordered_candidates(tmp_path, monkeypatch):
    _ordered_rows(tmp_path, monkeypatch)
    # No per-model `save` (empty rule table) — active + ordered candidates suffice.
    routes.control("claude", {"action": "mode", "mode": "routing"})
    settings = routes.control("claude", {})
    assert settings["mode"] == "routing"
    assert "rules" not in settings


def test_codex_switching_verifies_each_entrypoint_after_activation(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A",
                       routing_policy="enabled"), ["m"])
            for pid in ["A", "B"]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    order = []
    monkeypatch.setattr(routes, "adapter", lambda: {
        "read_snapshot": lambda agent: [],
        "op_switch": lambda agent, pid: None,
        "sync_native_queue": lambda agent, ordered, **kw: order.append(ordered),
    })
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: order.append(("check", agent)))

    routes.control("codex", {"action": "mode", "mode": "routing"})
    assert routes.control("codex", {})["mode"] == "routing"
    assert order == [["A", "B"], ("check", "codex"), ("check", "codex")]


def test_aggregate_mode_with_no_third_party_fails_fast(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: ({}, False))
    monkeypatch.setattr(routes, "catalog", lambda agent: ({}, False))
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "mode", "mode": "aggregate"})


def test_switching_with_official_current_activates_a_third_party(tmp_path, monkeypatch):
    """官方订阅为当前、但有已启用的第三方候选时，切 routing 应
    激活第一个可派发第三方（op_switch），而不是报
    「Activate a third-party provider」。"""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=False,
                       routing_policy="enabled"), ["m"])
            for pid in ["A", "B"]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, False))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, False))
    switched = []
    order = []
    monkeypatch.setattr(routes, "adapter", lambda: {
        "read_snapshot": lambda agent: [],
        "sync_native_queue": lambda agent, ordered, **kw: switched.append((agent, ordered[0])),
    })
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: order.append(f"check:{agent}"))

    routes.control("codex", {"action": "mode", "mode": "routing"})
    assert switched == [("codex", "A")]  # activated the first dispatchable
    assert routes.control("codex", {})["mode"] == "routing"
    assert order == ["check:codex", "check:codex"]


def test_switching_repoints_current_to_ordered_head(tmp_path, monkeypatch):
    """preview.6 #3: 已有 current（active=True）时切 routing，op_switch
    必须重指到 provider_order 的 seq-0（侧边栏排序1），而不是沿用旧 current、
    也不是 catalog 的 sort_index 序。"""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A",
                       routing_policy="enabled"), ["m"])
            for pid in ["A", "B", "C"]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    switched = []
    monkeypatch.setattr(routes, "adapter", lambda: {
        "read_snapshot": lambda agent: [],
        "sync_native_queue": lambda agent, ordered, **kw: switched.append((agent, ordered[0])),
    })
    # 侧边栏顺序 C 第一；catalog（sort_index）序和 current 都指向 A。
    routes.control("codex", {"action": "reorder", "order": ["C", "B", "A"]})
    assert not switched  # direct mode ignores routing order
    routes.control("codex", {"action": "mode", "mode": "routing"})
    # 落到 provider_order 头 C，而非 current A / catalog 头 A。
    assert switched == [("codex", "C")]


def _stateful_dispatch(monkeypatch, rows, current_id):
    """An adapter whose op_switch mutates the reported direct current."""
    current = {"id": current_id}
    switched = []

    def op_switch(agent, pid):
        current["id"] = pid
        switched.append(pid)

    def read_snapshot(agent):
        return [{"id": pid, "is_current": pid == current["id"]} for pid in rows]

    api = {
        "op_switch": op_switch,
        "sync_native_queue": lambda agent, ordered, **kw: op_switch(agent, ordered[0]),
        "read_snapshot": read_snapshot,
    }
    monkeypatch.setattr(routes, "adapter", lambda: api)
    return switched, api


def test_direct_selection_survives_routing_roundtrip(tmp_path, monkeypatch):
    """D-20 subitem 5: leaving direct saves its current row; returning to
    direct restores it instead of keeping the routing rank-1."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, routing_policy="enabled"), ["m"])
            for pid in ("A", "B")}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    switched, _api = _stateful_dispatch(monkeypatch, rows, "A")

    routes.control("claude", {"action": "mode", "mode": "direct"})
    routes.control("claude", {"action": "reorder", "order": ["B", "A"]})
    routes.control("claude", {"action": "mode", "mode": "routing"})
    assert switched[-1] == "B"  # rank-1 owns dispatch while routing
    routes.control("claude", {"action": "mode", "mode": "direct"})
    assert switched[-1] == "A"  # restored direct selection, not routing head


def _repoint_rows(tmp_path, monkeypatch, enabled):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid,
                       routing_policy="enabled" if pid in enabled else "disabled"), ["m"])
            for pid in ("A", "B", "C")}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    switched, api = _stateful_dispatch(monkeypatch, rows, "A")
    api["_db_merge_meta"] = lambda agent, pid, extra: rows[pid][0].update(
        routing_policy=extra["aiscRoutingPolicy"])
    return rows, switched


def test_enabling_rank_one_provider_repoints_active_dispatch(tmp_path, monkeypatch):
    """D-20 subitem 8: enabling the rank-1 provider makes the CLI use it."""
    rows, switched = _repoint_rows(tmp_path, monkeypatch, {"A"})
    routes.control("claude", {"action": "reorder", "order": ["C", "B", "A"]})
    routes.control("claude", {"action": "mode", "mode": "routing"})
    assert switched[-1] == "A"  # only A was dispatchable
    routes.control("claude", {"action": "eligibility", "mode": "routing",
                              "provider": "C", "policy": "enabled"})
    assert rows["C"][0]["routing_policy"] == "enabled"
    assert switched[-1] == "C"  # rank-1 enabled provider now owns dispatch


def test_reorder_in_active_mode_repoints_dispatch(tmp_path, monkeypatch):
    """D-20 subitem 8: rank 1 owns dispatch, so reordering the active pool
    moves cc-switch's current to the new head."""
    rows, switched = _repoint_rows(tmp_path, monkeypatch, {"A", "B", "C"})
    routes.control("claude", {"action": "mode", "mode": "routing"})
    assert switched[-1] == "A"
    routes.control("claude", {"action": "reorder", "order": ["C", "B", "A"]})
    assert switched[-1] == "C"


@pytest.mark.parametrize("user_action", ["keep", "edit", "remove", "append"])
def test_picker_survives_provider_rewrites(tmp_path, monkeypatch, user_action):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    original = {"options": [{"model": "personal"}]}
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"modelPicker": original, "model": "personal"}))
    rows = {"first": (dict(name="first", is_current=True), ["model-a"])}
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent, ordered: None)
    _, api = _stateful_dispatch(monkeypatch, rows, "first")
    # cc-switch replaces the settings document during a provider switch.
    api["op_switch"] = lambda agent, pid: path.write_text('{"env":{"existing":"keep"}}')
    monkeypatch.setattr(routes, "prepare_upgrade", lambda agent: False)
    applied = {"options": [{"model": "model-a"}]}
    with routes.state() as db:
        db.execute("CREATE TABLE picker(path TEXT PRIMARY KEY, original TEXT, applied TEXT)")
        db.execute("CREATE TABLE picker_default(path TEXT PRIMARY KEY, model TEXT)")
        db.execute("INSERT INTO picker VALUES(?,?,?)", (str(path), json.dumps(original), json.dumps(applied)))
        db.execute("INSERT INTO picker_default VALUES(?,?)", (str(path), "personal"))
    path.write_text(json.dumps({"modelPicker": applied}))
    expected = original
    settings = json.loads(path.read_text())
    settings["model"] = "model-a"
    path.write_text(json.dumps(settings))
    if user_action == "append":
        settings = json.loads(path.read_text())
        settings["modelPicker"]["options"].append({"model": "mine"})
        path.write_text(json.dumps(settings))
        routes.refresh_claude_picker()
        expected = {"options": [{"model": "personal"}, {"model": "mine"}]}
    if user_action == "remove":
        path.write_text("{}")
        expected = None
    if user_action == "edit":
        expected = {"options": [{"model": "mine"}]}
        path.write_text(json.dumps({"modelPicker": expected, "model": "mine"}))
    routes.control("claude", {"action": "mode", "mode": "direct"})
    result = json.loads(path.read_text())
    assert result.get("modelPicker") == expected
    assert result.get("model") == {"edit": "mine", "remove": None}.get(user_action, "personal")
    assert result["env"]["existing"] == "keep"


def test_native_picker_compatibility_pins():
    """Upgrade only after rerunning the native picker and dispatch smoke tests."""
    expected = {"CLAUDE_CODE_VERSION": "2.1.346", "CODEX_VERSION": "0.177.4", "CC_SWITCH_VERSION": "v5.13.0"}
    for source, prefix in ((container.parent / "config/versions.env", ""),
                           (container / "Dockerfile", "ARG ")):
        lines = source.read_text(encoding="utf-8").splitlines()
        for key, value in expected.items():
            pins = [line for line in lines if line.startswith(f"{prefix}{key}=")]
            assert pins == [f"{prefix}{key}={value}"], (
                f"{source}: revalidate native /model, dispatch and personal settings "
                "before accepting new pins (docs/agents/dev-test.md)"
            )


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_syncs_full_native_queue_without_filtering_models(tmp_path, monkeypatch, agent):
    rows = _ordered_rows(tmp_path, monkeypatch)
    rows["A"][1].clear()
    rows["B"][1][:] = ["custom"]
    rows["C"][0]["routing_policy"] = "disabled"
    queues = []
    api = _fake_adapter(rows)
    api["sync_native_queue"] = lambda agent, ordered, *, has_open_tabs=False: queues.append(ordered)
    api["op_switch"] = lambda *args: pytest.fail("legacy dispatch")
    monkeypatch.setattr(routes, "adapter", lambda: api)
    routes.control(agent, {"action": "mode", "mode": "routing"})
    routes.control(agent, {"action": "reorder", "order": ["C", "B", "A"]})
    disable = {"action": "eligibility", "mode": "routing", "policy": "disabled"}
    routes.control(agent, dict(disable, provider="B", has_open_tabs=True))
    with pytest.raises(routes.RouteError, match="last enabled") as blocked:
        routes.control(agent, dict(disable, provider="A", has_open_tabs=True))
    assert blocked.value.code == "AISC_ERR_CC_SWITCH_LAST_PROVIDER"
    current = routes.control(agent, {"action": "get"})
    assert not current["sync_pending"]
    assert [p["id"] for p in current["providers"] if p["enabled"]] == ["A"]
    empty = routes.control(agent, dict(disable, provider="A", has_open_tabs=False))
    assert empty["mode"] == "routing" and not any(p["enabled"] for p in empty["providers"])
    assert queues == [["A", "B"], ["B", "A"], ["A"], []]
