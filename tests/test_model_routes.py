"""Routing uses explicit model IDs, request-scoped choices and the native stream boundary."""
import http.client
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest


container = Path(__file__).resolve().parents[1] / "container"
loader = importlib.machinery.SourceFileLoader("routing_shim", str(container / "aisc-model-shim"))
spec = importlib.util.spec_from_loader(loader.name, loader)
shim = importlib.util.module_from_spec(spec)
loader.exec_module(shim)
routes = shim.model_routes


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: ({"name": pid, "routing_policy": "enabled"}, ["model-id"])
           for pid in ["A", "B", "stored-only"]}
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    # D-20: mode 动作现在总是 op_switch 重指活动供应商；夹具的 catalog 是
    # mock，真 adapter 查不到这些 provider id，这里把副作用一并 mock 掉。
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))
    for agent in ("claude", "codex"):
        assert not routes.routing(agent)
        routes.control(agent, {"action": "save", "model": "model-id", "mode": "routing", "targets": ["B", "A"]})
    return rows


def test_model_id_and_eligibility_are_rechecked(configured):
    # D-19: the chain is every routing-eligible provider that offers the model,
    # not the legacy per-model `rule` allowlist (saved here as ["B", "A"]).
    assert set(routes.candidates("claude", "model-id")[1]) == {"A", "B", "stored-only"}
    configured["A"][1].clear()
    assert set(routes.candidates("claude", "model-id")[1]) == {"B", "stored-only"}
    with pytest.raises(routes.RouteError):
        routes.candidates("claude", "display name")
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "save", "model": "model-id", "mode": "routing", "targets": ["A"]})
    routes.control("claude", {"action": "mode", "mode": "direct"})
    assert not routes.routing("claude")
    assert routes.routing("codex")
    # The legacy rule is still persisted for the settings payload.
    assert routes.control("claude", {})["rules"]["model-id"] == ["B", "A"]


def test_codex_mirrored_or_subscription_credentials_cannot_enter_worker(monkeypatch):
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


def test_pending_requests_are_one_shot_and_independent(configured):
    with ThreadPoolExecutor(2) as pool:
        def wait(agent):
            return routes.wait_for_decision(agent, "model-id", "B", "A", "", lambda: True, timeout=6)
        jobs = {agent: pool.submit(wait, agent) for agent in ("claude", "codex")}
        deadline = time.monotonic() + 4
        questions = []
        while time.monotonic() < deadline:
            questions = routes.control("claude", {"action": "pending"})["pending"]
            if len(questions) == 2:
                break
            time.sleep(.02)
        assert len(questions) == 2
        for q in questions:
            action = {"action": "decide", "id": q["id"], "decision": "confirm" if q["agent"] == "codex" else "cancel"}
            routes.control(q["agent"], action)
            with pytest.raises(routes.RouteError):
                routes.control(q["agent"], action)
        assert jobs["codex"].result() and not jobs["claude"].result()
        assert not routes.control("codex", {"action": "pending"})["pending"]
        assert routes.control("codex", {})["rules"]["model-id"] == ["B", "A"]


@pytest.mark.parametrize("start,failed,content", [
    ("message_start", "error", "content_block_delta"),
    ("response.created", "response.failed", "response.output_text.delta"),
])
def test_stream_setup_can_fail_before_content(start, failed, content):
    def frame(kind):
        event = {"type": kind}
        if kind == content:
            event["delta"] = {"text": "hello"} if kind == "content_block_delta" else "hello"
        return f'event: {kind}\ndata: {json.dumps(event)}\n\n'.encode()
    assert not shim.stream_prefix(io.BytesIO(frame(start) + frame(failed)))
    assert not shim.stream_prefix(io.BytesIO(frame(start)))
    stream = io.BytesIO(frame(start) + frame(content) + frame(failed))
    assert frame(content).strip() in shim.stream_prefix(stream)
    assert frame(failed) in stream.read()


def test_native_retry_identity_scopes_the_same_input_to_one_conversation():
    payload = {"model": "m", "messages": [{"role": "user", "content": "hi"}],
               "metadata": {"user_id": json.dumps({"session_id": "one"})}}
    key = shim.turn_identity("claude", {}, "/v1/messages", payload)[1]
    assert key and key == shim.turn_identity("claude", {}, "/v1/messages?beta=true", dict(payload, stream=False))[1]
    assert key != shim.turn_identity("claude", {"x-claude-code-session-id": "two"}, "/v1/messages", payload)[1]
    assert key != shim.turn_identity("claude", {}, "/v1/messages", dict(payload, messages=[]))[1]
    assert shim.turn_identity("codex", {}, "/v1/responses", {"model": "m"})[1] is None


def test_aggregate_default_and_enabled_catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    providers = {
        pid: (dict(id=pid, name=pid, is_current=pid == "current", **settings), ["m"])
        for pid, settings in [
            ("saved", {}), ("queue", {"queue_enabled": True}), ("current", {}),
            ("override", {"aggregate_policy": "enabled"}),
            ("disabled", {"aggregate_policy": "disabled", "queue_enabled": True}),
        ]
    }
    monkeypatch.setattr(routes, "catalog", lambda agent: (providers, True))
    assert routes.control("codex", {})["mode"] == "aggregate"
    # D-19: the user's card order is the fallback priority; `is_current` no
    # longer forces itself to the front. The mocked catalog's insertion order
    # (queue, current, override) is the default global order.
    assert list(routes.aggregate_providers("codex")) == ["queue", "current", "override"]
    routes.pin_direct("codex")
    assert routes.policy("codex")[0] == "direct"
    assert routes.policy("claude")[0] == "aggregate"


