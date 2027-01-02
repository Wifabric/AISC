"""v2.1.8 T3 — conversation list/preflight against the frozen T0 fixtures.

tests/fixtures/conversation/*.jsonl are脱敏 probes of real Claude/Codex
session files (T0). Layout helpers recreate the provider-native directory
structures under a redirectable data root (AISC_DATA_ROOT).
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from aisc.application.conversation import (
    MAX_JSONL_BYTES,
    TITLE_MAX_CHARS,
    UNREADABLE_TITLE,
    delete_conversation,
    import_conversation_markdown,
    list_conversations,
    preflight_conversation,
    rename_conversation,
    sanitize_title,
)
from aisc.application.data_root import DataRootResolver
from aisc.domain.models import CliError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "conversation"

# Ids as they appear in the frozen fixtures (claude = v4, codex = v7 in the
# wild — see decisions.md D-5).
CLAUDE_ID = "c8931e67-2321-492d-8557-4158e3ef2ee7"
CODEX_ID = "01a04ca9-d3f6-7021-b9e7-50d48d818c65"


@pytest.fixture
def ws_env(tmp_path, monkeypatch):
    """A workspace + redirected data root; returns (workspace, ws_dir)."""
    data_root = tmp_path / "data-root"
    data_root.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("AISC_DATA_ROOT", str(data_root))
    ws_dir = DataRootResolver(env=os.environ).resolve(ws).workspace_dir
    return ws, ws_dir


def _install_claude(ws_dir: Path, fixture: str, conv_id: str = CLAUDE_ID) -> None:
    dest = ws_dir / "claude" / "projects" / "-"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIXTURES / fixture, dest / f"{conv_id}.jsonl")


def _install_codex(ws_dir: Path, fixture: str, conv_id: str = CODEX_ID) -> None:
    dest = ws_dir / "codex" / "sessions" / "2026" / "08" / "29"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(
        FIXTURES / fixture,
        dest / f"rollout-2026-08-29T08-37-50-{conv_id}.jsonl",
    )


def _by_id(data: dict, conv_id: str) -> dict:
    matches = [c for c in data["conversations"] if c["conversation_id"] == conv_id]
    assert len(matches) == 1, f"expected exactly one entry for {conv_id}: {data}"
    return matches[0]


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------

class TestConversationList:
    def test_claude_normal(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        data = list_conversations(str(ws))
        entry = _by_id(data, CLAUDE_ID)
        assert entry["agent"] == "claude"
        assert entry["title"] == UNREADABLE_TITLE  # SDK init is not the user’s first question
        assert entry["message_count"] == 1
        assert entry["resumable"] is True
        assert "unavailable_reason" not in entry
        assert entry["started_at"] == "2026-08-29T08:05:39.519Z"
        assert entry["last_at"] == "2026-08-29T08:05:39.615Z"
        assert entry["file_size"] > 0

    def test_codex_title_is_real_user_text(self, ws_env):
        """Design §1d-6 + 手测反馈 #1: the Codex title must be the REAL user
        input, not the injected AGENTS.md context block recorded as a user
        message before it."""
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        entry = _by_id(list_conversations(str(ws)), CODEX_ID)
        assert entry["agent"] == "codex"
        # user[0] is the AGENTS.md injection (context-like, skipped);
        # user[1] is what the user actually typed.
        assert entry["title"] == "test"
        assert entry["message_count"] == 2

    def test_codex_single_user_exact_title(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_single_user.jsonl")
        entry = _by_id(list_conversations(str(ws)), CODEX_ID)
        assert entry["title"] == "Help me sort an array"
        assert entry["message_count"] == 1
        assert entry["resumable"] is True

    def test_secret_title_redacted(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_secret_title.jsonl")
        entry = _by_id(list_conversations(str(ws)), CLAUDE_ID)
        assert entry["title"] == "Use key [REDACTED] to test"
        assert "sk-abcdefghijklmnopqrstuvwxyz" not in entry["title"]

    def test_corrupted_tail_annotated_malformed(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_corrupted_tail.jsonl")
        _install_codex(ws_dir, "codex_corrupted_tail.jsonl")
        data = list_conversations(str(ws))
        for conv_id in (CLAUDE_ID, CODEX_ID):
            entry = _by_id(data, conv_id)
            assert entry["resumable"] is True  # an interrupted tail must not disable native resume
            assert entry["message_count"] == 1  # user line survived the corruption
        assert _by_id(data, CODEX_ID)["title"] == "Help me sort an array"

    def test_no_user_and_empty_excluded(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_no_user.jsonl")
        _install_codex(ws_dir, "empty.jsonl",
                       conv_id="01a04ca9-d3f6-7021-b9e7-50d48d818c65")
        _install_claude(ws_dir, "claude_single_user.jsonl")
        data = list_conversations(str(ws))
        assert [c["conversation_id"] for c in data["conversations"]] == [CLAUDE_ID]

    def test_sorted_most_recent_first(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")  # last 08:05
        _install_codex(ws_dir, "codex_normal.jsonl")  # last 08:37:55
        data = list_conversations(str(ws))
        assert [c["agent"] for c in data["conversations"]] == ["codex", "claude"]

    def test_oversized_file_annotated(self, ws_env):
        ws, ws_dir = ws_env
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True)
        target = dest / f"{CLAUDE_ID}.jsonl"
        pad = '{"type":"assistant","pad":"' + "a" * 4000 + '"}\n'
        with target.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "type": "user", "timestamp": "2026-08-29T10:00:00Z",
                "message": {"role": "user", "content": "oversized head title"},
            }) + "\n")
            while target.stat().st_size <= MAX_JSONL_BYTES:
                fh.write(pad)
        assert target.stat().st_size > MAX_JSONL_BYTES
        entry = _by_id(list_conversations(str(ws)), CLAUDE_ID)
        assert entry["resumable"] is True  # list scan budget is not a provider resume limit
        assert entry["message_count"] is None  # head scan took no full count
        assert entry["title"] == "oversized head title"
        assert entry["file_size"] == target.stat().st_size

    def test_empty_workspace(self, ws_env):
        ws, _ws_dir = ws_env
        data = list_conversations(str(ws))
        assert data == {"schema_version": 1, "conversations": []}

    def test_context_first_session_falls_back(self, ws_env):
        """Every user message context-like → fall back to the first."""
        ws, ws_dir = ws_env
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True)
        (dest / f"{CLAUDE_ID}.jsonl").write_text(
            "\n".join([
                json.dumps({"type": "user", "timestamp": "2026-08-29T10:00:00Z",
                            "message": {"role": "user",
                                        "content": "<INSTRUCTIONS>context"}}),
                json.dumps({"type": "user", "timestamp": "2026-08-29T10:00:01Z",
                            "message": {"role": "user",
                                        "content": "<system-reminder>more"}}),
            ]),
            encoding="utf-8",
        )
        entry = _by_id(list_conversations(str(ws)), CLAUDE_ID)
        assert entry["title"].startswith("<INSTRUCTIONS>")

    def test_rename_preserves_unicode_title(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        result = rename_conversation(str(ws), CLAUDE_ID, "claude", "中文会话 ✅")
        assert result["title"] == "中文会话 ✅"
        assert _by_id(list_conversations(str(ws)), CLAUDE_ID)["title"] == "中文会话 ✅"

    def test_delete_removes_file(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        result = delete_conversation(str(ws), CODEX_ID, "codex")
        assert result == {"deleted": True, "conversation_id": CODEX_ID, "agent": "codex"}
        assert list_conversations(str(ws))["conversations"] == []
        # Deleting again reports the same not-found anomaly as preflight.
        with pytest.raises(CliError) as exc:
            delete_conversation(str(ws), CODEX_ID, "codex")
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_UNRESUMABLE"

    def test_non_uuid_jsonl_ignored(self, ws_env):
        ws, ws_dir = ws_env
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "claude_normal.jsonl", dest / "not-a-session.jsonl")
        assert list_conversations(str(ws))["conversations"] == []


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------

class TestConversationPreflight:
    def test_claude_hit(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        assert preflight_conversation(str(ws), CLAUDE_ID, "claude") == {
            "preflight_ok": True,
            "conversation_id": CLAUDE_ID,
            "agent": "claude",
        }

    def test_codex_hit_with_v7_id(self, ws_env):
        """D-5: real Codex ids are UUIDv7 — the frozen v4-only regex would
        have rejected every genuine Codex conversation."""
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        result = preflight_conversation(str(ws), CODEX_ID, "codex")
        assert result["preflight_ok"] is True

    def test_codex_id_case_insensitive(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        result = preflight_conversation(str(ws), CODEX_ID.upper(), "codex")
        assert result["preflight_ok"] is True

    def test_invalid_id(self, ws_env):
        ws, _ws_dir = ws_env
        with pytest.raises(CliError) as exc:
            preflight_conversation(str(ws), "not-a-uuid", "claude")
        assert exc.value.exit_code == 2
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_INVALID_ID"

    def test_invalid_agent(self, ws_env):
        ws, _ws_dir = ws_env
        with pytest.raises(CliError) as exc:
            preflight_conversation(str(ws), CLAUDE_ID, "bash")
        assert exc.value.exit_code == 2
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_INVALID_AGENT"

    def test_not_found(self, ws_env):
        ws, _ws_dir = ws_env
        with pytest.raises(CliError) as exc:
            preflight_conversation(str(ws), CLAUDE_ID, "claude")
        assert exc.value.exit_code == 3
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_UNRESUMABLE"

    def test_agent_mismatch_not_found(self, ws_env):
        """A claude-only file must not satisfy a codex preflight."""
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        with pytest.raises(CliError) as exc:
            preflight_conversation(str(ws), CLAUDE_ID, "codex")
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_UNRESUMABLE"


# ---------------------------------------------------------------------------
# sanitize_title
# ---------------------------------------------------------------------------

class TestSanitizeTitle:
    def test_truncates_to_80_scalars(self):
        assert len(sanitize_title("字" * 300)) == TITLE_MAX_CHARS

    def test_strips_ansi_and_control_chars(self):
        out = sanitize_title("\x1b[31merr\x1b[0m\n\tmulti\rline\x07")
        assert out == "err multi line"  # \r separates like a newline (CRLF-safe)
        assert "\x1b" not in out and "\n" not in out

    def test_redacts_all_three_patterns(self):
        out = sanitize_title(
            "sk-abcdefghijklmnopqrstuv and Bearer abc.def and "
            "api_key: 'abcdefghijklmnop1234567'"
        )
        assert "[REDACTED]" in out
        assert "sk-abcdefghijklmnopqrstuv" not in out

    def test_empty_falls_back(self):
        assert sanitize_title("   \n\t ") == UNREADABLE_TITLE


class TestConversationRename:
    def test_rename_overrides_list_title(self, ws_env):
        from aisc.application.conversation import rename_conversation
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_single_user.jsonl")
        result = rename_conversation(str(ws), CODEX_ID, "codex", "我的排序任务")
        assert result["renamed"] is True
        assert result["title"] == "我的排序任务"
        entry = _by_id(list_conversations(str(ws)), CODEX_ID)
        assert entry["title"] == "我的排序任务"

    def test_rename_persists_across_calls(self, ws_env):
        from aisc.application.conversation import rename_conversation
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_single_user.jsonl")
        rename_conversation(str(ws), CLAUDE_ID, "claude", "renamed once")
        rename_conversation(str(ws), CLAUDE_ID, "claude", "renamed twice")
        entry = _by_id(list_conversations(str(ws)), CLAUDE_ID)
        assert entry["title"] == "renamed twice"

    def test_delete_clears_override(self, ws_env):
        from aisc.application.conversation import delete_conversation, rename_conversation
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_single_user.jsonl")
        rename_conversation(str(ws), CLAUDE_ID, "claude", "to be deleted")
        delete_conversation(str(ws), CLAUDE_ID, "claude")
        # Recreate the same conversation: no stale override may resurface.
        _install_claude(ws_dir, "claude_single_user.jsonl")
        entry = _by_id(list_conversations(str(ws)), CLAUDE_ID)
        assert entry["title"] == "Hello world test"

    def test_rename_empty_title_rejected(self, ws_env):
        from aisc.application.conversation import rename_conversation
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_single_user.jsonl")
        with pytest.raises(CliError) as exc:
            rename_conversation(str(ws), CLAUDE_ID, "claude", "   ")
        assert exc.value.exit_code == 2

    def test_rename_missing_conversation(self, ws_env):
        from aisc.application.conversation import rename_conversation
        ws, _ws_dir = ws_env
        with pytest.raises(CliError) as exc:
            rename_conversation(str(ws), CLAUDE_ID, "claude", "nope")
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_UNRESUMABLE"


# ---------------------------------------------------------------------------
# read (批 2 聊天式 UI): normalized rendering stream
# ---------------------------------------------------------------------------

class TestConversationRead:
    def test_markdown_rejects_rewritten_prefix_even_when_file_grows(self, ws_env):
        from aisc.application.conversation import conversation_markdown
        ws, root = ws_env
        _install_claude(root, "claude_normal.jsonl")
        path = next((root / "claude").rglob("*.jsonl"))
        document = json.dumps({"type": "user", "message": {"content": "a" * 300000}}) + "\n"
        path.write_text(document, encoding="utf8")
        first = conversation_markdown(str(ws), CLAUDE_ID, "claude", "start")
        path.write_text(document.replace("a" * 300000, "b" * 300000) + document, encoding="utf8")
        with pytest.raises(CliError, match="changed"):
            conversation_markdown(str(ws), CLAUDE_ID, "claude", first["next"])

    def test_markdown_pages_preserve_long_content_and_initial_end(self, ws_env):
        from aisc.application.conversation import conversation_markdown
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        path = next((ws_dir / "codex" / "sessions").rglob("*.jsonl"))
        text = "开头" + "测" * 300_000 + "结尾"
        message = {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                   "content": [{"type": "output_text", "text": text}]}}
        path.write_text(json.dumps(message, ensure_ascii=False) + "\n", encoding="utf-8")
        first = conversation_markdown(str(ws), CODEX_ID, "codex", "start")
        assert first["next"]
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(message) + "\n")
        last = conversation_markdown(str(ws), CODEX_ID, "codex", first["next"])
        assert last["next"] is None
        assert (first["markdown"] + last["markdown"]).count(text) == 1

    def test_injected_skill_is_available_as_a_collapsible_activity(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        path = next((ws_dir / "codex" / "sessions").rglob("*.jsonl"))
        text = "<skill>\n<name>office-hours</name>\n<body>skill body</body>\n</skill>"
        row = {"type": "response_item", "payload": {"type": "message", "role": "user",
               "content": [{"type": "input_text", "text": text}]}}
        path.write_text(json.dumps(row) + "\n", encoding="utf-8")
        item, = self._read(ws)["messages"]
        assert (item["kind"], item["name"], item["text"]) == ("skill", "office-hours", text)

    def test_codex_native_index_wins_over_a_newer_duplicate_copy(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        original = next((ws_dir / "codex" / "sessions").rglob("*.jsonl"))
        duplicate = original.with_name(f"rollout-2026-11-19T00-00-00-{CODEX_ID}.jsonl")
        row = {"type": "response_item", "payload": {"type": "message", "role": "user",
               "content": [{"type": "input_text", "text": "stale copied transcript"}]}}
        duplicate.write_text(json.dumps(row) + "\n", encoding="utf-8")
        os.utime(duplicate, (original.stat().st_mtime + 60,) * 2)
        database = sqlite3.connect(ws_dir / "codex" / "state_5.sqlite")
        database.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT)")
        # Native paths refer to the container mount, not the Windows host path.
        indexed = "/root/.codex/" + original.relative_to(ws_dir / "codex").as_posix()
        database.execute("INSERT INTO threads VALUES (?, ?)", (CODEX_ID, indexed))
        database.commit()
        database.close()
        result = self._read(ws)
        assert result["messages"][0]["text"] == "test"
        assert _by_id(list_conversations(str(ws)), CODEX_ID)["title"] == "test"

    def test_unreadable_native_index_keeps_imported_transcripts_available(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        (ws_dir / "codex" / "state_5.sqlite").write_bytes(b"not a sqlite database")
        assert self._read(ws)["messages"][0]["text"] == "test"

    @pytest.mark.parametrize("agent", ["codex", "claude"])
    def test_multimodal_blocks_survive_projection(self, ws_env, agent):
        ws, ws_dir = ws_env
        image = "data:image/png;base64,aGVsbG8="
        if agent == "codex":
            _install_codex(ws_dir, "codex_normal.jsonl")
            path = next((ws_dir / "codex").rglob("*.jsonl"))
            row = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "看看这张图"},
                {"type": "input_image", "image_url": image},
                {"type": "input_file", "filename": "报告.pdf", "file_url": "reports/a.pdf"}]}}
        else:
            _install_claude(ws_dir, "claude_normal.jsonl")
            path = next((ws_dir / "claude").rglob("*.jsonl"))
            row = {"type": "user", "message": {"content": [
                {"type": "text", "text": "看看这张图"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "aGVsbG8="}},
                {"type": "document", "source": {"type": "url", "url": "reports/a.pdf"}, "title": "报告.pdf"}]}}
        path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
        data = self._read(ws, CODEX_ID if agent == "codex" else CLAUDE_ID, agent)
        blocks = data["messages"][0]["attachments"]
        assert blocks[0]["kind"] == "image" and blocks[0]["url"] == image
        assert blocks[1]["name"] == "报告.pdf" and blocks[1]["url"] == "reports/a.pdf"

    def test_codex_commentary_and_custom_tools_are_preserved(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        path = next((ws_dir / "codex").rglob("*.jsonl"))
        payloads = [
            {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "正在检查"}]},
            {"type": "custom_tool_call", "call_id": "c", "name": "apply_patch", "input": "patch"},
            {"type": "custom_tool_call_output", "call_id": "c", "output": [
                {"type": "input_text", "text": "Command completed"},
                {"type": "input_text", "text": "蓝色雨伞 7391"}]},
            {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": "x" * 12000}]},
        ]
        path.write_text("\n".join(json.dumps({"type": "response_item", "payload": p}) for p in payloads), encoding="utf-8")
        data = self._read(ws)
        assert data["messages"][0]["phase"] == "commentary"
        assert data["messages"][1]["kind"] == "tool_use"
        assert data["messages"][1]["result"] == "Command completed\n\n蓝色雨伞 7391"
        assert len(data["messages"][-1]["text"]) == 12000

    def _read(self, ws, conv_id=CODEX_ID, agent="codex", **kw):
        from aisc.application.conversation import read_conversation
        return read_conversation(str(ws), conv_id, agent, **kw)

    def test_codex_stream_shape(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        data = self._read(ws)
        assert data["schema"] == "aisc.conversation-read/v1"
        assert data["agent"] == "codex"
        assert data["total"] == len(data["messages"])
        assert [m["ordinal"] for m in data["messages"]] == list(range(data["total"]))
        roles = [(m["role"], m["kind"]) for m in data["messages"]]
        # user → reasoning → tool_use(result merged) → reasoning → assistant
        assert roles == [
            ("user", "message"),
            ("assistant", "reasoning"),
            ("assistant", "tool_use"),
            ("assistant", "reasoning"),
            ("assistant", "message"),
        ]
        call = data["messages"][2]
        assert call["name"] == "exec_command"
        assert "result" in call and "Output:" in call["result"]
        assert call["text"].startswith("{")  # serialized arguments
        assert data["messages"][0]["text"] == "test"
        assert data["degraded_reason"] is None

    def test_claude_stream_shape(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        data = self._read(ws, CLAUDE_ID, "claude")
        roles = [(m["role"], m["kind"]) for m in data["messages"]]
        assert roles == [("assistant", "message")]  # SDK init omitted

    def test_claude_slash_command_and_compact_summary_are_split(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        path = next((ws_dir / "claude").rglob("*.jsonl"))
        rows = [
            {"type": "user", "message": {"role": "user", "content":
                "<command-name>/office-hours</command-name>\n"
                "<command-message>office-hours</command-message>\n"
                "<command-args>核对数据</command-args>"}},
            {"type": "user", "message": {"role": "user", "content":
                "Base directory for this skill: /root/skills/office-hours\n\n<body>skill</body>"}},
            {"type": "user", "message": {"role": "user", "content":
                "<command-name>/compact</command-name>\n"
                "<command-message>compact</command-message>\n"
                "<command-args></command-args>"}},
            {"type": "user", "isCompactSummary": True,
             "message": {"role": "user", "content":
                "This session is being continued from a previous conversation."}},
        ]
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        data = self._read(ws, CLAUDE_ID, "claude")
        # D-81: the user question retains both the command and arguments.
        assert [(m["role"], m["kind"]) for m in data["messages"]] == [
            ("user", "command"),
            ("user", "skill"),
            ("user", "command"),
            ("assistant", "compact"),
        ]
        assert data["messages"][0]["text"] == "/office-hours 核对数据"
        assert data["messages"][0]["input"]["arguments"] == "核对数据"
        assert data["messages"][2]["text"] == "/compact"
        assert data["messages"][3]["text"].startswith("This session is being continued")

    def test_codex_compacted_summary_is_not_a_user_message(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        path = next((ws_dir / "codex").rglob("*.jsonl"))
        row = {"type": "compacted", "payload": {"message":
            "Another language model started to solve this problem and produced a summary."}}
        path.write_text(json.dumps(row) + "\n", encoding="utf-8")
        data = self._read(ws)
        assert [(m["role"], m["kind"]) for m in data["messages"]] == [("assistant", "compact")]

    def test_claude_compact_summary_accepts_block_list_and_drops_blank(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        path = next((ws_dir / "claude").rglob("*.jsonl"))
        rows = [
            {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": [
                {"type": "text", "text": "第一段"},
                {"type": "text", "text": "第二段"}]}},
            {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "   "}},
        ]
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
        data = self._read(ws, CLAUDE_ID, "claude")
        assert [(m["role"], m["kind"]) for m in data["messages"]] == [("assistant", "compact")]
        assert data["messages"][0]["text"] == "第一段\n\n第二段"

    def test_tail_and_before_pagination(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        full = self._read(ws)
        assert full["total"] == 5
        tail = self._read(ws, tail=2)
        assert [m["ordinal"] for m in tail["messages"]] == [3, 4]
        assert tail["start"] == 3
        page = self._read(ws, tail=2, before=3)
        assert [m["ordinal"] for m in page["messages"]] == [1, 2]
        assert page["start"] == 1
        head = self._read(ws, tail=2, before=0)
        assert head["messages"] == [] and head["start"] == 0

    def test_corrupted_tail_degrades_but_reads(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_corrupted_tail.jsonl")
        data = self._read(ws)
        assert data["malformed_lines"] > 0
        assert data["degraded_reason"] == "malformed"
        assert data["total"] > 0

    def test_tool_cap_marks_truncation_in_text(self, ws_env):
        ws, ws_dir = ws_env
        _install_codex(ws_dir, "codex_normal.jsonl")
        data = self._read(ws)
        call = data["messages"][2]
        assert call["result"].endswith("字符]") or len(call["result"]) <= 32000

    def test_missing_and_invalid_inputs(self, ws_env):
        ws, _ws_dir = ws_env
        with pytest.raises(CliError) as exc:
            self._read(ws)
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_UNRESUMABLE"
        with pytest.raises(CliError) as exc:
            self._read(ws, conv_id="not-a-uuid")
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_INVALID_ID"
        with pytest.raises(CliError) as exc:
            self._read(ws, agent="bash")
        assert exc.value.error_code == "AISC_ERR_CONVERSATION_INVALID_AGENT"


class TestParentThreadTree:
    """b8 R3: codex subagent rollouts carry parent linkage; claude has none.

    Real-world shape (2026-10-14 live spawn probe, codex rollout v1):
    - child session_meta: thread_source="subagent",
      source.subagent.thread_spawn.parent_thread_id=<parent thread id>;
    - top-level sessions: thread_source="user";
    - child payload.session_id inherits the PARENT id, but the scanner's
      conversation id comes from the FILENAME (child thread id).
    """

    PARENT_ID = "01a1384e-819d-75c0-a6c5-e7c12d9a45b0"
    CHILD_ID = "01a1384e-94b7-7012-8cd2-f1afa3dfbc76"

    @staticmethod
    def _write_rollout(path, thread_id, thread_source="user", parent_id=None):
        payload = {"session_id": thread_id, "id": thread_id,
                   "thread_source": thread_source}
        if thread_source == "subagent":
            payload["source"] = {"subagent": {"thread_spawn": {
                "parent_thread_id": parent_id, "depth": 1,
                "agent_nickname": "Ohm"}}}
        meta = {"timestamp": "2026-10-14T02:47:11.000Z",
                "type": "session_meta", "payload": payload}
        user = {"timestamp": "2026-10-14T02:47:12.000Z",
                "type": "response_item",
                "payload": {"type": "message", "role": "user",
                            "content": [{"type": "input_text",
                                         "text": "hello"}]}}
        path.write_text(json.dumps(meta) + "\n" + json.dumps(user) + "\n",
                        encoding="utf-8")

    def test_codex_history_base_fork_carries_parent_thread_id(self, ws_env):
        ws, ws_dir = ws_env
        dest = ws_dir / "codex" / "sessions" / "2026" / "10" / "14"
        dest.mkdir(parents=True)
        self._write_rollout(
            dest / f"rollout-2026-10-14T02-47-11-{self.PARENT_ID}.jsonl",
            self.PARENT_ID, "user")
        fork_path = dest / f"rollout-2026-10-14T02-47-16-{self.CHILD_ID}.jsonl"
        payload = {"session_id": self.CHILD_ID, "id": self.CHILD_ID,
                   "thread_source": "user",
                   "history_base": {"thread_id": self.PARENT_ID}}
        meta = {"timestamp": "2026-10-14T02:47:16.000Z",
                "type": "session_meta", "payload": payload}
        user = {"timestamp": "2026-10-14T02:47:17.000Z",
                "type": "response_item",
                "payload": {"type": "message", "role": "user",
                            "content": [{"type": "input_text", "text": "fork"}]}}
        fork_path.write_text(json.dumps(meta) + "\n" + json.dumps(user) + "\n", encoding="utf-8")
        result = list_conversations(str(ws))
        by_id = {e["conversation_id"]: e for e in result["conversations"]}
        assert by_id[self.CHILD_ID]["parent_thread_id"] == self.PARENT_ID

    def test_codex_subagent_carries_parent_thread_id(self, ws_env):
        ws, ws_dir = ws_env
        dest = ws_dir / "codex" / "sessions" / "2026" / "10" / "14"
        dest.mkdir(parents=True)
        self._write_rollout(
            dest / f"rollout-2026-10-14T02-47-11-{self.PARENT_ID}.jsonl",
            self.PARENT_ID, "user")
        self._write_rollout(
            dest / f"rollout-2026-10-14T02-47-16-{self.CHILD_ID}.jsonl",
            self.CHILD_ID, "subagent", self.PARENT_ID)
        result = list_conversations(str(ws))
        by_id = {e["conversation_id"]: e for e in result["conversations"]}
        assert by_id[self.CHILD_ID]["parent_thread_id"] == self.PARENT_ID
        assert by_id[self.PARENT_ID]["parent_thread_id"] is None

    def test_codex_head_scan_still_carries_parent(self, ws_env):
        """Oversized files are head-scanned; the meta line is line 1, so the
        linkage must survive head_only mode."""
        ws, ws_dir = ws_env
        dest = ws_dir / "codex" / "sessions" / "2026" / "10" / "14"
        dest.mkdir(parents=True)
        target = dest / f"rollout-2026-10-14T02-47-16-{self.CHILD_ID}.jsonl"
        self._write_rollout(target, self.CHILD_ID, "subagent", self.PARENT_ID)
        with target.open("a", encoding="utf-8") as fh:
            filler = {"timestamp": "2026-10-14T02:47:13.000Z",
                      "type": "response_item",
                      "payload": {"type": "message", "role": "assistant",
                                  "content": [{"type": "output_text",
                                               "text": "x" * 4096}]}}
            while target.stat().st_size <= MAX_JSONL_BYTES + 1024:
                fh.write(json.dumps(filler) + "\n")
        result = list_conversations(str(ws))
        by_id = {e["conversation_id"]: e for e in result["conversations"]}
        assert by_id[self.CHILD_ID]["parent_thread_id"] == self.PARENT_ID
        assert by_id[self.CHILD_ID]["resumable"] is True

    def test_claude_resumed_file_carries_parent_thread_id(self, ws_env):
        ws, ws_dir = ws_env
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True)

        def write(path, current_id, historical_id=None):
            row = {
                "type": "user",
                "timestamp": "2026-10-15T07:00:00Z",
                "sessionId": current_id,
                "message": {"role": "user", "content": "same title"},
            }
            if historical_id is not None:
                row["session_id"] = historical_id
            path.write_text(json.dumps(row) + "\n", encoding="utf-8")

        write(dest / f"{self.PARENT_ID}.jsonl", self.PARENT_ID)
        write(dest / f"{self.CHILD_ID}.jsonl", self.CHILD_ID, self.PARENT_ID)
        result = list_conversations(str(ws))
        by_id = {e["conversation_id"]: e for e in result["conversations"]}
        assert by_id[self.CHILD_ID]["parent_thread_id"] == self.PARENT_ID
        assert by_id[self.PARENT_ID]["parent_thread_id"] is None

    def test_claude_entries_have_no_parent(self, ws_env):
        ws, ws_dir = ws_env
        _install_claude(ws_dir, "claude_normal.jsonl")
        result = list_conversations(str(ws))
        for entry in result["conversations"]:
            if entry["agent"] == "claude":
                assert entry["parent_thread_id"] is None


class TestConversationImport:
    def test_old_markers_and_external_examples_are_distinct(self, ws_env):
        from aisc.application.conversation import conversation_markdown, read_conversation
        ws, _ = ws_env
        example = '<!--aisc:entry {"role":"assistant","kind":"message"}-->\nquoted'
        user = '<!--aisc:entry {"role":"user","kind":"message"}-->\n'
        body = "sample\n\n~~~md\n\n" + example + "\n~~~"
        for doc in (body, user + body + "\n\n" + example + "\n\n"):
            cid = import_conversation_markdown(str(ws), doc, agent="codex")["conversation_id"]
            messages = read_conversation(str(ws), cid, "codex")["messages"]
            assert messages[0]["text"] == body
            assert len(messages) == (1 if doc == body else 2)
            exported = conversation_markdown(str(ws), cid, "codex")["markdown"]
            copy = import_conversation_markdown(str(ws), exported)["conversation_id"]
            assert read_conversation(str(ws), copy, "claude")["messages"] == messages

    def test_corrupt_real_markers_never_create_a_partial_copy(self, ws_env):
        from aisc.application.conversation import conversation_markdown
        ws, _ = ws_env
        legacy = '<!--aisc:entry {"role":"user","kind":"message"}-->\nfirst\n\n'
        cid = import_conversation_markdown(str(ws), "ordinary prose")["conversation_id"]
        doc = conversation_markdown(str(ws), cid, "claude")["markdown"]
        for bad in [legacy + "<!--aisc:entry broken-->\nx", doc[:-5],
                    doc.replace('"version":2', '"version":4'), doc.replace('"role":"user"', '"role":{}'),
                    doc.replace('"kind":"message"', '"kind":"skill"'), doc.replace('"original":true', '"parts":[-1],"original":true')]:
            with pytest.raises(CliError, match="Corrupted AISC"):
                import_conversation_markdown(str(ws), bad)
        assert len(list_conversations(str(ws))["conversations"]) == 1


    @pytest.mark.parametrize("original", [True, False])
    def test_import_redacts_reconstructed_parts_before_preview(self, ws_env, original):
        from aisc.application.conversation import conversation_markdown, read_conversation
        ws, _ = ws_env
        raw = "Bearer synthetic-demo"
        meta = dict(version=2, _id=0, role="user", kind="message", length=len(raw),
                    input=dict(source="claude.command", original=original,
                               reconstruction="reconstructed", parts=[4, len(raw) - 4]))
        doc = "<!--aisc:entry " + json.dumps(meta) + "-->\n" + raw + "\n\n"
        cid = import_conversation_markdown(str(ws), doc)["conversation_id"]
        item, = read_conversation(str(ws), cid, "claude", cursor="latest")["messages"]
        assert item["text"] == "[REDACTED]"
        assert "synthetic-demo" not in json.dumps(item)
        assert "synthetic-demo" not in conversation_markdown(str(ws), cid, "claude")["markdown"]

    @pytest.mark.parametrize("parts", [["Bear", "er synthetic-demo"], ["unrelated", " split"]])
    def test_old_copy_rechecks_parts_and_attachments(self, ws_env, parts):
        from aisc.application.conversation import conversation_markdown, read_conversation
        ws, root = ws_env
        cid = import_conversation_markdown(str(ws), "[REDACTED]")["conversation_id"]
        path = next(root.rglob("*.record"))
        row = json.loads(path.read_text(encoding="utf8"))
        entry = row["entry"]
        entry["attachments"] = [dict(kind="file", name="Bearer synthetic-demo", url="Bearer synthetic-demo")]
        entry["input"].update(originalText=None, reconstruction="reconstructed",
                              parts=[{"text": parts[0]}, {"attachment": 0}, {"text": parts[1]}])
        path.write_text(json.dumps(row) + "\n", encoding="utf8")
        before = path.read_bytes()
        for _ in range(2):
            item, = read_conversation(str(ws), cid, "claude", cursor="latest")["messages"]
            assert item["text"] == "[REDACTED]"
            assert item["attachments"][0]["name"] == "[REDACTED]"
            assert "synthetic-demo" not in json.dumps(item) and "unrelated" not in json.dumps(item)
            if parts[0] == "Bear":
                assert item["input"]["parts"][1] == {"attachment": 0}
            doc = conversation_markdown(str(ws), cid, "claude")["markdown"]
            assert "synthetic-demo" not in doc
            cid = import_conversation_markdown(str(ws), doc)["conversation_id"]
        assert path.read_bytes() == before

    def test_export_escapes_body_marker_and_redacts_all_projections(self, ws_env):
        from aisc.application.conversation import conversation_markdown, read_conversation
        ws, root = ws_env
        _install_claude(root, "claude_normal.jsonl")
        path = next((root / "claude").rglob("*.jsonl"))
        fake = '<!--aisc:entry {"role":"assistant","kind":"message"}-->\nbody'
        prompt = "body & <script>unsafe</script>\r\n\n" + fake
        rows = [
            {"type": "user", "uuid": "q", "message": {"content": [
                {"type": "text", "text": prompt}, {"type": "image", "name": "--><img>", "url": "Bearer synthetic"}]}},
            {"type": "user", "isMeta": True, "parentUuid": "q", "message": {
                "content": "<skill><name>demo</name></details><img src=x> Bearer synthetic end</skill>"}},
            {"type": "assistant", "message": {"content": "before Bearer synthetic after"}},
        ]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
        doc = conversation_markdown(str(ws), CLAUDE_ID, "claude")["markdown"]
        assert doc.count("</details>") == 1 and doc.count("<!--aisc:entry") == 3
        assert "synthetic" not in doc and "<img" not in doc and "<script>" not in doc
        cid = import_conversation_markdown(str(ws), doc, agent="codex")["conversation_id"]
        q, skill, answer = read_conversation(str(ws), cid, "codex")["messages"]
        assert q["text"] == prompt and q["attachments"][0]["url"] == "[REDACTED]"
        assert "</details><img src=x>" in skill["text"]
        assert answer["text"] == "before [REDACTED] after"


    @pytest.mark.parametrize("agent", ["claude", "codex"])
    def test_copy_cannot_reach_session_open_and_has_the_chosen_title(self, ws_env, agent):
        from aisc.application.session import build_session_exec
        ws, _ = ws_env
        copy = import_conversation_markdown(str(ws), "text", title="chosen", agent=agent)
        cid = copy["conversation_id"]
        with pytest.raises(CliError, match="read-only"):
            build_session_exec(CLAUDE_ID, CLAUDE_ID, agent, None, None, cid, workspace=str(ws))
        assert _by_id(list_conversations(str(ws)), cid)["title"] == "chosen"

    def test_legacy_and_v2_markers_reject_invalid_attachments_and_null_flags(self, ws_env):
        from aisc.application.conversation import conversation_markdown
        ws, _ = ws_env
        cid = import_conversation_markdown(str(ws), "text")["conversation_id"]
        doc = conversation_markdown(str(ws), cid, "claude")["markdown"]
        for bad in [doc.replace('"version":2', '"version":2,"null":true'),
                    doc.replace('"version":2', '"version":2,"attachments":{}'),
                    doc.replace('"version":2', '"version":2,"version":2'),
                    '<!--aisc:entry {"role":"user","kind":"message","attachments":[{}]}-->\ntest\n\n']:
            with pytest.raises(CliError, match="Corrupted AISC"):
                import_conversation_markdown(str(ws), bad)


    @pytest.mark.parametrize("agent", ["claude", "codex"])
    def test_imported_copy_is_readable_managed_and_never_resumable(self, ws_env, agent):
        from aisc.application.conversation import read_conversation
        ws, ws_dir = ws_env
        text = "<command-name>/example</command-name>\n\nBearer synthetic-value"
        cid = import_conversation_markdown(str(ws), text, agent=agent)["conversation_id"]
        item = _by_id(list_conversations(str(ws)), cid)
        assert item["resumable"] is False
        assert not list((ws_dir / agent).rglob("*.jsonl"))
        with pytest.raises(CliError, match="read-only"):
            preflight_conversation(str(ws), cid, agent)
        rename_conversation(str(ws), cid, agent, "copy")
        assert _by_id(list_conversations(str(ws)), cid)["title"] == "copy"
        msg, = read_conversation(str(ws), cid, agent, cursor="latest")["messages"]
        assert msg["text"] == "<command-name>/example</command-name>\n\n[REDACTED]"
        delete_conversation(str(ws), cid, agent)
        assert not list_conversations(str(ws))["conversations"]

    def test_imports_markdown_as_unfiled_claude_conversation(self, ws_env):
        ws, ws_dir = ws_env
        imported = import_conversation_markdown(str(ws), "# Hello\n\nSome body text")
        assert imported["agent"] == "claude"
        assert imported["conversation_id"]
        entry = _by_id(list_conversations(str(ws)), imported["conversation_id"])
        assert entry["agent"] == "claude"
        # title derives from the first user message
        assert "Hello" in entry["title"]
        assert not (ws_dir / "claude" / "projects").exists()

    def test_rejects_empty_markdown(self, ws_env):
        ws, _ = ws_env
        with pytest.raises(CliError):
            import_conversation_markdown(str(ws), "   \n ")

    def test_corrupted_turn_marker_is_rejected(self, ws_env):
        """A marker whose JSON does not parse must fail loud, not silently
        degrade to the b17 single-user-turn fallback (which would export the
        raw comment as visible body text)."""
        ws, ws_dir = ws_env
        markdown = '<!--aisc:entry {"role": "user", "kind": "message",}-->\nhello\n'
        with pytest.raises(CliError) as excinfo:
            import_conversation_markdown(str(ws), markdown)
        assert excinfo.value.exit_code == 2
        assert not list((ws_dir / "claude" / "projects").rglob("*.jsonl"))

    def test_marker_without_parsable_payload_is_rejected(self, ws_env):
        """Detecting the ``aisc:entry`` prefix is not enough: a mangled marker
        (no JSON object) is still corruption, not plain Markdown."""
        ws, ws_dir = ws_env
        with pytest.raises(CliError):
            import_conversation_markdown(
                str(ws), "<!--aisc:entry broken-marker-->\nhello\n")
        assert not list((ws_dir / "claude" / "projects").rglob("*.jsonl"))

    def test_plain_markdown_without_markers_keeps_single_turn_fallback(self, ws_env):
        """No marker at all remains the legitimate b17 external-import path."""
        from aisc.application.conversation import read_conversation
        ws, _ = ws_env
        imported = import_conversation_markdown(str(ws), "# Notes\n\nbody")
        messages = read_conversation(
            str(ws), imported["conversation_id"], "claude")["messages"]
        assert len(messages) == 1
        assert messages[0]["role"] == "user"
        assert messages[0]["text"] == "# Notes\n\nbody"


# ---------------------------------------------------------------------------
# b24 (D-7 补): export → import round-trip. The exported Markdown is the
# user-facing record only — AISC-internal annotations (source id header,
# per-message role/name/timestamp headings, machine-only tool fences) are
# stripped. Re-importing must reproduce the same visible content.
# ---------------------------------------------------------------------------

class TestMarkdownRoundTrip:
    @pytest.mark.parametrize("source", ["claude", "codex"])
    @pytest.mark.parametrize("target", ["claude", "codex"])
    def test_paged_two_rounds_preserve_input_ownership(self, ws_env, source, target):
        from aisc.application.conversation import conversation_markdown, read_conversation
        ws, root = ws_env
        args = "参数\n  " + "字" * 270000 + "end"
        skill = "<skill>\n<name>demo</name>\n<body>archived</body>\n</skill>"
        if source == "claude":
            _install_claude(root, "claude_normal.jsonl")
            cid = CLAUDE_ID
            rows = [
                {"type": "user", "uuid": "q", "message": {"content": "<command-name>/demo</command-name>"}},
                {"type": "user", "parentUuid": "q", "message": {"content": f"<command-args>{args}</command-args>"}},
                {"type": "user", "uuid": "s", "parentUuid": "q", "isMeta": True, "message": {"content": skill}},
                {"type": "user", "message": {"content": [
                    {"type": "text", "text": "before"}, {"type": "image", "url": "a.png"},
                    {"type": "text", "text": "after"}]}},
            ]
        else:
            _install_codex(root, "codex_normal.jsonl")
            cid = CODEX_ID
            rows = [
                {"type": "event_msg", "payload": {"type": "user_message", "message_id": "q",
                    "message": "[$demo](/sample/SKILL.md) " + args, "command": "/demo", "arguments": args}},
                {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "parent_id": "q", "content": skill}},
                {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
                    {"type": "input_text", "text": "before"}, {"type": "input_image", "image_url": "a.png"},
                    {"type": "input_text", "text": "after"}]}},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                    "phase": "final_answer", "content": [{"type": "output_text", "text": "done"}]}},
            ]
        path = next((root / source).rglob("*.jsonl"))
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf8")
        original = path.read_bytes()
        expected = read_conversation(str(ws), cid, source)["messages"]
        assert expected[0]["input"]["skills"] == [{"name": "demo", "ordinal": 1}]
        assert expected[2]["input"]["parts"][1] == {"attachment": 0}
        engine = source
        for dest in (target, source):
            pages, cursor = [], "start"
            while cursor:
                page = conversation_markdown(str(ws), cid, engine, cursor)
                assert len(page["markdown"]) <= 256000
                pages.append(page["markdown"])
                cursor = page["next"]
            document = "".join(pages)
            assert len(pages) >= 2 and document.count(args) == 1
            assert document.count("<details>") == document.count("archived") == 1
            assert max(len(line) for line in document.splitlines() if line.startswith("<!--aisc:entry")) < 1000
            cid = import_conversation_markdown(str(ws), document, agent=dest)["conversation_id"]
            engine = dest
            assert read_conversation(str(ws), cid, engine)["messages"] == expected
            first = read_conversation(str(ws), cid, engine, cursor="latest")["messages"]
            assert first[1]["kind"] == "skill" and first[1]["text"] == ""
            assert first[0]["input"]["skills"] == [{"name": "demo", "ordinal": first[1]["ordinal"]}]
        assert path.read_bytes() == original

    @staticmethod
    def _install_roundtrip(ws_dir: Path) -> None:
        rows = [
            {"type": "user", "timestamp": "2026-08-29T08:37:50.572Z",
             "message": {"role": "user", "content": [
                 {"type": "text", "text": "请帮我修复导出"}]}},
            {"type": "assistant", "timestamp": "2026-08-29T08:37:51.000Z",
             "message": {"role": "assistant", "content": [
                 {"type": "text", "text": "开始处理"},
                 {"type": "tool_use", "id": "tool-1", "name": "Read",
                  "input": {"path": "a.py"}}]}},
            {"type": "user", "timestamp": "2026-08-29T08:37:52.000Z",
             "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "tool-1",
                  "content": "print('hi')"}]}},
            {"type": "assistant", "timestamp": "2026-08-29T08:37:53.000Z",
             "message": {"role": "assistant", "content": [
                 {"type": "text", "text": "## 结论\n\n导出已修复。"}]}},
            {"type": "user", "timestamp": "2026-08-29T08:37:54.000Z",
             "message": {"role": "user", "content": [
                 {"type": "text", "text": "谢谢"},
                 {"type": "image", "source": {"type": "base64",
                  "media_type": "image/png", "data": "aGVsbG8="}}]}},
        ]
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"{CLAUDE_ID}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )

    @staticmethod
    def _strip_markers(text: str) -> str:
        """D-21 turn markers are invisible HTML comments; drop them to inspect
        what an ordinary Markdown viewer would show."""
        import re
        return re.sub(r"<!--aisc:entry \{.*\}-->\n", "", text)

    @staticmethod
    def _stream_shape(messages: list) -> list:
        return [(m["role"], m["kind"], m["text"], m.get("name"),
                 m.get("call_id"), m.get("result")) for m in messages]

    def test_export_strips_visible_internal_records_and_import_reproduces_stream(self, ws_env):
        from aisc.application.conversation import (
            conversation_markdown,
            read_conversation,
        )
        ws, ws_dir = ws_env
        self._install_roundtrip(ws_dir)

        exported = conversation_markdown(str(ws), CLAUDE_ID, "claude")["markdown"]
        visible = self._strip_markers(exported)

        # No AISC-internal annotations leak into the visible Markdown.
        assert CLAUDE_ID not in visible
        assert not visible.lstrip().startswith("# claude")
        assert "2026-08-29T08:37:" not in visible
        assert "```" not in visible
        assert [line for line in visible.splitlines()
                if line.startswith(("## user ·", "## assistant ·", "## tool ·"))] == []

        # Every user-visible body survives, in transcript order.
        bodies = [
            "请帮我修复导出",
            "开始处理",
            "a.py",
            "print('hi')",
            "## 结论",
            "导出已修复。",
            "谢谢",
        ]
        positions = []
        for text in bodies:
            assert text in visible, f"missing user-visible content: {text!r}"
            positions.append(visible.index(text))
        assert positions == sorted(positions)

        before = read_conversation(str(ws), CLAUDE_ID, "claude")["messages"]

        # Re-import: rebuild the normalized stream (turns + kinds), not one
        # flattened user turn (D-21 full fidelity).
        imported = import_conversation_markdown(str(ws), exported)
        after = read_conversation(str(ws), imported["conversation_id"], "claude")["messages"]
        assert self._stream_shape(after) == self._stream_shape(before)
        assert before[-1]["attachments"] == after[-1]["attachments"]

        # Multi-turn user boundaries survive the round-trip.
        assert [m["text"] for m in after if m["role"] == "user" and m["kind"] == "message"] == [
            "请帮我修复导出", "谢谢",
        ]

        # Re-exporting the imported record is stable.
        again = conversation_markdown(
            str(ws), imported["conversation_id"], "claude")["markdown"]
        assert again.strip() == exported.strip()

    def test_export_keeps_attachments_visible_and_marker_roundtrips(self, ws_env):
        """b24 visible body plus b29 hidden marker: an ordinary Markdown reader
        sees ``label: url``; the marker still drives machine round-trip."""
        from aisc.application.conversation import (
            conversation_markdown,
            read_conversation,
        )
        ws, ws_dir = ws_env
        self._install_roundtrip(ws_dir)

        exported = conversation_markdown(str(ws), CLAUDE_ID, "claude")["markdown"]
        visible = self._strip_markers(exported)
        assert "image: data:image/png;base64,aGVsbG8=" in visible

        before = read_conversation(str(ws), CLAUDE_ID, "claude")["messages"]
        imported = import_conversation_markdown(str(ws), exported)
        after = read_conversation(
            str(ws), imported["conversation_id"], "claude")["messages"]
        # The visible attachment line is presentation only: it must not leak
        # into the rebuilt text, and the marker keeps the attachment.
        assert self._stream_shape(after) == self._stream_shape(before)
        assert after[-1]["attachments"] == before[-1]["attachments"]

    def test_export_attachment_path_is_absolute_normalized_and_roundtrips(self, ws_env):
        """D-21: a bare filename becomes an absolute normalized link in the
        visible Markdown, while the hidden marker keeps the original value."""
        import os

        from aisc.application.conversation import (
            conversation_markdown,
            read_conversation,
        )
        ws, ws_dir = ws_env
        rows = [{"type": "user", "timestamp": "2026-08-29T08:40:00.000Z",
                 "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": "tool-1",
                      "content": [{"type": "file", "path": "out/report.pdf",
                                   "name": "报告"}]}]}}]
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"{CLAUDE_ID}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )

        exported = conversation_markdown(str(ws), CLAUDE_ID, "claude")["markdown"]
        visible = self._strip_markers(exported)
        absolute = os.path.normpath(os.path.join(str(ws), "out/report.pdf")).replace("\\", "/")
        assert f"报告: {absolute}" in visible

        before = read_conversation(str(ws), CLAUDE_ID, "claude")["messages"]
        imported = import_conversation_markdown(str(ws), exported)
        after = read_conversation(
            str(ws), imported["conversation_id"], "claude")["messages"]
        assert self._stream_shape(after) == self._stream_shape(before)
        assert after[-1]["attachments"] == before[-1]["attachments"]

    def test_attachment_line_leaves_urls_untouched(self, ws_env):
        from aisc.application.conversation import _attachment_line
        ws, _ = ws_env
        assert _attachment_line({"name": "web", "url": "https://example.com/a"},
                                str(ws)) == "web: https://example.com/a"
        assert _attachment_line({"name": "img", "url": "data:image/png;base64,AA"},
                                str(ws)) == "img: data:image/png;base64,AA"

    def test_roundtrip_preserves_multi_turn_user_assistant_boundaries(self, ws_env):
        from aisc.application.conversation import (
            conversation_markdown,
            read_conversation,
        )
        ws, ws_dir = ws_env
        turns = [
            ("第一问", "第一答"),
            ("第二问", "第二答"),
            ("第三问", "第三答"),
        ]
        rows = []
        for user_text, assistant_text in turns:
            rows.append({"type": "user", "timestamp": "2026-08-29T09:00:00.000Z",
                         "message": {"role": "user", "content": [
                             {"type": "text", "text": user_text}]}})
            rows.append({"type": "assistant", "timestamp": "2026-08-29T09:00:01.000Z",
                         "message": {"role": "assistant", "content": [
                             {"type": "text", "text": assistant_text}]}})
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"{CLAUDE_ID}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )

        before = read_conversation(str(ws), CLAUDE_ID, "claude")["messages"]
        exported = conversation_markdown(str(ws), CLAUDE_ID, "claude")["markdown"]
        imported = import_conversation_markdown(str(ws), exported)
        after = read_conversation(str(ws), imported["conversation_id"], "claude")["messages"]

        assert self._stream_shape(after) == self._stream_shape(before)
        assert [(m["role"], m["text"]) for m in after] == [
            ("user", "第一问"), ("assistant", "第一答"),
            ("user", "第二问"), ("assistant", "第二答"),
            ("user", "第三问"), ("assistant", "第三答"),
        ]
        # The imported record is a normal listable conversation; its title
        # comes from the rebuilt first user turn, not the marker stream.
        listed = [c for c in list_conversations(str(ws))["conversations"]
                  if c["conversation_id"] == imported["conversation_id"]]
        assert len(listed) == 1
        assert listed[0]["title"] == "第一问"

    def test_roundtrip_codex_preserves_kinds_and_turns(self, ws_env):
        from aisc.application.conversation import (
            conversation_markdown,
            read_conversation,
        )
        ws, ws_dir = ws_env
        rows = [
            {"type": "response_item", "timestamp": "2026-08-29T10:00:00.000Z",
             "payload": {"type": "message", "role": "user", "content": [
                 {"type": "input_text", "text": "跑一下"}]}},
            {"type": "response_item", "timestamp": "2026-08-29T10:00:01.000Z",
             "payload": {"type": "reasoning", "summary": [
                 {"type": "summary_text", "text": "先看目录"}]}},
            {"type": "response_item", "timestamp": "2026-08-29T10:00:02.000Z",
             "payload": {"type": "function_call", "name": "shell",
                         "call_id": "call-1", "arguments": "{\"cmd\":\"ls\"}"}},
            {"type": "response_item", "timestamp": "2026-08-29T10:00:03.000Z",
             "payload": {"type": "function_call_output", "call_id": "call-1",
                         "output": "a.py"}},
            {"type": "response_item", "timestamp": "2026-08-29T10:00:04.000Z",
             "payload": {"type": "message", "role": "assistant",
                         "phase": "final_answer", "content": [
                             {"type": "output_text", "text": "完成了"}]}},
        ]
        dest = ws_dir / "codex" / "sessions" / "2026" / "08" / "29"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"rollout-2026-08-29T10-00-00-{CODEX_ID}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )

        before = read_conversation(str(ws), CODEX_ID, "codex")["messages"]
        exported = conversation_markdown(str(ws), CODEX_ID, "codex")["markdown"]
        imported = import_conversation_markdown(str(ws), exported, agent="codex")
        after = read_conversation(str(ws), imported["conversation_id"], "codex")["messages"]

        assert self._stream_shape(after) == self._stream_shape(before)
        assert after[-1]["phase"] == "final_answer"
        # Codex ids come from the rollout filename; a rebuilt import must stay
        # listable like a native session.
        listed = [c for c in list_conversations(str(ws))["conversations"]
                  if c["conversation_id"] == imported["conversation_id"]]
        assert len(listed) == 1
        assert listed[0]["title"] == "跑一下"

    def test_roundtrip_through_paginated_export(self, ws_env):
        """The production export reads pages with ``--markdown-cursor``; the
        turn markers must survive being split across page boundaries."""
        from aisc.application.conversation import (
            conversation_markdown,
            read_conversation,
        )
        ws, ws_dir = ws_env
        big = "开头" + "测" * 300_000 + "结尾"
        rows = [
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "text", "text": "问一"}]}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": big}]}},
            {"type": "user", "message": {"role": "user", "content": [
                {"type": "text", "text": "问二"}]}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": "答二"}]}},
        ]
        dest = ws_dir / "claude" / "projects" / "-"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / f"{CLAUDE_ID}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )

        pages, cursor = [], "start"
        while cursor is not None:
            page = conversation_markdown(str(ws), CLAUDE_ID, "claude", cursor)
            pages.append(page["markdown"])
            cursor = page["next"]
        exported = "".join(pages)
        assert len(pages) > 1
        assert exported == conversation_markdown(str(ws), CLAUDE_ID, "claude")["markdown"]

        before = read_conversation(str(ws), CLAUDE_ID, "claude")["messages"]
        imported = import_conversation_markdown(str(ws), exported)
        after = read_conversation(str(ws), imported["conversation_id"], "claude")["messages"]
        assert self._stream_shape(after) == self._stream_shape(before)
        assert [m["text"] for m in after if m["role"] == "user"] == ["问一", "问二"]


# ---------------------------------------------------------------------------
# b29 round-trip: normalized entry → provider line → normalized entry. The
# builder docstrings promise the line "reads back identically", so a missing
# text payload (None) must not silently become "".
# ---------------------------------------------------------------------------

class TestEntryLineRoundTrip:
    def test_claude_tool_result_none_text_stays_none(self):
        from aisc.application.conversation import (
            _claude_entry_line,
            _read_entries_claude,
        )
        entry = {"role": "tool", "kind": "tool_result", "text": None,
                 "attachments": [], "call_id": "tool-1", "ts": None}
        assert _read_entries_claude(_claude_entry_line(entry)) == [entry]

    def test_codex_tool_result_none_text_stays_none(self):
        from aisc.application.conversation import (
            _codex_entry_line,
            _read_entries_codex,
        )
        entry = {"role": "tool", "kind": "tool_result", "text": None,
                 "attachments": [], "call_id": "call-1", "ts": None}
        assert _read_entries_codex(_codex_entry_line(entry)) == [entry]

    def test_tool_result_empty_text_is_not_conflated_with_none(self):
        from aisc.application.conversation import (
            _claude_entry_line,
            _codex_entry_line,
            _read_entries_claude,
            _read_entries_codex,
        )
        claude = {"role": "tool", "kind": "tool_result", "text": "",
                  "attachments": [], "call_id": "tool-1", "ts": None}
        codex = {"role": "tool", "kind": "tool_result", "text": "",
                 "attachments": [], "call_id": "call-1", "ts": None}
        assert _read_entries_claude(_claude_entry_line(claude)) == [claude]
        assert _read_entries_codex(_codex_entry_line(codex)) == [codex]

    def test_claude_command_and_prompt_entries_roundtrip(self):
        from aisc.application.conversation import (
            _claude_entry_line,
            _read_entries_claude,
        )
        command = {"role": "user", "kind": "command", "name": "/office-hours",
                   "text": "/office-hours", "ts": None}
        prompt = {"role": "user", "kind": "prompt", "text": "核对数据", "ts": None}
        assert _read_entries_claude(_claude_entry_line(command)) == [command]
        assert _read_entries_claude(_claude_entry_line(prompt)) == [prompt]

    def test_codex_prompt_entry_roundtrips(self):
        from aisc.application.conversation import (
            _codex_entry_line,
            _read_entries_codex,
        )
        prompt = {"role": "user", "kind": "prompt", "text": "核对数据", "ts": None}
        assert _read_entries_codex(_codex_entry_line(prompt)) == [prompt]

    def test_tool_result_attachment_only_entry_roundtrips(self):
        from aisc.application.conversation import (
            _claude_entry_line,
            _codex_entry_line,
            _read_entries_claude,
            _read_entries_codex,
        )
        image = {"kind": "image", "name": "image",
                 "url": "data:image/png;base64,aGVsbG8="}
        claude = {"role": "tool", "kind": "tool_result", "text": None,
                  "attachments": [image], "call_id": "tool-1", "ts": None}
        codex = {"role": "tool", "kind": "tool_result", "text": None,
                 "attachments": [image], "call_id": "call-1", "ts": None}
        assert _read_entries_claude(_claude_entry_line(claude)) == [claude]
        assert _read_entries_codex(_codex_entry_line(codex)) == [codex]
