"""Batch 2 H01–H15: read-only Claude history from an isolated data root."""
import json
import os
from pathlib import Path

import pytest

from aisc.application.conversation import list_conversations, read_conversation
from aisc.application.data_root import DataRootResolver

SESSION = "c8931e67-2321-492d-8557-4158e3ef2ee7"


def user(content, **fields):
    return {"type": "user", "message": {"role": "user", "content": content}, **fields}


@pytest.fixture
def history(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    ws.mkdir()
    root = tmp_path / "data"
    root.mkdir()
    monkeypatch.setenv("AISC_DATA_ROOT", str(root))
    folder = DataRootResolver(env=os.environ).resolve(ws).workspace_dir / "claude" / "projects"
    folder.mkdir(parents=True)
    path = folder / f"{SESSION}.jsonl"

    def load(*records):
        path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in records),
                        encoding="utf-8")
        before = path.read_bytes()
        summary, = list_conversations(str(ws))["conversations"]
        page = read_conversation(str(ws), SESSION, "claude")
        assert path.read_bytes() == before
        return summary, page

    return load


def test_h03_h04_same_command_and_multiline_arguments_in_title_and_question(history):
    summary, page = history(user("<command-name>/demo</command-name>\n"
                                 "<command-args>alpha\n  中文  </command-args>"))
    assert summary["title"] == "/demo alpha\n  中文  "
    assert page["messages"][0]["text"] == "/demo alpha\n  中文  "


def test_h01_h12_h14_exclude_known_injections_and_branches_but_keep_pasted_text(history):
    frozen = Path(__file__).parent / "fixtures" / "conversation" / "claude_normal.jsonl"
    pasted = ["<skill><name>demo</name></skill>", "# AGENTS.md instructions for /example",
              "<command-name>/demo</command-name> is XML", "    <system-reminder>paste</system-reminder>",
              "Caveat: visible\n\n" + "保留字面量" * 20]
    summary, page = history(
        *frozen.read_text(encoding="utf-8").splitlines(),
        user("side", isSidechain=True), user("system", isMeta=True),
        user("summary", isCompactSummary=True),
        user([{"type": "tool_result", "content": "tool"}]),
        *(user(t) for t in pasted),
    )
    assert summary["title"] == pasted[0]
    messages = page["messages"]
    assert [m["text"] for m in messages if m["role"] == "user"] == pasted
    assert [m["kind"] for m in messages[:3]] == ["message", "compact", "tool_result"]


def test_h01_h02_h06_explicit_text_and_interleaved_attachments(history):
    summary, page = history(
        user("<command-name>/demo</command-name><command-args></command-args>",
             originalText=" /demo  "),
        user([{"type": "text", "text": "中文\n"},
              {"type": "image", "filename": "a.png", "url": "a.png"},
              {"type": "text", "text": "  English"},
              {"type": "document", "filename": "b.pdf", "url": "b.pdf"}]),
    )
    assert summary["title"] == " /demo  "
    cmd, blocks = page["messages"]
    assert cmd["input"] == {"source": "claude.originalText", "originalText": " /demo  ",
                            "command": "/demo", "arguments": "", "skills": [],
                            "reconstruction": "original"}
    assert blocks["text"] == "中文\n  English"
    assert blocks["input"]["parts"] == [{"text": "中文\n"}, {"attachment": 0},
                                        {"text": "  English"}, {"attachment": 1}]
    assert [a["name"] for a in blocks["attachments"]] == ["a.png", "b.pdf"]