def test_aggregate_models_is_a_ordered_deduplicated_union(tmp_path, monkeypatch):
    """b23 / D-20 subitem 8: The native picker shows the aggregate pool's model union.

    No provider annotation, same-name models collapse to one entry, and the
    order follows the provider fallback order (the first provider that offers
    a name wins, matching `_aggregate`)."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    providers = {
        "first": (dict(id="first", name="first", aggregate_policy="enabled"),
                  ["shared", "only-first"]),
        "second": (dict(id="second", name="second", aggregate_policy="enabled"),
                   ["second-only", "shared"]),
        "disabled": (dict(id="disabled", name="disabled", aggregate_policy="disabled"),
                     ["hidden"]),
    }
    monkeypatch.setattr(routes, "catalog", lambda agent: (providers, True))
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(providers))
    assert routes.aggregate_models("claude") == ["shared", "only-first", "second-only"]
    # Reordering the providers reorders the union; the disabled pool never shows.
    routes.control("claude", {"action": "reorder", "order": ["second", "first"]})
    assert routes.aggregate_models("claude") == ["second-only", "shared", "only-first"]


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
    keys = {"aiscRoutingPolicy": "routing_policy",
            "aiscAggregatePolicy": "aggregate_policy"}

    def merge(_agent, pid, extra):
        rows[pid][0].update({keys.get(k, k): v for k, v in extra.items()})
    return {"_db_merge_meta": merge, "read_snapshot": lambda agent: [],
            "op_switch": lambda agent, pid: None,
            "_point_stub_at_shim": lambda agent: None}


def test_routing_and_aggregate_candidate_pools_are_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A"), ["m"])
            for pid in ["A", "B", "C"]}
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))
    routes.control("claude", {"action": "save", "model": "m", "mode": "routing",
                              "targets": ["A"]})
    routes.control("claude", {"action": "mode", "mode": "routing"})
    # Multi-select: B and C both join the routing pool independently.
    for pid in ("B", "C"):
        routes.control("claude", {"action": "eligibility", "mode": "routing",
                                  "provider": pid, "policy": "enabled"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]} == {
        "A": True, "B": True, "C": True}
    # The aggregate pool starts fresh (only the current provider). Enabling C
    # there must not disturb the routing pool.
    routes.control("claude", {"action": "mode", "mode": "aggregate"})
    routes.control("claude", {"action": "eligibility", "mode": "aggregate",
                              "provider": "C", "policy": "enabled"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]} == {
        "A": True, "B": False, "C": True}
    # Back to routing: B/C routing state survived the aggregate edits.
    routes.control("claude", {"action": "mode", "mode": "routing"})
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]} == {
        "A": True, "B": True, "C": True}


def test_routing_targets_must_be_enabled_instances(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {
        "lite": (dict(id="lite", name="DeepSeek", routing_policy="enabled"), ["m"]),
        "max": (dict(id="max", name="DeepSeek", routing_policy="enabled"), ["m"]),
    }
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))
    routes.control("claude", {"action": "eligibility", "mode": "routing",
                              "provider": "max", "policy": "disabled"})
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "save", "mode": "routing", "model": "m",
                                  "targets": ["max"]})
    routes.control("claude", {"action": "eligibility", "mode": "routing",
                              "provider": "max", "policy": "enabled"})
    # Same display name, distinct instances: the pool keys on the row id.
    routes.control("claude", {"action": "save", "mode": "routing", "model": "m",
                              "targets": ["max", "lite"]})
    assert set(routes.candidates("claude", "m")[1]) == {"lite", "max"}
    # Disabling an instance takes it out of the live routing pool at once.
    routes.control("claude", {"action": "eligibility", "mode": "routing",
                              "provider": "max", "policy": "disabled"})
    assert set(routes.candidates("claude", "m")[1]) == {"lite"}


def test_model_choice_requires_a_concrete_offered_model(configured):
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(routes.wait_for_decision, "codex", "m", "", "", "", lambda: True,
                          timeout=4, options=["x", "y"])
        deadline = time.monotonic() + 3
        while not (pending := routes.control("claude", {"action": "pending"})["pending"]):
            assert time.monotonic() < deadline
            time.sleep(.02)
        question, = pending
        assert question["options"] == ["x", "y"]
        answer = {"action": "decide", "id": question["id"], "decision": "confirm"}
        for invalid in [answer, {**answer, "model": "z"}]:
            with pytest.raises(routes.RouteError):
                routes.control("codex", invalid)
        with pytest.raises(routes.RouteError):
            routes.control("claude", {**answer, "model": "x"})
        routes.control("codex", {**answer, "model": "y"})
        assert job.result() == "y"
        with pytest.raises(routes.RouteError):
            routes.control("codex", {**answer, "model": "x"})


def test_invalidated_policy_cannot_resume_after_switching_back(configured):
    original = routes.policy("codex")
    routes.pin_direct("codex")
    routes.control("codex", {"action": "mode", "mode": "routing"})
    new = routes.policy("codex")
    assert new[0] == original[0] and new[1] > original[1]


@pytest.mark.parametrize("connected", [True, False])
def test_timed_out_or_disconnected_choice_cannot_be_approved(configured, connected):
    result = routes.wait_for_decision("codex", "m", "", "", "", lambda: connected,
                                      timeout=.02, options=["x"])
    assert not result
    assert not routes.control("codex", {"action": "pending"})["pending"]


def test_official_subscription_is_displayed_but_direct_only(tmp_path, monkeypatch):
    """D-4: official = direct-only.

    The official row still rides the UI candidate list (direct mode can select
    it), but `eligible()`/`save()`/`control()` hard-block it from routing and
    aggregate. Its subscription credentials stay OUT of the isolated
    third-party worker catalog (the B5 security boundary)."""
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
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)

    settings = routes.control("claude", {"action": "get"})
    by_id = {p["id"]: p for p in settings["providers"]}
    assert "claude-official" in by_id
    assert by_id["claude-official"]["models"] == ["official-model"]
    assert by_id["claude-official"]["official"] is True
    # The native current row is listed, but aggregate is not a home for it.
    assert by_id["claude-official"]["enabled"] is False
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

    # Subscription credentials never enter the isolated worker's catalog.
    assert "claude-official" not in routes.catalog("claude")[0]


def test_disabled_policy_stops_the_current_provider_from_the_pool(tmp_path, monkeypatch):
    """误3: 停用 = 移出候选, even for the cc-switch current row.

    `eligible()` used to OR in `is_current` unconditionally, so the current
    Provider could never leave the routing/aggregate candidate pool."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "cur"), ["m"])
            for pid in ["cur", "other"]}
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    monkeypatch.setattr(routes, "adapter", lambda: _fake_adapter(rows))

    # The current row is eligible by default.
    assert "cur" in routes.aggregate_providers("claude")
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]}["cur"] is True

    # Disabling it removes it from the pool despite `is_current`.
    routes.control("claude", {"action": "eligibility", "mode": "aggregate",
                              "provider": "cur", "policy": "disabled"})
    assert "cur" not in routes.aggregate_providers("claude")
    assert {p["id"]: p["enabled"] for p in routes.control("claude", {})["providers"]}["cur"] is False

    # Direct mode is unaffected: the same row is still the single current.
    routes.pin_direct("claude")
    direct = {p["id"]: p for p in routes.control("claude", {})["providers"]}
    assert direct["cur"]["current"] is True
    assert direct["cur"]["enabled"] is True


