"""Conversation commands implementation (v2.1.8 T3).

Implements ``aisc conversation`` subcommands: list, preflight.
Per docs/plans/2.1.8-dev-plans/01-design.md §1b. Both are captured,
read-only commands — ``conversation resume`` deliberately does NOT exist
as a CLI command (方案 B 冻结): resume is the Workbench two-call
orchestration (preflight IPC + open_session --resume-id).
"""

from __future__ import annotations

from typing import Any, Dict

from aisc.application.conversation import (
    delete_conversation,
    import_conversation_markdown,
    list_conversations,
    preflight_conversation,
    read_conversation,
    rename_conversation,
)


def cmd_conversation_list(workspace: str) -> Dict[str, Any]:
    """Execute ``aisc conversation list`` per design §1b."""
    return list_conversations(workspace)


def cmd_conversation_read(workspace: str, conversation_id: str, agent: str,
                          tail: int = None,
                          before: int = None, cursor: str = None) -> Dict[str, Any]:
    """Execute ``aisc conversation read`` (批 2 聊天式 UI): normalized
    read-only message stream with tail pagination."""
    return read_conversation(
        workspace, conversation_id, agent, tail=tail, before=before, cursor=cursor,
    )


def cmd_conversation_preflight(workspace: str, conversation_id: str,
                               agent: str) -> Dict[str, Any]:
    """Execute ``aisc conversation preflight`` per design §2."""
    return preflight_conversation(workspace, conversation_id, agent)


def cmd_conversation_delete(workspace: str, conversation_id: str,
                            agent: str) -> Dict[str, Any]:
    """Execute ``aisc conversation delete`` (v2.1.8 T4 手测反馈 #4)."""
    return delete_conversation(workspace, conversation_id, agent)


def cmd_conversation_import(workspace: str, agent: str, title: str) -> Dict[str, Any]:
    """Execute ``aisc conversation import`` (b17 T5): markdown rides stdin."""
    import sys

    markdown = sys.stdin.read()
    return import_conversation_markdown(workspace, markdown, agent=agent, title=title)


def cmd_conversation_rename(workspace: str, conversation_id: str, agent: str,
                            title: str) -> Dict[str, Any]:
    """Execute ``aisc conversation rename`` (v2.1.8 T4 手测反馈 #2)."""
    return rename_conversation(workspace, conversation_id, agent, title)


def print_conversation_text(subcommand: str, data: Any, errors: list) -> None:
    """Minimal human-readable output for ``aisc conversation`` text mode."""
    if errors:
        for e in errors:
            print(f"Error: {e.get('message', '')}")
        return
    if not isinstance(data, dict):
        return
    if subcommand == "list":
        conversations = data.get("conversations", [])
        if not conversations:
            print("(no conversations)")
            return
        for c in conversations:
            line = (f"{c.get('conversation_id', '')}  agent={c.get('agent', '')}  "
                    f"{c.get('last_at') or '-'}  {c.get('title', '')}")
            if not c.get("resumable", True):
                line += f"  [unresumable: {c.get('unavailable_reason', '')}]"
            print(line)
    elif subcommand == "preflight":
        print(f"preflight ok: {data.get('conversation_id', '')} "
              f"agent={data.get('agent', '')}")
    elif subcommand == "delete":
        print(f"deleted: {data.get('conversation_id', '')} "
              f"agent={data.get('agent', '')}")
    elif subcommand == "rename":
        print(f"renamed: {data.get('conversation_id', '')} "
              f"agent={data.get('agent', '')} title={data.get('title', '')}")
    elif subcommand == "import":
        print(f"imported: {data.get('conversation_id', '')} "
              f"agent={data.get('agent', '')} title={data.get('title', '')}")
    elif subcommand == "read":
        if "markdown" in data:
            print(data["markdown"], end="")
            return
        for m in data.get("messages", []):
            head = f"#{m.get('ordinal')} {m.get('role')}/{m.get('kind')}"
            if m.get("name"):
                head += f" {m['name']}"
            print(head)
            text = m.get("text", "")
            if text:
                print(text)
            if "result" in m:
                print(f"  → result: {m['result']}")
            print()
