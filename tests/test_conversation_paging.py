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


@pytest.mark.parametrize("history", ["codex"], indirect=True)
def test_distant_session_metadata_keeps_completion_with_native_image(history):
    from aisc.application.conversation import conversation_markdown
    ws, path, agent, read = history
    rows = (Path(__file__).parent / "fixtures/conversation/codex_image.jsonl").read_text(encoding="utf8").splitlines()
    rows[1:1] = [json.dumps({"padding": "x" * 1000})] * 600
    path.write_text("\n".join(rows), encoding="utf8")
    question, = read()["messages"]
    assert len(question["attachments"]) == 1
    assert conversation_markdown(str(ws), SESSION, agent)["markdown"].count("<!--aisc:entry") == 1


def test_explicit_parent_or_turn_survives_distant_pages_and_two_imports(history):
    from aisc.application.conversation import conversation_markdown, import_conversation_markdown
    ws, path, agent, read = history
    if agent == "claude":
        question = dict(type="user", uuid="origin", message=dict(content="ask"))
        gap = dict(type="assistant", message=dict(role="assistant", content="x" * 28000))
        last = dict(type="user", parentUuid="origin", isMeta=True,
                    message=dict(content="Base directory for this skill: /demo\n\nhistorical"))
    else:
        question = dict(type="event_msg", payload=dict(type="user_message", message="ask", turn_id="origin"))
        gap = dict(padding="x" * 28000)
        last = dict(type="response_item", payload=dict(type="message", role="user", content="ask", turn_id="origin"))
    path.write_text("\n".join(map(json.dumps, [question] + [gap] * 60 + [last])), encoding="utf8")
    cid, source = SESSION, agent
    for target in ("claude" if agent == "codex" else "codex", agent, None):
        entries = []
        cursor = "latest"
        while cursor:
            page = read_conversation(str(ws), cid, source, tail=13, cursor=cursor)
            entries = page["messages"] + entries
            cursor = page.get("earlier")
        assert [e["text"] for e in entries if e["text"] == "ask"] == ["ask"]
        if agent == "claude":
            assert len(entries) == 62
            assert entries[0]["input"]["skills"] == [{"name": "demo", "ordinal": entries[-1]["ordinal"]}]
        if target:
            cursor, doc = "start", ""
            while cursor:
                chunk = conversation_markdown(str(ws), cid, source, cursor)
                cursor, doc = chunk["next"], doc + chunk["markdown"]
            assert doc.count("<!--aisc:entry") == len(entries)
            cid = import_conversation_markdown(str(ws), doc, agent=target)["conversation_id"]
            source = target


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


@pytest.mark.parametrize("before, after, visible", [
    ("alpha ", "omega", ("alpha ", "omega")),
    ("before Bear", "er synthetic after", ("before [REDACTED]", " after")),
])
def test_explicit_original_preserves_safe_blocks(history, before, after, visible):
    _, path, agent, read = history
    blocks = [{"type": "text", "text": before}, {"type": "image", "url": "a.png"},
              {"type": "text", "text": after}]
    obj = ({"type": "user", "originalText": before + after, "message": {"content": blocks}} if agent == "claude"
           else {"type": "response_item", "payload": {"type": "message", "role": "user", "content": blocks}})
    path.write_text(json.dumps(obj), encoding="utf8")
    message, = read()["messages"]
    assert message["input"]["parts"] == [{"text": visible[0]}, {"attachment": 0}, {"text": visible[1]}]
    assert message["text"] == "".join(visible)


def test_preview_redacts_attachments_tools_and_segmented_answers(history):
    _, path, agent, read = history
    secret = "Bearer synthetic"
    answer = "x" * 65533 + secret
    file = {"type": "file", "name": secret, "url": secret}
    if agent == "claude":
        records = [{"type": "user", "message": {"content": [file]}},
                   {"type": "assistant", "message": {"role": "assistant", "content": answer}},
                   {"type": "user", "message": {"role": "user", "content": [
                       {"type": "tool_result", "content": secret}]}}]
    else:
        records = [{"type": "response_item", "payload": payload} for payload in (
            {"type": "message", "role": "user", "content": [file]},
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": answer}]},
            {"type": "function_call_output", "output": secret})]
    path.write_text("\n".join(map(json.dumps, records)), encoding="utf8")
    before = path.read_bytes()
    question, message, tool = read()["messages"]
    assert question["attachments"][0]["name"] == "[REDACTED]"
    assert question["attachments"][0]["url"] == "[REDACTED]"
    tail, = read(message["next_segment"])["messages"]
    assert message["text"] + tail["text"] == "x" * 65533 + "[REDACTED]"
    assert tool["text"] == "[REDACTED]"
    assert path.read_bytes() == before