def _ordered_rows(tmp_path, monkeypatch):
    """Three third-party rows, all routing+aggregate eligible for model `m`."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A",
                       routing_policy="enabled", aggregate_policy="enabled"), ["m"])
            for pid in ["A", "B", "C"]}
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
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


def test_aggregate_providers_follow_user_order_not_current(tmp_path, monkeypatch):
    _ordered_rows(tmp_path, monkeypatch)
    assert list(routes.aggregate_providers("claude")) == ["A", "B", "C"]
    routes.control("claude", {"action": "reorder", "order": ["C", "B", "A"]})
    assert list(routes.aggregate_providers("claude")) == ["C", "B", "A"]


def test_routing_candidates_follow_global_order_not_per_model_rules(tmp_path, monkeypatch):
    rows = _ordered_rows(tmp_path, monkeypatch)
    # A per-model rule says B then A, but the fallback chain is the global order.
    routes.control("claude", {"action": "save", "mode": "routing", "model": "m",
                              "targets": ["B", "A"]})
    routes.control("claude", {"action": "reorder", "order": ["A", "C", "B"]})
    targets, providers = routes.candidates("claude", "m")
    assert targets == ["A", "C", "B"]
    assert list(providers) == ["A", "C", "B"]
    # A provider that does not offer the model is dropped from the chain.
    rows["C"][1].clear()
    assert routes.candidates("claude", "m")[0] == ["A", "B"]


def test_routing_mode_needs_only_active_ordered_candidates(tmp_path, monkeypatch):
    _ordered_rows(tmp_path, monkeypatch)
    # No per-model `save` (empty rule table) — active + ordered candidates suffice.
    routes.control("claude", {"action": "mode", "mode": "routing"})
    settings = routes.control("claude", {})
    assert settings["mode"] == "routing"
    assert settings["rules"] == {}


def test_switching_to_routing_or_aggregate_repoints_entrypoint_before_check(tmp_path, monkeypatch):
    """preview.5 手测：直连态切 routing/aggregate 必须先改指入口到 shim
    （_point_stub_at_shim）再 check_entrypoint，否则入口还停在 1570x 代理时
    直接报「Re-activate a third-party provider」。

    本 seam 用 mock：_point_stub_at_shim / check_entrypoint 是 adapter 副作用，
    这里只验证控制流顺序；真实 heal（改指入口）与真机派发由 HANDTEST 真机
    覆盖（CODING_STANDARDS「跨层测试不得 mock 被测 seam」的声明豁免）。"""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A",
                       routing_policy="enabled", aggregate_policy="enabled"), ["m"])
            for pid in ["A", "B"]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    order = []
    monkeypatch.setattr(routes, "adapter", lambda: {
        "op_switch": lambda agent, pid: None,  # D-20: mode 动作总是重指
        "_point_stub_at_shim": lambda agent: order.append(f"stub:{agent}"),
    })
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: order.append(f"check:{agent}"))

    routes.control("codex", {"action": "mode", "mode": "aggregate"})
    assert routes.control("codex", {})["mode"] == "aggregate"
    assert order == ["stub:codex", "check:codex"]  # heal BEFORE check

    routes.control("codex", {"action": "mode", "mode": "routing"})
    assert routes.control("codex", {})["mode"] == "routing"
    assert order == ["stub:codex", "check:codex", "stub:codex", "check:codex"]


def test_aggregate_mode_with_no_third_party_fails_fast(tmp_path, monkeypatch):
    """无任何第三方（官方当前、无已启用第三方）切 aggregate 必须即时失败，
    不能存下一个稍后在 aggregate_providers 才报错的 mode。"""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: ({}, False))
    monkeypatch.setattr(routes, "catalog", lambda agent: ({}, False))
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "mode", "mode": "aggregate"})


def test_switching_with_official_current_activates_a_third_party(tmp_path, monkeypatch):
    """官方订阅为当前、但有已启用的第三方候选时，切 routing/aggregate 应
    激活第一个可派发第三方（op_switch），而不是报
    「Activate a third-party provider」。"""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=False,
                       routing_policy="enabled", aggregate_policy="enabled"), ["m"])
            for pid in ["A", "B"]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, False))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, False))
    switched = []
    order = []
    monkeypatch.setattr(routes, "adapter", lambda: {
        "op_switch": lambda agent, pid: switched.append((agent, pid)),
        "_point_stub_at_shim": lambda agent: order.append(f"stub:{agent}"),
    })
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: order.append(f"check:{agent}"))

    routes.control("codex", {"action": "mode", "mode": "aggregate"})
    assert switched == [("codex", "A")]  # activated the first dispatchable
    assert routes.control("codex", {})["mode"] == "aggregate"
    assert order == ["stub:codex", "check:codex"]


def test_switching_repoints_current_to_ordered_head(tmp_path, monkeypatch):
    """preview.6 #3: 已有 current（active=True）时切 routing/aggregate，op_switch
    必须重指到 provider_order 的 seq-0（侧边栏排序1），而不是沿用旧 current、
    也不是 catalog 的 sort_index 序。"""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, is_current=pid == "A",
                       routing_policy="enabled", aggregate_policy="enabled"), ["m"])
            for pid in ["A", "B", "C"]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    switched = []
    monkeypatch.setattr(routes, "adapter", lambda: {
        "op_switch": lambda agent, pid: switched.append((agent, pid)),
        "_point_stub_at_shim": lambda agent: None,
    })
    # 侧边栏顺序 C 第一；catalog（sort_index）序和 current 都指向 A。
    routes.control("codex", {"action": "reorder", "order": ["C", "B", "A"]})
    # 默认模式即 aggregate：排序落盘后 rank-1 已经接管派发（子项 8）。
    assert switched[-1] == ("codex", "C")
    switched.clear()
    routes.control("codex", {"action": "mode", "mode": "aggregate"})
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
        "read_snapshot": read_snapshot,
        "_point_stub_at_shim": lambda agent: None,
    }
    monkeypatch.setattr(routes, "adapter", lambda: api)
    return switched, api


def test_direct_selection_survives_routing_roundtrip(tmp_path, monkeypatch):
    """D-20 subitem 5: leaving direct saves its current row; returning to
    direct restores it instead of keeping the routing/aggregate rank-1."""
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    rows = {pid: (dict(id=pid, name=pid, routing_policy="enabled",
                       aggregate_policy="enabled"), ["m"])
            for pid in ("A", "B")}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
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
                       routing_policy="enabled" if pid in enabled else "disabled",
                       aggregate_policy="disabled"), ["m"])
            for pid in ("A", "B", "C")}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    switched, api = _stateful_dispatch(monkeypatch, rows, "A")
    api["_db_merge_meta"] = lambda agent, pid, extra: rows[pid][0].update(
        {"routing_policy" if k == "aiscRoutingPolicy" else "aggregate_policy": v
         for k, v in extra.items()})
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


def test_claude_default_head_and_aggregate_picker(tmp_path, monkeypatch):
    monkeypatch.setenv("CC_SWITCH_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "settings.json"
    original = {"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:15721"},
                "modelPicker": {"options": [{"model": "personal"}]}, "theme": "dark"}
    path.write_text(json.dumps(original))
    rows = {pid: (dict(id=pid, name=pid, routing_policy="enabled",
                       aggregate_policy="enabled", is_current=pid == "blank"), models)
            for pid, models in [("a", ["alpha", "shared"]), ("blank", []),
                                ("b", ["beta", "shared"])]}
    monkeypatch.setattr(routes, "candidate_catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    switched, _ = _stateful_dispatch(monkeypatch, rows, "a")
    routes.control("claude", {"action": "mode", "mode": "routing"})
    routes.control("claude", {"action": "reorder", "order": ["blank", "b", "a"]})
    assert switched[-1] == "blank"
    assert routes.candidates("claude", "claude-sonnet-5")[0] == ["blank"]
    rows["b"][1].append("claude-sonnet-5")
    assert routes.candidates("claude", "claude-sonnet-5")[0] == ["blank", "b"]
    rows["b"][1].pop()
    assert routes.candidates("claude", "alpha")[0] == ["a"]
    with pytest.raises(routes.RouteError):
        routes.candidates("claude", "unrelated")
    routes.control("claude", {"action": "mode", "mode": "aggregate"})
    assert switched[-1] == "blank"

    def picker():
        options = json.loads(path.read_text())["modelPicker"]["options"]
        assert all(set(r) == {"model"} for r in options)
        return [r["model"] for r in options]

    assert picker() == ["beta", "shared", "alpha"]
    assert not json.loads(path.read_text())["modelPicker"]["replaceBuiltInOptions"]
    with pytest.raises(routes.RouteError):
        routes.candidates("claude", "claude-opus-999")
    rows["b"][0]["aggregate_policy"] = "disabled"
    routes.control("claude", {"action": "reorder", "order": ["blank", "a", "b"]})
    assert picker() == ["alpha", "shared"]
    rows["a"][1][:] = ["edited"]
    routes.refresh_claude_picker()
    assert picker() == ["edited"]
    routes.control("claude", {"action": "mode", "mode": "direct"})
    assert json.loads(path.read_text()) == original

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
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    _, api = _stateful_dispatch(monkeypatch, rows, "first")
    # cc-switch replaces the settings document during a provider switch.
    api["op_switch"] = lambda agent, pid: path.write_text('{"env":{"existing":"keep"}}')
    routes.control("claude", {"action": "mode", "mode": "aggregate"})
    assert json.loads(path.read_text())["modelPicker"]["options"] == [{"model": "model-a"}]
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


def test_claude_picker_compatibility_pins():
    """Upgrade only after rerunning the native picker and dispatch smoke tests."""
    expected = {"CLAUDE_CODE_VERSION": "2.1.346", "CC_SWITCH_VERSION": "v5.13.0"}
    for source, prefix in ((container.parent / "config/versions.env", ""),
                           (container / "Dockerfile", "ARG ")):
        lines = source.read_text(encoding="utf-8").splitlines()
        for key, value in expected.items():
            pins = [line for line in lines if line.startswith(f"{prefix}{key}=")]
            assert pins == [f"{prefix}{key}={value}"], (
                f"{source}: revalidate native /model, dispatch and personal settings "
                "before accepting new pins (docs/agents/dev-test.md)"
            )


@pytest.fixture
def failover_proxy(tmp_path, monkeypatch, request):
    """Exercise the real HTTP shim, isolating the catalog and cc-switch endpoints."""
    agent = getattr(request, "param", "codex")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    rows = _ordered_rows(tmp_path, monkeypatch)
    api = routes.adapter()
    api["AdapterError"] = RuntimeError
    monkeypatch.setattr(routes, "adapter", lambda: api)
    proxy = SimpleNamespace(rows=rows, seen=[], replies={})

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Capture only the production shim's diagnostic output.

        def do_POST(self):
            model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
            pid = self.server.pid
            proxy.seen.append((pid, model))
            status = proxy.replies.get(pid, 200)
            if callable(status):
                return status(self)
            if status == "disconnect":
                return
            stream = isinstance(status, bytes)
            self.send_response(200 if stream else status)
            if stream:
                self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(status if stream else pid.encode())

    with ExitStack() as stack:
        def serve(handler, pid=None):
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
            server.daemon_threads = False  # Finish post-response notification before scope teardown.
            server.pid = pid
            Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
            stack.callback(server.shutdown)
            return server.server_port

        ports = {pid: serve(Upstream, pid) for pid in rows}
        port = serve(type("Proxy", (shim.ShimHandler,), {"agent": agent}))

        def endpoint(agent, provider):
            pid = provider["id"]
            failure = proxy.replies.get(pid)
            if isinstance(failure, OSError):
                raise failure
            return nullcontext(shim.model_route_worker.Endpoint(ports[pid]))

        def start_request(session="", model="m"):
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            if agent == "claude":
                client.request("POST", "/v1/messages", json.dumps({"model": model, "messages": []}),
                               {"x-claude-code-session-id": session})
            else:
                client.request("POST", "/v1/responses" + getattr(proxy, "query", ""),
                               json.dumps({"model": model, "input": "hello"}),
                               {"session-id": session})
            return client

        def send(session="", model="m"):
            client = start_request(session, model)
            try:
                response = client.getresponse()
                return response.status, response.read()
            finally:
                client.close()

        proxy.worker = shim.model_route_worker.endpoint
        proxy.ports = ports
        monkeypatch.setattr(shim.model_route_worker, "endpoint", endpoint)
        proxy.url = f"http://127.0.0.1:{port}"
        proxy.request = start_request
        proxy.send = send
        yield proxy


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_inflight_reorder_preserves_fallback_and_refreshes_new_request(failover_proxy, mode, monkeypatch):
    proxy = failover_proxy
    proxy.rows["A"][0].update(routing_policy="inherit", aggregate_policy="inherit")

    def switch(agent, selected):
        for pid, (view, _) in proxy.rows.items():
            view["is_current"] = pid == selected

    routes.adapter()["op_switch"] = switch
    monkeypatch.setattr(routes, "catalog", lambda agent: (
        {pid: (view.copy(), models) for pid, (view, models) in proxy.rows.items()}, True))
    routes.control("codex", {"action": "mode", "mode": mode})
    started, release = Event(), Event()

    def hold(handler):
        started.set()
        release.wait(5)
        handler.send_response(503)
        handler.end_headers()

    proxy.replies["A"] = hold
    with ThreadPoolExecutor(1) as executor:
        old = executor.submit(proxy.send, "old-" + mode)
        try:
            assert started.wait(3)
            routes.control("codex", {"action": "reorder", "order": list("CBA")})
            assert proxy.send("new-" + mode) == (200, b"C")
            assert proxy.seen == [("A", "m"), ("C", "m")]
        finally:
            release.set()
        assert old.result() == (200, b"B")
    assert proxy.seen == [("A", "m"), ("C", "m"), ("B", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_inflight_reorder_during_output_keeps_stream(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    first = b'data: {"type":"response.output_text.delta","delta":"hello"}\n\n'
    done = b'data: {"type":"response.completed"}\n\n'
    release = Event()

    def stream(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        handler.wfile.write(first)
        release.wait(5)
        handler.wfile.write(done)

    proxy.replies["A"] = stream
    client = proxy.request()
    try:
        with client.getresponse() as response:
            assert response.read(len(first)) == first
            routes.control("codex", {"action": "reorder", "order": list("CBA")})
            assert proxy.send() == (200, b"C")
            release.set()
            assert response.read() == done
    finally:
        release.set()
        client.close()
    assert proxy.seen == [("A", "m"), ("C", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
@pytest.mark.parametrize("failover_proxy", ["claude"], indirect=True)
def test_claude_priority_refresh_in_same_session(failover_proxy, mode, monkeypatch):
    proxy = failover_proxy
    rows = proxy.rows
    native = "claude-opus-5"
    other = "routing" if mode == "aggregate" else "aggregate"
    rows["A"][0].update(routing_policy="inherit", aggregate_policy="inherit")
    rows["B"][0][other + "_policy"] = "inherit"
    rows["A"][1].clear()
    rows["B"][1][:] = [native, "custom"]
    rows["C"][1][:] = [native, "custom"]
    rows["C"][0].update(routing_policy="disabled", aggregate_policy="disabled")

    def switch(agent, selected):
        for pid, (view, _) in rows.items():
            view["is_current"] = pid == selected

    # Like cc-switch, each read returns a snapshot, not mutable live rows.
    routes.adapter()["op_switch"] = switch
    monkeypatch.setattr(routes, "catalog", lambda agent: (
        {pid: (view.copy(), models) for pid, (view, models) in rows.items()}, True))

    def check(change, expected, enabled):
        snapshot = routes.control("claude", change)
        cards = snapshot["providers"]
        assert [p["id"] for p in cards if p["enabled"]] == list(enabled)
        assert [p["id"] for p in cards if p["current"]] == [expected]
        assert proxy.send("same", native) == (200, expected.encode())

    check({"action": "mode", "mode": mode}, "A", "AB")
    assert proxy.send("same", "custom") == (200, b"B")
    check({"action": "reorder", "order": ["C", "B", "A"]}, "B", "BA")
    toggle = {"action": "eligibility", "provider": "B", "mode": mode}
    check({**toggle, "policy": "disabled"}, "A", "A")
    check({**toggle, "policy": "enabled"}, "B", "BA")
    check({"action": "mode", "mode": other}, "A", "A")
    assert proxy.seen == [("A", native), ("B", "custom"), ("B", native),
                          ("A", native), ("B", native), ("A", native)]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_failover_in_order_then_restart_at_preferred(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    for attempts in ("A", "AB", "ABC"):
        pid = attempts[-1]
        assert proxy.send() == (200, pid.encode())
        assert proxy.seen == [(p, "m") for p in attempts]
        proxy.seen.clear()
        proxy.replies[pid] = 503
    status, data = proxy.send()
    assert status == 400 and b"provider" in data
    assert proxy.seen == [("A", "m"), ("B", "m"), ("C", "m")]
    proxy.seen.clear()
    proxy.replies.clear()
    assert proxy.send() == (200, b"A")
    assert proxy.seen == [("A", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_failover_rejects_bad_request_without_replay(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    proxy.replies["A"] = 400
    status, data = proxy.send()
    assert status == 400 and b"400" in data
    assert proxy.seen == [("A", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_failover_before_output_only(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    setup = b'data: {"type":"response.created"}\n\n'
    for failure in (401, 403, 429, 500, 599, b"", "disconnect", setup, setup + b'data: {"ty',
                    b'data: {"delta":1}\n\n', b'data: {"choices":[null]}\n\n', b'data: {"choices":[{"delta":true}]}\n\n',
                    b'data: {"type":"content_block_start","content_block":42}\n\n'):
        proxy.replies["A"] = failure
        assert proxy.send() == (200, b"B"), failure
        assert proxy.seen == [("A", "m"), ("B", "m")]
        proxy.seen.clear()
    proxy.replies.update(A=ConnectionRefusedError(), B=TimeoutError())
    assert proxy.send() == (200, b"C")
    assert proxy.seen == [("C", "m")]
    proxy.seen.clear()
    stream = setup + b'data: {"type":"response.output_text.delta","delta":"hello"}\n\n'
    proxy.replies["A"] = stream
    session = f"interrupted-{mode}"
    status, body = proxy.send(session)
    assert status == 200 and body.startswith(stream)
    assert b"event: error" in body and b"interrupted" in body
    status, body = proxy.send(session)
    assert status == 400 and b"interrupted" in body
    assert proxy.seen == [("A", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_truncated_retry_does_not_complete_or_notify(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})

    def truncated(handler):
        handler.send_response(200)
        handler.send_header("Content-Length", "12")
        handler.end_headers()
        handler.wfile.write(b"{")

    proxy.replies.update(A=503, B=truncated)
    with pytest.raises(http.client.IncompleteRead):
        proxy.send("truncated-" + mode)
    status, body = proxy.send("truncated-" + mode)
    assert status == 400 and b"interrupted" in body
    assert proxy.seen == [("A", "m"), ("B", "m")]
    assert not routes.control("claude", {"action": "pending"}).get("failover")


def test_client_disconnect_after_retry_output_does_not_notify(failover_proxy):
    proxy = failover_proxy
    release = Event()

    def hold(handler):
        handler.send_response(200)
        handler.end_headers()
        handler.wfile.write(b"x")
        release.wait(3)

    proxy.replies.update(A=503, B=hold)
    client = proxy.request("cancelled-output")
    try:
        with client.getresponse() as response:
            assert response.read(1) == b"x"
        client.close()
        time.sleep(.25)  # Let the disconnect monitor close its duplicate before upstream EOF.
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            status, body = proxy.send("cancelled-output")
            if b"already in progress" not in body:
                break
            time.sleep(.025)
        assert status == 400 and b"interrupted" in body
        assert not routes.control("claude", {"action": "pending"}).get("failover")
        assert proxy.seen == [("A", "m"), ("B", "m")]
    finally:
        release.set()
        client.close()


@pytest.mark.parametrize("failover_proxy", ["claude"], indirect=True)
@pytest.mark.parametrize("decision", ["cancel", "confirm"])
def test_aggregate_offers_native_defaults_only_after_user_choice(failover_proxy, decision):
    proxy = failover_proxy
    proxy.rows["B"][1].clear()
    proxy.rows["C"][0]["aggregate_policy"] = "disabled"
    proxy.rows["C"][1][:] = ["hidden"]
    proxy.replies.update(A=503)
    with ThreadPoolExecutor() as pool:
        response = pool.submit(proxy.send)
        deadline = time.monotonic() + 3
        pending = []
        while time.monotonic() < deadline and not response.done():
            pending = routes.control("claude", {"action": "pending"})["pending"]
            if pending:
                break
            time.sleep(.02)
        question, = pending
        assert "claude-opus-5" in question["options"]
        assert "hidden" not in question["options"] and "m" not in question["options"]
        assert proxy.seen == [("A", "m")]
        routes.control("claude", {"action": "decide", "decision": decision,
                                  "id": question["id"], "model": "claude-opus-5"})
        status, body = response.result()
    if decision == "cancel":
        assert status == 400 and b"cancelled" in body
        assert proxy.seen == [("A", "m")]
    else:
        assert (status, body) == (200, b"B")
        assert proxy.seen == [("A", "m"), ("B", "claude-opus-5")]


@pytest.mark.parametrize("decision", ["cancel", "confirm"])
def test_aggregate_failover_requires_a_choice_after_exhaustion(failover_proxy, decision):
    proxy = failover_proxy
    proxy.rows["C"][1][:] = ["other"]
    proxy.replies.update(A=503, B=429)
    with ThreadPoolExecutor() as pool:
        response = pool.submit(proxy.send)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            pending = routes.control("codex", {"action": "pending"})["pending"]
            if pending:
                break
            time.sleep(0.02)
        question, = pending
        assert question["options"] == ["other"]
        assert proxy.seen == [("A", "m"), ("B", "m")]
        routes.control("codex", {"action": "decide", "decision": decision,
                                 "id": question["id"], "model": "other"})
        status, body = response.result()
    assert not routes.control("claude", {"action": "pending"}).get("failover")
    if decision == "cancel":
        assert status == 400 and b"cancelled" in body
        assert proxy.seen == [("A", "m"), ("B", "m")]
    else:
        assert (status, body) == (200, b"C")
        assert proxy.seen == [("A", "m"), ("B", "m"), ("C", "other")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
@pytest.mark.parametrize("has_alternate", [False, True])
@pytest.mark.parametrize("reorder", [False, True])
def test_failover_client_disconnect_stops_native_retry(failover_proxy, mode, tmp_path, has_alternate, reorder):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    if not has_alternate:
        proxy.rows["B"][1][:] = ["other"]
        proxy.rows["C"][1][:] = ["other"]
    started, release = Event(), Event()

    def hold(handler):
        started.set()
        release.wait(3)
        handler.send_response(503)
        handler.end_headers()

    proxy.replies["A"] = hold
    session = str(tmp_path)
    client = proxy.request(session)
    assert started.wait(3)
    if reorder:
        routes.control("codex", {"action": "reorder", "order": list("CBA")})
    client.close()
    release.set()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        status, body = proxy.send(session)
        if b"already in progress" not in body:
            break
        time.sleep(0.02)
    assert status == 400 and b"disconnected" in body
    assert not routes.control("claude", {"action": "pending"}).get("failover")
    assert proxy.seen == [("A", "m")]


@pytest.mark.skipif(os.getenv("AISC_NATIVE_PICKER") != "1",
                    reason="Requires isolated Linux image with pinned Claude Code and tmux")
@pytest.mark.parametrize("failover_proxy", ["claude"], indirect=True)
def test_native_picker_dispatch(tmp_path, failover_proxy):
    proxy = failover_proxy
    proxy.rows["A"][1][:] = ["alpha", "shared"]
    proxy.rows["B"][1][:] = ["beta", "shared"]
    proxy.rows["C"][1][:] = ["hidden"]
    proxy.rows["C"][0]["aggregate_policy"] = "disabled"
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"modelPicker": {"options": [{"model": "personal"}]}}))
    routes.control("claude", {"action": "mode", "mode": "aggregate"})
    (tmp_path / ".claude.json").write_text(json.dumps({
        "theme": "dark", "hasCompletedOnboarding": True,
        "projects": {str(tmp_path): {"hasTrustDialogAccepted": True}},
    }))

    def respond(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        events = [
            ("message_start", {"message": {"id": "msg_test", "type": "message",
              "role": "assistant", "content": [], "model": proxy.seen[-1][1],
              "usage": {"input_tokens": 1, "output_tokens": 1}}}),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta",
                                                           "text": f"receipt-{len(proxy.seen)}"}}),
            ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}}),
            ("message_stop", {}),
        ]
        for name, body in events:
            data = json.dumps({"type": name, **body})
            handler.wfile.write(f"event: {name}\ndata: {data}\n\n".encode())

    proxy.replies.update(dict.fromkeys(proxy.rows, respond))
    env = dict(HOME=str(tmp_path), PATH=os.environ["PATH"], LANG="C.UTF-8",
               CLAUDE_CONFIG_DIR=str(tmp_path), ANTHROPIC_BASE_URL=proxy.url,
               ANTHROPIC_AUTH_TOKEN="local-test", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")

    def tmux(*args):
        return subprocess.check_output(["tmux", "-S", str(tmp_path / "socket"), *args],
                                       cwd=tmp_path, env=env, text=True)

    def wait_for(marker):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            screen = tmux("capture-pane", "-p")
            if marker in screen:
                return screen
            time.sleep(.1)
        pytest.fail(f"Missing {marker} in {screen}, seen={proxy.seen}")

    def submit(text):
        tmux("send-keys", "-l", text)
        time.sleep(.3)
        tmux("send-keys", "Enter")

    def picker():
        submit("/model")
        screen = wait_for("Select model")
        assert "Default (recommended)" in screen
        return re.findall(r"(\d+)\. (\S+).*?Custom model", screen)

    expected = []

    def launch():
        tmux("new-session", "-d", "-x", "130", "-y", "44", "claude --permission-mode=default")
        wait_for("for shortcuts")

    launch()
    try:
        for order in ("ABC", "BAC"):
            routes.control("claude", {"action": "reorder", "order": list(order)})
            time.sleep(2)
            first, second = ("alpha", "beta") if order == "ABC" else ("beta", "alpha")
            options = [("2", first), ("3", "shared"), ("4", second)]
            for (number, model), pid in zip(options, [order[0], order[0], order[1]]):
                assert picker() == options
                tmux("send-keys", number)
                time.sleep(.3)
                if "Switch model?" in tmux("capture-pane", "-p"):
                    tmux("send-keys", "Enter")
                time.sleep(.3)
                submit("hello")
                expected.append((pid, model))
                wait_for(f"receipt-{len(expected)}")
                assert proxy.seen == expected

        proxy.rows["B"][1][0] = "edited"
        routes.refresh_claude_picker()
        time.sleep(2)
        assert picker() == [("2", "edited"), ("3", "shared"), ("4", "alpha")]
    finally:
        tmux("kill-server")

    def reopen():
        launch()
        try:
            return picker()
        finally:
            tmux("kill-server")

    routes.control("claude", {"action": "eligibility", "provider": "B", "policy": "disabled"})
    assert reopen() == [("2", "alpha"), ("3", "shared")]
    routes.control("claude", {"action": "eligibility", "provider": "B", "policy": "enabled"})
    routes.refresh_claude_picker()
    assert reopen() == [("2", "edited"), ("3", "shared"), ("4", "alpha")]
    for mode in ("routing", "direct"):
        routes.control("claude", {"action": "mode", "mode": mode})
        assert [name for _, name in reopen()] == ["personal"]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_first_response_deadline_ignores_setup_and_heartbeats(failover_proxy, mode, monkeypatch):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    monkeypatch.setattr(shim, "FIRST_RESPONSE_TIMEOUT", .35)

    def delayed(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        try:
            for _ in range(14):
                handler.wfile.write(b': alive\n\ndata: {"type":"response.created"}\n\n'
                                    b'data: {"type":"ping"}\n\ndata: {"type":"response.output_text.delta","delta":""}\n\n')
                time.sleep(.05)
            handler.wfile.write(b'data: {"type":"response.completed"}\n\n')
        except OSError:
            pass

    proxy.replies["A"] = delayed
    assert proxy.send() == (200, b"B")
    assert proxy.seen == [("A", "m"), ("B", "m")]


@pytest.mark.skipif(os.name == "nt", reason="Linux worker process")
@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_upstream_connection_deadline_excludes_local_listener(failover_proxy, mode, monkeypatch, tmp_path):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    monkeypatch.setattr(shim, "CONNECT_TIMEOUT", .4)
    # A real isolated worker accepts the POST immediately. Delay its outgoing
    # connect, then delay headers longer than the connect budget in both cases.
    fake = tmp_path / "cc-switch"
    source = (Path(__file__).parent / "fixtures/cc-switch/fake-cc-switch").read_text()
    local = shim.model_route_worker.endpoint
    monkeypatch.setattr(shim.model_route_worker, "endpoint",
                        lambda agent, provider: proxy.worker(agent, provider) if provider["id"] == "A"
                        else local(agent, provider))
    proxy.rows["A"][0].update(base_url="http://127.0.0.1", api_key="test", api_format="openai",
                              transport_meta={})
    for delay, expected in ((.05, "A"), (.85, "B")):
        marker = tmp_path / expected
        fake.write_text(source.replace("        while True:\n            time.sleep(1)", f"""
        client, _ = srv.accept()
        request = client.recv(8192)
        while not request.endswith(b'}}'):
            data = client.recv(8192)
            if not data:
                return 1
            request += data
        open({str(marker)!r}, 'w').close()
        time.sleep({delay})
        upstream = socket.create_connection(('127.0.0.1', {proxy.ports["A"]}))
        time.sleep(.65)
        upstream.sendall(request)
        while chunk := upstream.recv(8192):
            client.sendall(chunk)
        client.close()
