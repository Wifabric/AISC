"""Routing uses explicit model IDs, request-scoped choices and the native stream boundary."""
import importlib.machinery
import importlib.util
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
    rows = {pid: ({"name": pid}, ["model-id"]) for pid in ["A", "B", "stored-only"]}
    monkeypatch.setattr(routes, "catalog", lambda agent: (rows, True))
    monkeypatch.setattr(routes, "check_entrypoint", lambda agent: None)
    for agent in ("claude", "codex"):
        assert not routes.routing(agent)
        routes.control(agent, {"action": "save", "model": "model-id", "mode": "routing", "targets": ["B", "A"]})
    return rows


def test_model_id_and_allowlist_are_rechecked(configured):
    assert set(routes.candidates("claude", "model-id")[1]) == {"A", "B"}
    configured["A"][1].clear()
    assert set(routes.candidates("claude", "model-id")[1]) == {"B"}
    with pytest.raises(routes.RouteError):
        routes.candidates("claude", "display name")
    with pytest.raises(routes.RouteError):
        routes.control("claude", {"action": "save", "model": "model-id", "mode": "routing", "targets": ["A"]})
    routes.control("claude", {"action": "mode", "mode": "direct"})
    assert not routes.routing("claude")
    assert routes.routing("codex")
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
        return f'event: {kind}\ndata: {json.dumps({"type": kind})}\n\n'.encode()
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
    assert list(routes.aggregate_providers("codex")) == ["current", "queue", "override"]
    routes.pin_direct("codex")
    assert routes.policy("codex")[0] == "direct"
    assert routes.policy("claude")[0] == "aggregate"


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