@pytest.mark.parametrize("history", ["codex"], indirect=True)
@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("damaged", [False, True])
def test_partial_codex_attachment_supplement_keeps_both_images(history, reverse, damaged):
    from aisc.application.conversation import conversation_markdown, import_conversation_markdown
    ws, path, agent, read = history
    records = [
        dict(type="event_msg", payload=dict(type="user_message", turn_id="x", message="ask", images=["a", "b"])),
        dict(type="response_item", payload=dict(type="message", role="user", turn_id="x", content=[
            dict(type="input_text", text="ask"), dict(type="input_image", url="a")]))]
    if damaged:
        records[1]["payload"]["content"].append(dict(type="input_image"))
    path.write_text("\n".join(map(json.dumps, reversed(records) if reverse else records)), encoding="utf8")
    cid = SESSION
    for target in ("claude", "codex"):
        question, = read_conversation(str(ws), cid, agent, cursor="latest")["messages"]
        assert [item["url"] for item in question["attachments"]] == ["a", "b"]
        assert question["input"]["reconstruction"] == "missing"
        doc = conversation_markdown(str(ws), cid, agent)["markdown"]
        cid = import_conversation_markdown(str(ws), doc, agent=target)["conversation_id"]
        agent = target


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


def test_private_tool_ids_never_alias_after_redaction(history):
    from aisc.application.conversation import conversation_markdown, import_conversation_markdown
    ws, path, agent, read = history
    rows = []
    for call in (True, False):
        for name in ("first", "second"):
            key = "Bearer " + name
            if agent == "codex":
                item = (dict(type="function_call", call_id=key, name="run", arguments=name)
                        if call else dict(type="function_call_output", call_id=key, output="ok " + name))
                rows.append(dict(type="response_item", payload=item))
            else:
                item = (dict(type="tool_use", id=key, name="run", input=name)
                        if call else dict(type="tool_result", tool_use_id=key, content="ok " + name))
                rows.append(dict(type="assistant" if call else "user", message=dict(content=[item])))
    path.write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
    cid = SESSION
    for target in ("codex", "claude"):
        messages = read_conversation(str(ws), cid, agent, cursor="latest")["messages"]
        assert "Bearer" not in json.dumps(messages)
        assert [m.get("result") for m in messages] == ["ok first", "ok second"]
        doc = conversation_markdown(str(ws), cid, agent)["markdown"]
        assert "Bearer" not in doc
        cid = import_conversation_markdown(str(ws), doc, agent=target)["conversation_id"]
        agent = target


@pytest.mark.parametrize("history", ["claude"], indirect=True)
def test_skill_owner_survives_more_than_eight_thousand_aliases(history):
    from aisc.application.conversation import _skill_links, conversation_markdown, import_conversation_markdown
    ws, path, agent, read = history
    with path.open("w", encoding="utf8") as out:
        def emit(content, **fields):
            out.write(json.dumps(dict(type="user", message=dict(content=content), **fields)) + "\n")
        emit("ask", uuid="origin")
        for i in range(4051):
            emit("x" * 250, uuid=f"u{i}", promptId=f"p{i}")
        emit("Base directory for this skill: /demo\n\nold", parentUuid="origin", isMeta=True)
    cid = SESSION
    for _ in range(2):
        messages = []
        cursor = "latest"
        while cursor:
            page = read_conversation(str(ws), cid, agent, cursor=cursor, tail=100)
            messages = page["messages"] + messages
            cursor = page.get("earlier")
        assert len(messages) == 4053
        assert messages[0]["input"]["skills"] == [{"name": "demo", "ordinal": messages[-1]["ordinal"]}]
        doc, cursor = "", "start"
        while cursor:
            if len(doc) > 1_000_000:
                _skill_links.cache_clear()  # cursor resumed by a different serve process
            chunk = conversation_markdown(str(ws), cid, agent, cursor)
            doc += chunk["markdown"]
            cursor = chunk.get("next")
        assert doc.count('"_owner_id":0') == 1
        cid = import_conversation_markdown(str(ws), doc, agent=agent)["conversation_id"]


@pytest.mark.parametrize("history", ["claude"], indirect=True)
@pytest.mark.parametrize("linked", [False, True])
def test_uuid_preview_only_decodes_one_window_and_sparse_links(history, linked, monkeypatch):
    _, path, _, read = history
    with path.open("wb") as out:
        for i in range(9000):
            out.write((json.dumps(dict(type="user", uuid=f"u{i}", promptId=f"p{i}",
                                       message=dict(content="x" * 1024))) + "\n").encode())
        if linked:
            out.write(json.dumps(dict(type="user", parentUuid="u0", isMeta=True,
                                      message=dict(content="Base directory for this skill: /demo\n\nold"))).encode())
    count = 0
    loads = json.loads

    def counted(*args, **kwargs):
        nonlocal count
        count += 1
        return loads(*args, **kwargs)
    monkeypatch.setattr(json, "loads", counted)
    page = read()
    assert len(page["messages"]) == 100
    assert count < 600
    assert page["total"] < 600


