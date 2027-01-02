"""D-85/86. Exercise list and read against one isolated Codex data root."""
import json
from pathlib import Path

import pytest

from aisc.application.conversation import list_conversations, read_conversation
from aisc.application.data_root import DataRootResolver

SESSION = "01a04ca9-d3f6-7021-b9e7-50d48d818c65"


def event(message=None, **fields):
    return {"type": "event_msg", "payload": {"type": "user_message", "message": message, **fields}}


def response(content, **fields):
    return {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                "content": content, **fields}}


@pytest.fixture
def history(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    ws.mkdir()
    root = tmp_path / "data"
    root.mkdir()
    monkeypatch.setenv("AISC_DATA_ROOT", str(root))
    folder = DataRootResolver().resolve(ws).workspace_dir / "codex" / "sessions"
    folder.mkdir(parents=True)
    path = folder / f"rollout-2026-08-29T08-37-50-{SESSION}.jsonl"

    def load(*records):
        path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in records),
                        encoding="utf-8")
        before = path.read_bytes()
        summary, = list_conversations(str(ws))["conversations"]
        page = read_conversation(str(ws), SESSION, "codex")
        assert path.read_bytes() == before
        return summary, page

    return load


def test_h01_h04_h05_event_only_preserves_literal_markdown_and_paths(history):
    question = "[$demo](/skills/demo/SKILL.md)\n  中文 English C:\\demo\\file  " + "原文" * 50
    summary, page = history(event(question))
    assert summary["title"] == question
    item, = page["messages"]
    assert item["text"] == question
    assert item["input"] == {"originalText": question, "source": "codex.user_message",
                             "command": None, "arguments": None, "skills": [],
                             "reconstruction": "original"}


def test_h11_frozen_codex_pairs_completion_with_the_turn_not_its_context(history):
    frozen = Path(__file__).parent / "fixtures" / "conversation" / "codex_normal.jsonl"
    summary, page = history(*frozen.read_text(encoding="utf-8").splitlines())
    assert summary["title"] == "test"
    item, = [m for m in page["messages"] if m["role"] == "user"]
    assert item["input"]["source"] == "codex.item_completed"
    assert item["input"]["originalText"] == "test"


@pytest.mark.parametrize("reverse", [False, True])
def test_h06_linked_response_supplements_event_in_block_order(history, reverse):
    pair = [
        event("first\n  second", turn_id="a"),
        response([{"type": "input_text", "text": "first\n"},
                  {"type": "input_file", "filename": "a.pdf", "file_url": "a.pdf"},
                  {"type": "input_text", "text": "  second"},
                  {"type": "input_image", "image_url": "b.jpg"}], turn_id="a"),
    ]
    summary, page = history(*reversed(pair) if reverse else pair)
    assert summary["title"] == "first\n  second"
    item, = page["messages"]
    assert item["input"]["source"] == "codex.user_message"
    assert item["input"]["parts"] == [{"text": "first\n"}, {"attachment": 0},
                                      {"text": "  second"}, {"attachment": 1}]
    assert [a["url"] for a in item["attachments"]] == ["a.pdf", "b.jpg"]


def test_h11_h14_no_pairing_by_position_text_or_timestamp_and_no_cross_session(history):
    same = event("again", message_id="m1", session_id="s1", turn_id="t")
    rows = [same, same, event("again", message_id="m2", session_id="s1", turn_id="t"),
            response("again", session_id="s2", turn_id="t"),
            {"type": "compacted", "payload": {"message": "summary"}},
            response("unrelated"), event("unrelated"), event("unrelated")]
    summary, page = history(*[{**r, "timestamp": "2026-09-01T08:00:00Z"} for r in rows])
    assert [m["input"]["source"] for m in page["messages"][:3]] == [
        "codex.user_message", "codex.user_message", "codex.response_item",
    ]
    assert summary["message_count"] == 6
    assert [m["text"] for m in page["messages"]] == [
        "again", "again", "again", "summary", "unrelated", "unrelated", "unrelated",
    ]


def test_h02_h03_h10_h15_only_reconstruct_linked_commands_and_keep_legacy_text(history):
    summary, page = history(
        event(command="/demo", message_id="q"),
        event(arguments="  中文\n    two", parent_id="q"),
        event(command="/next", arguments=""),
        event(command="/orphan"),
        event(arguments="left alone"),
        {"type": "user", "text": "standalone"},
        {"session_id": SESSION, "ts": 123, "text": "history text"},
        {"type": "event_msg", "payload": {"type": "agent_message", "text": "skip"}},
        "{broken",
    )
    assert summary["title"] == "/demo   中文\n    two"
    assert [m["text"] for m in page["messages"]] == [
        summary["title"], "/next", "/orphan", "left alone", "standalone", "history text",
    ]
    assert [m["input"]["reconstruction"] for m in page["messages"]] == [
        "reconstructed", "reconstructed", "missing", "missing", "original", "original",
    ]
    assert page["malformed_lines"] == 1


