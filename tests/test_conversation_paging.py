"""H16. Exercise the read-only JSONL API under a redirected data root."""
import json
from pathlib import Path

import pytest

from aisc.application.conversation import list_conversations, read_conversation
from aisc.application.data_root import DataRootResolver

SESSION = "c8931e67-2321-492d-8557-4158e3ef2ee7"


def row(agent, text):
    obj = ({"type": "user", "message": {"role": "user", "content": text}}
           if agent == "claude" else {"type": "user", "text": text})
    return json.dumps(obj, ensure_ascii=False) + "\n"


@pytest.fixture(params=["claude", "codex"])
def history(tmp_path: Path, monkeypatch, request):
    ws, data = tmp_path / "workspace", tmp_path / "d"
    ws.mkdir()
    data.mkdir()
    monkeypatch.setenv("AISC_DATA_ROOT", str(data))
    agent = request.param
    base = DataRootResolver().resolve(ws).workspace_dir / agent
    path = (base / "projects" / f"{SESSION}.jsonl" if agent == "claude"
            else base / "sessions" / f"rollout-2026-12-28T11-13-07-{SESSION}.jsonl")
    # Keep the long native Codex filename usable under Windows MAX_PATH.
    if len(str(path)) >= 260:
        import os
        if os.name == "nt":
            monkeypatch.setenv("AISC_DATA_ROOT", "\\\\?\\" + str(data))
            path = Path("\\\\?\\" + str(path))
    path.parent.mkdir(parents=True)

    def read(cursor="latest", tail=100):
        return read_conversation(str(ws), SESSION, agent, tail=tail, cursor=cursor)

    return ws, path, agent, read


def test_summary_and_segment_cursors_preserve_the_redacted_first_input(history):
    ws, path, agent, read = history
    text = "汉😃 \n" * 66000 + "Bearer sample-secret"
    path.write_text(row(agent, text), encoding="utf8")
    summary, = list_conversations(str(ws))["conversations"]
    assert 80 < len(summary["title"]) <= 256
    cursor = summary["title_cursor"]
    chunks = []
    while cursor:
        message, = read(cursor)["messages"]
        assert 0 < len(message["text"]) <= 65536
        assert len(json.dumps(message, ensure_ascii=False)) < 200000
        chunks.append(message["text"])
        cursor = message.get("next_segment")
    assert "".join(chunks) == "汉😃 \n" * 66000 + "[REDACTED]"


def test_pages_reach_the_beginning_even_across_file_windows(history):
    ws, path, agent, read = history
    texts = [f"问题 {n} " + "z" * 500 for n in range(4050)] + ["😀" * 260000]
    path.write_text("".join(row(agent, text) for text in texts), encoding="utf8")
    page = read()
    collected = []
    while True:
        group = []
        for message in page["messages"]:
            text = message["text"]
            while message.get("next_segment"):
                message, = read(message["next_segment"])["messages"]
                text += message["text"]
            group.append(text)
        assert len(group) <= 100
        collected = group + collected
        if not page.get("earlier"):
            break
        page = read(page["earlier"])
    assert collected == texts


def test_large_preamble_resumes_discovery_and_rejects_stale_file_offsets(history):
    ws, path, agent, read = history
    with path.open("w", encoding="utf8") as out:
        out.write('{"type":"metadata"}\n' * 220)
        out.write(row(agent, "after budget" * 100))
        out.write('{"padding":"' + "x" * 11000000 + '"}\n')
        out.write(row(agent, "last"))
    item, = list_conversations(str(ws))["conversations"]
    assert item["scan_cursor"]
    resolved = read(item["scan_cursor"])["summary"]
    assert resolved["title"].startswith("after budget")
    assert read(resolved["title_cursor"])["messages"][0]["text"] == "after budget" * 100
    for change in ("append", "truncate", "replace"):
        page = read(tail=1)
        if change == "append":
            with path.open("a", encoding="utf8") as out:
                out.write(row(agent, change))
        elif change == "truncate":
            path.write_text(row(agent, "first") + row(agent, change), encoding="utf8")
        else:
            replacement = path.with_suffix(".tmp")
            replacement.write_text(row(agent, "other") + row(agent, "replaced"), encoding="utf8")
            replacement.replace(path)
        stale = read(page["earlier"])
        assert stale["stale"] and not stale["messages"]
        assert read(resolved["title_cursor"])["stale"]
        assert read()["revision"] != page["revision"]


def test_window_keeps_a_native_turn_together(history):
    ws, path, agent, read = history
    original = "x" * 530000
    if agent == "claude":
        records = [{"type": "user", "uuid": "one", "message": {"content": original}},
                   {"type": "user", "parentUuid": "one", "isMeta": True,
                    "message": {"content": "Base directory for this skill: /demo\n\nhistorical"}}]
    else:
        records = [{"type": "event_msg", "payload": {"type": "user_message",
                    "message": original, "turn_id": "one"}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": "short", "turn_id": "one"}}]
    path.write_text("\n".join(json.dumps(r) for r in records), encoding="utf8")
    page = read()
    assert not page.get("earlier")
    if agent == "claude":
        question, skill = page["messages"]
        assert question["input"]["skills"] == [{"name": "demo", "ordinal": skill["ordinal"]}]
        assert skill["text"] == ""
        assert read(skill["next_segment"])["messages"][0]["text"].endswith("historical")
    else:
        question, = page["messages"]
        assert question["text"] == original[:65536]


def test_long_input_keeps_interleaved_attachment_position(history):
    ws, path, agent, read = history
    blocks = [{"type": "text", "text": "x" * 65537},
              {"type": "image", "url": "a.png"}, {"type": "text", "text": "after"}]
    obj = ({"type": "user", "message": {"content": blocks}} if agent == "claude" else
           {"type": "response_item", "payload": {"type": "message", "role": "user", "content": blocks}})
    path.write_text(json.dumps(obj), encoding="utf8")
    head, = read()["messages"]
    assert head["input"]["parts"] == [{"text": "x" * 65536}]
    tail, = read(head["next_segment"])["messages"]
    assert tail["input"]["parts"] == [{"text": "x"}, {"attachment": 0}, {"text": "after"}]