def test_h10_h11_h15_only_reliable_links_pair_residual_fields(history):
    command = user("<command-name>/demo</command-name>", uuid="first", sessionId=SESSION)
    args = "<command-args>  arg\n  two</command-args>"
    summary, page = history(
        command, command, "broken line",
        user(args, parentUuid="first", sessionId="other"),
        user(args, parentUuid="first", sessionId=SESSION, isSidechain=True),
        user(args, parentUuid="first", sessionId=SESSION),
        user("<command-name>/demo</command-name>", uuid="again", sessionId=SESSION),
        user(args), user(args),
    )
    assert summary["title"] == "/demo   arg\n  two"
    assert page["malformed_lines"] == 1
    assert [m["text"] for m in page["messages"]] == [
        "/demo   arg\n  two", "  arg\n  two", "/demo", "  arg\n  two", "  arg\n  two"]
    assert [m["input"]["reconstruction"] for m in page["messages"]] == [
        "reconstructed", "missing", "missing", "missing", "missing"]


def test_h08_nested_skills_follow_the_parent_chain_only_within_the_session(history):
    def skill(name, parent, session="a"):
        return user(f"Base directory for this skill: /skills/{name}\n\n{name} history",
                    isMeta=True, uuid=name, parentUuid=parent, sessionId=session)

    _, page = history(user("/outer", uuid="question", sessionId="a"),
                      skill("outer", "question"), user("next", uuid="next", sessionId="a"),
                      skill("inner", "outer"), skill("foreign", "inner", "b"))
    assert page["messages"][0]["input"]["skills"] == [
        {"name": "outer", "ordinal": 1}, {"name": "inner", "ordinal": 3}]
    assert page["messages"][2]["input"]["skills"] == []


def test_h09_old_injection_is_fallback_only_and_unknown_owner_is_separate(history):
    skill = "Base directory for this skill: /root/.claude/skills/demo\n\nhistorical content"
    summary, page = history(user(skill, isMeta=True))
    assert summary["title"] == "demo"
    assert page["messages"][0]["kind"] == "skill"
    assert page["messages"][0]["input"]["reconstruction"] == "missing"
    summary, page = history(
        user(skill, isMeta=True),
        user("<command-name>/demo</command-name>\n<command-args></command-args>", uuid="q"),
        user(skill, isMeta=True, parentUuid="q"),
        user(skill, isMeta=True, parentUuid="q"),
        user(skill, isMeta=True, parentUuid="unrelated"),
    )
    assert summary["title"] == "/demo"
    assert page["messages"][1]["input"]["skills"] == [
        {"name": "demo", "ordinal": 2}, {"name": "demo", "ordinal": 3}]


def test_h02_h04_h15_alternate_order_and_partial_fields_are_readable(history):
    summary, page = history(
        user("<command-message>demo</command-message>\n<command-name>/demo</command-name>\n"
             "<command-args>Bearer fake-token</command-args>"),
        user(None, command="/check", arguments="alpha"),
        user(None, arguments="tail"),
        user([{"type": "text", "text": "visible"}, {"type": "text", "text": None}]),
        user("next request", promptSource="sdk"),
    )
    assert summary["title"] == "/demo [REDACTED]"
    assert "fake-token" not in json.dumps(page)
    assert [m["text"] for m in page["messages"]] == [
        "/demo [REDACTED]", "/check alpha", "tail", "visible", "next request"]
    assert page["messages"][3]["input"]["reconstruction"] == "missing"


def test_input_metadata_respects_the_existing_preview_budget(history):
    _, page = history(user([{"type": "text", "text": "x" * 256001}, {"type": "text", "text": "tail"}]))
    message, = page["messages"]
    assert "截断" in message["text"]
    assert message["input"]["originalText"] == message["text"]
    assert "parts" not in message["input"]


def test_h14_side_branch_cannot_replace_the_native_resume_parent(history):
    parent = "bbbbbbbb-0000-4000-8000-000000000002"
    summary, page = history(
        user("side", isSidechain=True, session_id="aaaaaaaa-0000-4000-8000-000000000001"),
        user("main", session_id=parent, sessionId=SESSION),
        user("summary", isCompactSummary=True),
    )
    assert summary["parent_thread_id"] == parent
    assert summary["resumable"] and summary["title"] == "main"
    assert [m["kind"] for m in page["messages"]] == ["message", "compact"]