def test_h08_nested_skills_follow_the_parent_chain_only_within_the_session(history):
    def skill(name, parent, session="a"):
        return response(f"<skill>\n<name>{name}</name>\n<body>history</body>\n</skill>",
                        id=name, parent_id=parent, session_id=session)

    _, page = history(event("[$outer]", message_id="question", session_id="a"),
                      skill("outer", "question"), event("next", message_id="next", session_id="a"),
                      skill("inner", "outer"), skill("foreign", "inner", "b"))
    assert page["messages"][0]["input"]["skills"] == [
        {"name": "outer", "ordinal": 1}, {"name": "inner", "ordinal": 3}]
    assert page["messages"][2]["input"]["skills"] == []


def test_h09_h12_provenance_separates_skill_injections_from_pasted_markup(history):
    body = "<skill>\n<name>demo</name>\n<path>/demo/SKILL.md</path>\nnotes\n</skill>"
    pasted = [body, "# AGENTS.md instructions\n\n<INSTRUCTIONS>test</INSTRUCTIONS>",
              "<command-name>/demo</command-name>", "    <xml>sample</xml>"]
    skill = response(body, internal_chat_message_metadata_passthrough={
        "turn_id": "t", "content_item_kinds": ["skills.selected_skill_instructions"],
    })
    summary, page = history(
        event(pasted[0], turn_id="t"), skill, skill,
        *(response(t, internal_chat_message_metadata_passthrough={
            "content_item_kinds": ["user.text"],
        }) for t in pasted[1:]),
    )
    assert summary["title"] == body
    assert [m["text"] for m in page["messages"] if m["kind"] == "message"] == pasted
    assert page["messages"][0]["input"]["skills"] == [
        {"name": "demo", "ordinal": 1}, {"name": "demo", "ordinal": 2},
    ]
    summary, page = history(skill)
    assert summary["title"] == "demo"
    assert page["messages"][0]["kind"] == "skill"


def test_h06_h15_event_image_and_damaged_response_read_what_is_available(history):
    summary, page = history(
        event("before", local_images=["reports/a.jpg"]),
        response([{"type": "input_text", "text": "visible"}, {"type": "input_text", "text": {}}]),
        event("secret Bearer test_sample", turn_id="x"),
        response([{"type": "input_text", "text": "secret Bearer "},
                  {"type": "input_text", "text": "test_sample"}], turn_id="x"),
    )
    assert summary["title"] == "before"
    image, damaged, redacted = page["messages"]
    assert image["attachments"][0]["url"] == "reports/a.jpg"
    assert damaged["text"] == "visible"
    assert damaged["input"]["reconstruction"] == "missing"
    assert "test_sample" not in json.dumps(redacted)


def test_h10_h11_contradictory_message_ids_and_later_sends_survive(history):
    _, page = history(
        event("first", turn_id="t1", message_id="e1"),
        response("different", turn_id="t1", message_id="e2"),
        event("second", turn_id="t2", message_id="e3"),
        response("second", turn_id="t2", message_id="e3"),
        response("third", turn_id="t2", message_id="e4"),
        event(command="/demo", turn_id="t3"),
        event(arguments="parameter", turn_id="t3"),
    )
    assert [m["text"] for m in page["messages"]] == [
        "first", "different", "second", "third", "/demo parameter",
    ]


def test_h06_h10_h15_response_supplies_missing_text_without_replacing_a_literal_message(history):
    summary, page = history(
        event("", local_images=["diagram.png"], turn_id="t"),
        response("explain", turn_id="t"),
        event("[$demo](/demo/SKILL.md)", turn_id="u"),
        response("/demo", turn_id="u"),
        event("new request", message_id="m", parent_id="q"),
        event("follow-up", parent_id="m"),
    )
    assert summary["title"] == "explain"
    assert [m["text"] for m in page["messages"]] == [
        "explain", "[$demo](/demo/SKILL.md)", "new request", "follow-up",
    ]
    assert page["messages"][0]["attachments"][0]["url"] == "diagram.png"


def test_h05_h06_native_image_response_without_a_completion_omits_transport_markup(history):
    frozen = Path(__file__).parent / "fixtures" / "conversation" / "codex_image.jsonl"
    summary, page = history(*frozen.read_text(encoding="utf-8").splitlines()[:-1])
    assert summary["title"] == "[$demo](/sample/SKILL.md)\n  test"
    item, = page["messages"]
    assert item["input"]["parts"] == [{"attachment": 0}, {"text": summary["title"]}]
    assert item["attachments"][0]["url"].startswith("data:image/png;base64,")