@pytest.mark.parametrize("history", ["claude"], indirect=True)
@pytest.mark.parametrize("gap", [3999, 4000])
def test_compact_skill_owner_across_alias_limit(history, gap):
    from aisc.application.conversation import (
        _conversation_entries, _pair_entries, conversation_markdown, import_conversation_markdown,
    )
    ws, path, agent, read = history

    def q(text, **fields):
        return json.dumps(dict(type="user", message=dict(content=text), **fields))

    texts = [f"new{i}" for i in range(gap)]
    rows = [q("origin", uuid="x", promptId="y")]
    rows.extend(q(text, uuid=str(i), promptId=f"p{i}") for i, text in enumerate(texts))
    rows.append(q("Base directory for this skill: /p/skills/demo\n\nhistorical", parentUuid="x", isMeta=True))
    path.write_bytes(("\n".join(rows) + "\n").encode())
    assert path.stat().st_size < 512 * 1024
    if gap == 4000:
        assert path.stat().st_size == 352890

    def check(items):
        assert [m["text"] for m in items[:-1]] == ["origin", *texts]
        assert items[-1]["kind"] == "skill"
        assert items[0]["input"]["skills"] == [{"name": "demo", "ordinal": items[-1]["ordinal"]}]

    direct = _pair_entries(list(_conversation_entries(path, agent)))
    doc = conversation_markdown(str(ws), SESSION, agent)["markdown"]
    check(direct)
    assert doc.count('"_owner_id":0') == 1
    chunks, cursor = [], "start"
    while cursor:
        chunk = conversation_markdown(str(ws), SESSION, agent, cursor)
        chunks.append(chunk["markdown"])
        cursor = chunk.get("next")
    assert len(chunks) > 1 and "".join(chunks) == doc
    legacy = read_conversation(str(ws), SESSION, agent)
    assert len(legacy["messages"]) == 4000 and legacy["omitted_entries"] == gap + 2 - 4000
    cid = SESSION
    for target in ("codex", None):
        items = []
        cursor = "latest"
        while cursor:
            page = read_conversation(str(ws), cid, agent, cursor=cursor, tail=100)
            items = page["messages"] + items
            cursor = page.get("earlier")
        check(items)
        if target:
            cid = import_conversation_markdown(str(ws), doc, agent=target)["conversation_id"]
            agent = target


def test_split_command_survives_alias_eviction(history):
    from aisc.application.conversation import conversation_markdown, import_conversation_markdown
    ws, path, agent, read = history
    if agent == "claude":
        rows = [dict(type="user", uuid="root", promptId="orig", message=dict(content="<command-name>/run</command-name>"))]
        rows.extend(dict(type="user", uuid=str(i), promptId=f"p{i}", message=dict(content="new")) for i in range(4000))
        rows.append(dict(type="user", promptId="orig", message=dict(content="<command-args>arg</command-args>")))
    else:
        rows = [dict(type="user", message_id="root", turn_id="orig", command="/run")]
        rows.extend(dict(type="user", message_id=str(i), turn_id=f"t{i}", text="new") for i in range(4000))
        rows.append(dict(type="user", parent_id="root", arguments="arg"))
    path.write_bytes("\n".join(map(json.dumps, rows)).encode())
    assert path.stat().st_size < 512 * 1024
    summary, = list_conversations(str(ws))["conversations"]
    assert summary["title"] == "/run arg"
    assert read()["total"] == 4001
    doc = conversation_markdown(str(ws), SESSION, agent)["markdown"]
    assert doc.count("<!--aisc:entry") == 4001
    cid = import_conversation_markdown(str(ws), doc, agent=agent)["conversation_id"]
    summaries = list_conversations(str(ws))["conversations"]
    assert next(row for row in summaries if row["conversation_id"] == cid)["title"] == "/run arg"


def test_evicted_skill_alias_is_scoped_and_can_resolve_a_nested_skill(history):
    from aisc.application.conversation import conversation_markdown
    ws, path, agent, read = history
    if agent == "claude":
        def skill(name, parent, session="a"):
            text = f"Base directory for this skill: /skills/{name}\n\nold"
            return dict(type="user", uuid=name, parentUuid=parent, isMeta=True,
                        sessionId=session, message=dict(content=text))

        first = dict(type="user", uuid="root", sessionId="a", message=dict(content="question"))
        gap = [dict(type="user", uuid=str(i), promptId=f"p{i}", message=dict(content="new")) for i in range(4000)]
    else:
        def skill(name, parent, session="a"):
            text = f"<skill>\n<name>{name}</name>\n<body>old</body>\n</skill>"
            return dict(type="response_item", payload=dict(type="message", role="user", id=name,
                        parent_id=parent, session_id=session, content=text))

        first = dict(type="user", message_id="root", session_id="a", text="question")
        gap = [dict(type="user", message_id=str(i), turn_id=f"t{i}", text="new") for i in range(4000)]
    rows = [first, skill("outer", "root"), *gap, skill("foreign", "outer", "b"), skill("inner", "outer")]
    path.write_bytes("\n".join(map(json.dumps, rows)).encode())
    assert path.stat().st_size < 512 * 1024
    doc = conversation_markdown(str(ws), SESSION, agent)["markdown"]
    assert doc.count('"_owner_id":0') == 2
    assert read()["total"] == 4004