"""))
        fake.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
        assert proxy.send() == (200, expected.encode())
        assert marker.exists()
        assert proxy.seen == [(expected, "m")]
        proxy.seen.clear()


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_idle_timeout_reports_without_replay(failover_proxy, mode, monkeypatch):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    monkeypatch.setattr(shim, "FIRST_RESPONSE_TIMEOUT", .3)
    monkeypatch.setattr(shim, "IDLE_TIMEOUT", .5)
    tool = b'data: {"type":"response.output_item.added","item":{"type":"function_call"}}\n\n'
    delta = b'data: {"type":"response.function_call_arguments.delta","delta":"{}"}\n\n'
    done = b'data: {"type":"response.completed"}\n\n'

    def stream(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        handler.wfile.write(tool)
        time.sleep(.35)
        handler.wfile.write(delta)
        time.sleep(delay)
        try:
            handler.wfile.write(done)
        except OSError:
            pass

    proxy.replies["A"] = stream
    delay = .35
    assert proxy.send() == (200, tool + delta + done)
    delay = .85
    session = f"idle-{mode}"
    status, data = proxy.send(session)
    assert status == 200 and data.startswith(tool + delta) and b"timed out" in data and done not in data
    status, data = proxy.send(session)
    assert status == 400 and b"timed out" in data
    assert proxy.seen == [("A", "m"), ("A", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_empty_setup_is_not_output_but_normal_completion_is(failover_proxy, mode):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    setup = (b'data: {"type":"content_block_start","content_block":{"type":"thinking","thinking":""}}\n\n'
             b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":""}}\n\n'
             b'data: {"type":"response.output_item.added","item":{"type":"reasoning"}}\n\n'
             b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n')
    proxy.replies["A"] = setup
    assert proxy.send() == (200, b"B")
    assert proxy.seen == [("A", "m"), ("B", "m")]
    proxy.seen.clear()
    done = setup + b'data: {"type":"response.completed"}\n\n'
    proxy.replies["A"] = done
    assert proxy.send() == (200, done)
    assert proxy.seen == [("A", "m")]


@pytest.mark.skipif(os.environ.get("AISC_FAILOVER_DOCKER") != "1", reason="Workbench Docker integration")
def test_workbench_notice_source(failover_proxy, tmp_path):
    # Expose this temporary scope to the separate docker exec adapter process.
    Path("/tmp/notice").symlink_to(tmp_path, target_is_directory=True)
    routes.control("codex", {"action": "mode", "mode": os.environ["AISC_TEST_MODE"]})
    proxy = failover_proxy
    proxy.replies.update(A=503, B=401)
    assert proxy.send() == (200, b"C")
    assert proxy.seen == [("A", "m"), ("B", "m"), ("C", "m")]


@pytest.mark.parametrize("mode", ["routing", "aggregate"])
def test_failover_feedback_only_for_completed_retry(failover_proxy, mode, capsys):
    proxy = failover_proxy
    routes.control("codex", {"action": "mode", "mode": mode})
    proxy.query = "?key=private-query"
    proxy.rows["B"][0].update(name="private-config", api_key="secret-key")

    def poll():
        # Workbench polls once for both engines.
        return routes.control("claude", {"action": "pending"}).get("failover")

    assert proxy.send() == (200, b"A")
    assert not poll()
    proxy.replies.update(A=503, B=401)
    assert proxy.send("private-session") == (200, b"C")
    deadline = time.monotonic() + 2
    while not poll():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert not poll()
    proxy.replies["C"] = 503
    assert proxy.send()[0] == 400
    assert not poll()
    log = capsys.readouterr().err
    assert log.count("failover") == 1
    assert f"failover success agent=codex mode={mode} attempts=3" in log
    assert all(value not in log for value in ("private-session", "private-config", "secret-key", "private-query", "hello"))
