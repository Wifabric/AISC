"""Agent conversation discovery (v2.1.8 T3).

Read-only JSONL scanning per docs/plans/2.1.8-dev-plans/01-design.md
§1a-1e. Thin read over provider-native session files — no new storage
(方案 A): Claude ``<ws>/claude/projects/**/*.jsonl`` (filename stem =
conversation id), Codex ``<ws>/codex/sessions/**/*.jsonl`` (rollout
filename carries the id).

Oversized files (>10MB) start with a bounded head scan. If the first input
is missing, the UI can resume from the next record. Message count stays
unknown until a full scan. Malformed JSON
lines are skipped. R4: scan limits and a damaged tail do not disable native
provider resume for a file with parseable user messages. The reader reports
malformed/omitted entries; provider files stay untouched. Entries with zero
parseable user messages are excluded.

D-5 (decisions.md): conversation ids are provider-native — Codex uses
time-ordered UUIDv7 in the wild (see the frozen T0 codex fixtures), so id
validation accepts any RFC-4122 version, not only v4. Non-UUID garbage is
still rejected (the check's stated intent).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from functools import lru_cache
from collections import OrderedDict, deque
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from aisc.application.data_root import DataRootResolver
from aisc.domain.models import CliError

# ---------------------------------------------------------------------------
# Frozen constants (design §1a/1d/1e)
# ---------------------------------------------------------------------------

MAX_JSONL_BYTES = 10 * 1024 * 1024
HEAD_SCAN_PARSEABLE_LINES = 200
TITLE_MAX_CHARS = 80
UNREADABLE_TITLE = "(无法读取)"

ERROR_INVALID_ID = "AISC_ERR_CONVERSATION_INVALID_ID"
ERROR_INVALID_AGENT = "AISC_ERR_CONVERSATION_INVALID_AGENT"
ERROR_UNRESUMABLE = "AISC_ERR_CONVERSATION_UNRESUMABLE"

# D-5: any RFC-4122 version (provider-native ids; Codex ships v7). The
# design's v4-only pattern predated the T0 probe fixtures and would have
# rejected every real Codex session.
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
    r"-[0-9a-fA-F]{12}$"
)
_CODEX_FILENAME_RE = re.compile(
    r"^rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-"
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
    r"-[0-9a-fA-F]{12})\.jsonl$"
)

_AGENTS = ("claude", "codex")


# ---------------------------------------------------------------------------
# Title sanitization (design §1d)
# ---------------------------------------------------------------------------

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_REDACT_PATTERNS = (
    re.compile(r"sk-[a-zA-Z0-9]{20,}"),
    re.compile(r"Bearer\s+\S+"),
    re.compile(r"api[_-]?key.*['\"]\s*\w{16,}"),
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

# Injected-context user messages (手测反馈 #1: providers record setup context
# — AGENTS.md/skills/permissions blocks, command caveats — as user role, so
# the FIRST user line is often not what the user typed). Title selection
# prefers the first message that does not look like injected context and
# falls back to the first message when every candidate does.
_CONTEXT_TITLE_RE = re.compile(
    r"^(?:"
    r"<"                              # XML-ish context blocks (<INSTRUCTIONS>,
                                      # <skills_instructions>, <local-command-
                                      # caveat>, <command-name>, <environment…)
    r"|# AGENTS\.md instructions"     # Codex AGENTS.md injection preamble
    r"|Caveat:"                       # Claude command caveat body
    r")"
)


def _input_text(text: str) -> str:
    """Apply title redaction without losing intentional whitespace."""
    text = _ANSI_RE.sub("", text)
    for pattern in _REDACT_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)


def sanitize_title(text: str) -> str:
    """Sanitize a raw user message into a display title.

    Order: strip ANSI escapes → apply redaction patterns → drop control
    chars (newlines become spaces) → collapse whitespace → truncate to 80
    Unicode scalar values. Empty results degrade to ``UNREADABLE_TITLE``.
    """
    # 2.1.10 (field report #5): a non-string payload (nested content object
    # from a foreign session schema) must degrade, never render as
    # [object Object] upstream.
    if not isinstance(text, str):
        return UNREADABLE_TITLE
    out = _ANSI_RE.sub("", text)
    for pat in _REDACT_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    out = _CONTROL_CHARS_RE.sub(" ", out)
    out = " ".join(out.split())
    out = out[:TITLE_MAX_CHARS]
    return out or UNREADABLE_TITLE


# ---------------------------------------------------------------------------
# Per-provider user-message extraction (design §1a)
# ---------------------------------------------------------------------------

def is_conversation_uuid(value: str) -> bool:
    """True for a well-formed conversation id — any RFC-4122 version (D-5:
    Codex ships UUIDv7). Non-UUID garbage is rejected."""
    return bool(value) and bool(_UUID_RE.match(value))


# ---------------------------------------------------------------------------
# File scanning
# ---------------------------------------------------------------------------

@dataclass
class _FileScan:
    parseable: int = 0
    user_messages: int = 0
    first_ts: Optional[str] = None
    last_ts: Optional[str] = None
    title: Optional[str] = None
    malformed_seen: bool = False
    _first_raw: Optional[str] = None
    first_offset: Optional[int] = None
    end: int = 0
    # b8 R3: codex subagent rollouts carry their parent thread id in the
    # first-line session_meta. b15: Claude resumed/forked files carry the
    # historical source id in `session_id` while the current id is the
    # filename/`sessionId`.
    parent_thread_id: Optional[str] = None


def _codex_parent_thread_id(meta: Dict[str, Any]) -> Optional[str]:
    """Return subagent spawn parent or Codex /fork history_base parent."""
    payload = meta.get("payload")
    if not isinstance(payload, dict):
        return None
    if payload.get("thread_source") == "subagent":
        source = payload.get("source")
        if isinstance(source, dict):
            sub = source.get("subagent")
            if isinstance(sub, dict):
                spawn = sub.get("thread_spawn")
                if isinstance(spawn, dict):
                    parent = spawn.get("parent_thread_id")
                    if isinstance(parent, str) and parent:
                        return parent
    history_base = payload.get("history_base")
    if isinstance(history_base, dict):
        parent = history_base.get("thread_id")
        if isinstance(parent, str) and parent:
            return parent
    return None


def _claude_parent_thread_id(obj: Dict[str, Any], conversation_id: str) -> Optional[str]:
    """Return a Claude resumed/fork file's historical source session id.

    Claude's current id is duplicated in ``sessionId`` and in the filename.
    A row whose ``session_id`` is a different UUID is evidence that history
    was copied from that parent conversation into this new file.
    """
    historical = obj.get("session_id")
    if not isinstance(historical, str):
        return None
    historical = historical.strip()
    if not is_conversation_uuid(historical):
        return None
    return historical if historical.lower() != conversation_id.lower() else None


def _scan_file(path: Path, agent: str, head_only: bool, start: int = 0) -> _FileScan:
    """Stream a JSONL session file. ``head_only`` (oversized files) stops
    after HEAD_SCAN_PARSEABLE_LINES parseable lines — the file is never
    fully parsed (design §1a max_file_size)."""
    state = _FileScan(end=start)
    history = _ClaudeHistory(summary=True) if agent == "claude" else _CodexHistory(summary=True)
    first_input = None
    has_claude_history = False
    # 2.1.10 (field report #4): one unreadable session file (permissions,
    # owner mismatch on a data-root restored from elsewhere) must not kill
    # the whole conversation list — skip it like a malformed file.
    try:
        fh = path.open("rb")
    except OSError:
        state.malformed_seen = True
        return state
    with fh:
        fh.seek(start)
        while not head_only or state.end - start < _WINDOW:
            raw = fh.readline()
            if not raw:
                break
            offset = state.end
            state.end = fh.tell()
            line = raw.decode("utf8", errors="replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except (ValueError, TypeError):
                state.malformed_seen = True
                continue
            if not isinstance(obj, dict):
                continue
            state.parseable += 1
            if agent == "codex" and state.parent_thread_id is None \
                    and obj.get("type") == "session_meta":
                state.parent_thread_id = _codex_parent_thread_id(obj)
            if agent == "claude" and not obj.get("isSidechain") and state.parent_thread_id is None:
                state.parent_thread_id = _claude_parent_thread_id(
                    obj, path.stem)
            ts = obj.get("timestamp")
            if isinstance(ts, str) and ts:
                if state.first_ts is None:
                    state.first_ts = ts
                state.last_ts = ts
            # Preserve the historic counts for SDK-only and injected user rows.
            if agent == "claude" and obj.get("type") == "user" and not obj.get("isSidechain"):
                has_claude_history = True
            for item in history.read(obj):
                state.user_messages += 1
                if item["kind"] == "skill":
                    if state._first_raw is None:
                        state._first_raw = item["name"]
                elif first_input is None:
                    first_input = item
                    state.first_offset = offset
            if head_only and state.parseable >= HEAD_SCAN_PARSEABLE_LINES and (
                    not start or first_input is not None):
                break
    if agent == "codex":
        state.user_messages += history.context_count
    chosen = state._first_raw
    if has_claude_history:
        state.user_messages = max(1, state.user_messages)
    if first_input:
        state.title = first_input["text"]
    elif chosen:
        state.title = sanitize_title(chosen)
    return state


def _conversation_id_for(agent: str, filename: str) -> Optional[str]:
    """Derive the conversation id from the filename (design §1a id_source).

    Claude: filename stem IS the id. Codex: ``rollout-<ts>-<uuid>.jsonl``.
    Returns None for files that do not carry a well-formed id — they are
    not sessions and are skipped.
    """
    if agent == "claude":
        stem = filename[:-len(".jsonl")] if filename.endswith(".jsonl") else filename
        return stem if _UUID_RE.match(stem) else None
    m = _CODEX_FILENAME_RE.match(filename)
    return m.group(1) if m else None


def _summarize(agent: str, conv_id: str, file_size: int,
               scan: _FileScan) -> Optional[Dict[str, Any]]:
    """Apply §1e filtering/annotation. Returns None when the entry is
    excluded from the list (zero parseable user messages)."""
    if scan.user_messages == 0 and not (file_size > MAX_JSONL_BYTES and 0 < scan.end < file_size):
        return None
    message_count: Optional[int] = scan.user_messages
    if file_size > MAX_JSONL_BYTES:
        message_count = None  # head scan only — a full count was not taken
    entry: Dict[str, Any] = {
        "conversation_id": conv_id,
        "agent": agent,
        "title": scan.title if scan.title else UNREADABLE_TITLE,
        "started_at": scan.first_ts,
        "last_at": scan.last_ts,
        "message_count": message_count,
        "file_size": file_size,
        # The list's parser budget is not a provider resume limit. A partial
        # final write after a crash must not grey out the Resume action.
        "resumable": True,
        "parent_thread_id": scan.parent_thread_id,
    }
    return entry


def _codex_native_rollouts(base: Path) -> Dict[str, str]:
    """Read Codex's canonical rollout mapping without changing its database.

    Native resume resolves threads.rollout_path first. A copied older log may
    have a newer mtime, so mtime alone is not a reliable source of truth.
    Only suffixes of already-discovered session files are used by the caller:
    container paths can map to the host mount, but cannot open outside files.
    """
    databases = []
    for path in base.parent.glob("state_*.sqlite"):
        match = re.fullmatch(r"state_(\d+)\.sqlite", path.name)
        if match and path.is_file() and not path.is_symlink():
            databases.append((int(match.group(1)), path))
    if not databases:
        return {}
    database = max(databases)[1]
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro",
                                     uri=True, timeout=0.2)) as conn:
            rows = conn.execute("SELECT id, rollout_path FROM threads").fetchall()
        indexed = {}
        for cid, raw in rows:
            if not isinstance(cid, str) or not isinstance(raw, str):
                continue
            normalized = "/" + raw.replace("\\", "/").lstrip("/")
            if "/sessions/" not in normalized:
                continue
            suffix = normalized.rsplit("/sessions/", 1)[1]
            if ".." not in suffix.split("/"):
                indexed[cid.lower()] = suffix
        return indexed
    except (OSError, sqlite3.Error, ValueError):
        # Imported/older versions may have no usable native index.
        return {}


def _transcripts(base: Path) -> Iterator[os.DirEntry]:
    # Windows returns the metadata with enumeration. Avoid three extra
    # open/stat round trips per unchanged file in a large history.
    try:
        with os.scandir(base) as children:
            for child in children:
                try:
                    if child.is_dir(follow_symlinks=False):
                        if not hasattr(os.path, "isjunction") or not os.path.isjunction(child.path):
                            yield from _transcripts(Path(child.path))
                    elif child.name.endswith(".jsonl") and child.is_file(follow_symlinks=False):
                        yield child
                except OSError:
                    continue
    except OSError:
        return


def _session_files(base: Path, agent: str, wanted: str = "",
                   stats: Optional[dict] = None) -> Dict[str, List[Path]]:
    """Group by ID; prefer native Codex resume's source, then latest mtime."""
    files = {}
    for child in _transcripts(base):
        cid = _conversation_id_for(agent, child.name)
        if not cid or (wanted and cid.lower() != wanted.lower()):
            continue
        try:
            stat = child.stat(follow_symlinks=False)
        except OSError:
            continue
        path = Path(child.path)
        if stats is not None:
            stats[path] = stat
        files.setdefault(cid.lower(), []).append((stat.st_mtime_ns, path))
    indexed = _codex_native_rollouts(base) if agent == "codex" else {}
    return {
        cid: [p for _, p in sorted(rows, key=lambda row: (
            cid in indexed and row[1].relative_to(base).as_posix() == indexed[cid], row[0], row[1]),
            reverse=True)]
        for cid, rows in files.items()
    }


_SEGMENT_CHARS = 65_536
_SUMMARY_CHARS = 256


def _revision(path: Path, stat: os.stat_result) -> str:
    # Bind every locator to the chosen provider file. Never accept a path from a cursor.
    # DirEntry.stat() on Windows does not provide dev/ino. NTFS exposes
    # creation time in both enumeration and direct stat.
    identity = getattr(stat, "st_birthtime_ns", stat.st_ctime_ns) if os.name == "nt" else (
        stat.st_dev, stat.st_ino, stat.st_ctime_ns)
    stamp = (str(path), identity, stat.st_size, stat.st_mtime_ns)
    return hashlib.sha256(repr(stamp).encode()).hexdigest()[:32]


@lru_cache(maxsize=4096)
def _summary(path: Path, agent: str, conv_id: str, size: int, revision: str) -> Optional[dict]:
    scan = _scan_file(path, agent, head_only=(size > MAX_JSONL_BYTES))
    return _scan_summary(agent, conv_id, size, revision, scan)


def _scan_summary(agent: str, conv_id: str, size: int, revision: str, scan: _FileScan) -> Optional[dict]:
    entry = _summarize(agent, conv_id, size, scan)
    if entry:
        entry["revision"] = revision
        if scan.first_offset is None and 0 < scan.end < size:
            entry["scan_cursor"] = f"scan:{revision}:{scan.end}:0:0"
        if len(entry["title"]) > _SUMMARY_CHARS:
            entry["title_key"] = hashlib.sha256(entry["title"].strip().encode()).hexdigest()
            entry["title"] = entry["title"][:_SUMMARY_CHARS]
            entry["title_cursor"] = f"title:{revision}:{scan.first_offset}:0:0"
    return entry


def _scan_agent_dir(base: Path, agent: str) -> List[Dict[str, Any]]:
    if not base.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    stats = {}
    for conv_id, paths in _session_files(base, agent, stats=stats).items():
        path = paths[0]
        stat = stats[path]
        entry = _summary(path, agent, conv_id, stat.st_size, _revision(path, stat))
        if entry is not None:
            out.append(entry.copy())
    return out


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------

def _workspace_dir(workspace: str) -> Path:
    """The workspace's data-root dir (read-only resolve — never creates)."""
    ws = Path(workspace).resolve() if workspace else Path.cwd()
    return DataRootResolver().resolve(ws).workspace_dir


# ---------------------------------------------------------------------------
# Title overrides (v2.1.8 T4 手测反馈 #2: 右键重命名). Providers own session
# titles (first user message); the Workbench label lives in a small override
# map under the workspace runtime dir (设计 3a: that dir is the workspace
# runtime persistence home). <agent>:<id-lowercase> → display title.
# ---------------------------------------------------------------------------

_TITLES_SCHEMA = "aisc.conversation-titles/v1"


def _titles_path(ws_dir: Path) -> Path:
    return ws_dir / "runtime" / "conversation_titles.json"


def _load_titles(ws_dir: Path) -> Dict[str, str]:
    try:
        data = json.loads(_titles_path(ws_dir).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("titles"), dict):
        return {}
    return {
        str(k): str(v)
        for k, v in data["titles"].items()
        if isinstance(v, str) and v
    }


def _save_titles(ws_dir: Path, titles: Dict[str, str]) -> None:
    path = _titles_path(ws_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"schema": _TITLES_SCHEMA, "titles": titles},
        ensure_ascii=False, indent=2, sort_keys=True,
    ) + "\n"
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)  # atomic — readers never see a partial file


def list_conversations(workspace: str) -> Dict[str, Any]:
    """List agent history conversations for a workspace (design §1b).

    Read-only, no Docker. Sorted most-recent-first for the picker UI
    (``last_at`` descending; entries without timestamps sort last).
    """
    ws_dir = _workspace_dir(workspace)
    entries: List[Dict[str, Any]] = []
    entries.extend(_scan_agent_dir(ws_dir / "claude" / "projects", "claude"))
    entries.extend(_scan_agent_dir(ws_dir / "codex" / "sessions", "codex"))
    entries.sort(
        key=lambda e: (e["last_at"] or "", e["conversation_id"]),
        reverse=True,
    )
    # Title overrides (rename) win over the extracted first-user-message.
    overrides = _load_titles(ws_dir)
    if overrides:
        for entry in entries:
            key = f"{entry['agent']}:{entry['conversation_id'].lower()}"
            if key in overrides:
                entry["title"] = overrides[key]
                entry.pop("scan_cursor", None)
                entry.pop("title_key", None)
                entry.pop("title_cursor", None)
    return {"schema_version": 1, "conversations": entries}


def _find_conversation_file(ws_dir: Path, agent: str,
                            conversation_id: str) -> Optional[Path]:
    """Exact provider-specific file match for a conversation id (design §2).
    Claude: filename stem == id. Codex: rollout filename's trailing id,
    case-insensitive. Returns None when absent — never a glob substring."""
    base = ws_dir / agent / ("projects" if agent == "claude" else "sessions")
    paths = _session_files(base, agent, conversation_id).get(conversation_id.lower())
    return paths[0] if paths else None


def preflight_conversation(workspace: str, conversation_id: str,
                           agent: str) -> Dict[str, Any]:
    """Validate a conversation is resumable BEFORE any PTY spawn (design
    §2: sidecar captured preflight). Exact provider-specific file match —
    never glob substring matching."""
    if not is_conversation_uuid(conversation_id):
        raise CliError(
            message=f"Invalid conversation ID: {conversation_id}",
            exit_code=2,
            error_code=ERROR_INVALID_ID,
        )
    if agent not in _AGENTS:
        raise CliError(
            message=f"Unsupported agent for resume: {agent}",
            exit_code=2,
            error_code=ERROR_INVALID_AGENT,
        )

    ws_dir = _workspace_dir(workspace)
    if _find_conversation_file(ws_dir, agent, conversation_id) is None:
        raise CliError(
            message=f"Conversation {conversation_id} not found for agent {agent}",
            exit_code=3,
            error_code=ERROR_UNRESUMABLE,
        )
    return {
        "preflight_ok": True,
        "conversation_id": conversation_id,
        "agent": agent,
    }


def delete_conversation(workspace: str, conversation_id: str,
                        agent: str) -> Dict[str, Any]:
    """Delete a conversation's session file (v2.1.8 T4 手测反馈 #4: 变更页
    右键删除). Exact match only; the id must be well-formed. Idempotent
    failure mode: an absent conversation raises the same UNRESUMABLE error
    as preflight — the caller has just shown it in a list, so absence is
    an anomaly worth reporting, not a silent success."""
    if not is_conversation_uuid(conversation_id):
        raise CliError(
            message=f"Invalid conversation ID: {conversation_id}",
            exit_code=2,
            error_code=ERROR_INVALID_ID,
        )
    if agent not in _AGENTS:
        raise CliError(
            message=f"Unsupported agent: {agent}",
            exit_code=2,
            error_code=ERROR_INVALID_AGENT,
        )
    ws_dir = _workspace_dir(workspace)
    base = ws_dir / agent / ("projects" if agent == "claude" else "sessions")
    paths = _session_files(base, agent, conversation_id).get(conversation_id.lower(), [])
    if not paths:
        raise CliError(
            message=f"Conversation {conversation_id} not found for agent {agent}",
            exit_code=3,
            error_code=ERROR_UNRESUMABLE,
        )
    try:
        for path in reversed(paths):
            path.unlink(missing_ok=True)
    except OSError as exc:
        raise CliError(
            message=f"Failed to delete conversation {conversation_id}: {exc}",
            exit_code=1,
            error_code="AISC_ERR_GENERAL",
        ) from exc
    # Drop the rename override with the conversation (best-effort — a stale
    # entry is inert but must not accumulate).
    titles = _load_titles(ws_dir)
    key = f"{agent}:{conversation_id.lower()}"
    if key in titles:
        del titles[key]
        _save_titles(ws_dir, titles)
    return {"deleted": True, "conversation_id": conversation_id, "agent": agent}


def rename_conversation(workspace: str, conversation_id: str, agent: str,
                        title: str) -> Dict[str, Any]:
    """Set a Workbench display title for a conversation (手测反馈 #2). The
    provider's own title is untouched; the override wins in ``list``."""
    if not is_conversation_uuid(conversation_id):
        raise CliError(
            message=f"Invalid conversation ID: {conversation_id}",
            exit_code=2,
            error_code=ERROR_INVALID_ID,
        )
    if agent not in _AGENTS:
        raise CliError(
            message=f"Unsupported agent: {agent}",
            exit_code=2,
            error_code=ERROR_INVALID_AGENT,
        )
    if not isinstance(title, str) or not title.strip():
        raise CliError(
            message="Title must be a non-empty string",
            exit_code=2,
            error_code="AISC_ERR_USAGE",
        )
    ws_dir = _workspace_dir(workspace)
    if _find_conversation_file(ws_dir, agent, conversation_id) is None:
        raise CliError(
            message=f"Conversation {conversation_id} not found for agent {agent}",
            exit_code=3,
            error_code=ERROR_UNRESUMABLE,
        )
    clean = sanitize_title(title.strip())
    titles = _load_titles(ws_dir)
    titles[f"{agent}:{conversation_id.lower()}"] = clean
    _save_titles(ws_dir, titles)
    return {
        "renamed": True,
        "conversation_id": conversation_id,
        "agent": agent,
        "title": clean,
    }


# ---------------------------------------------------------------------------
# Conversation read (批 2 聊天式 UI, 2026-09-21): normalized read-only stream.
# Provider transcripts stay strictly read-only (module-head rule); this layer
# only PROJECTS them into a stable rendering schema — no writes anywhere.
# ---------------------------------------------------------------------------

CONVERSATION_READ_SCHEMA = "aisc.conversation-read/v1"
_READ_TEXT_CAP = 256_000   # preserve complete long-form Markdown answers
_READ_REASONING_CAP = 32_000
_READ_TOOL_CAP = 32_000
_READ_MAX_MESSAGES = 4000  # hard bound on the rendered stream


def _read_join_text(content: Any, *block_types: str) -> Optional[str]:
    """Keep every text block of a multi-block message."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") in block_types:
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text)
        if parts:
            return "\n\n".join(parts)
    return None


def _read_as_text(value: Any) -> Optional[str]:
    """Best-effort text for tool arguments/outputs: strings pass through,
    structured payloads serialize (bounded by the caller's cap)."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, indent=1)
    except (TypeError, ValueError):
        return str(value)


def _read_cap(text: Any, cap: int) -> str:
    """Coerce to str and hard-cap, marking the cut in the text itself (the
    chat pane renders plain text — a side flag would be invisible there)."""
    out = text if isinstance(text, str) else ("" if text is None else str(text))
    if len(out) > cap:
        return out[:cap] + f"\n…[截断，共 {len(out)} 字符]"
    return out


def _read_summary_text(summary: Any) -> Optional[str]:
    """Codex reasoning payload: ``summary`` is a list of summary blocks."""
    if isinstance(summary, list):
        parts = []
        for block in summary:
            if isinstance(block, dict) and isinstance(block.get("text"), str) \
                    and block["text"].strip():
                parts.append(block["text"])
        if parts:
            return "\n\n".join(parts)
    if isinstance(summary, str) and summary.strip():
        return summary
    return None


def _read_attachment(block: Dict[str, Any]) -> Dict[str, Any]:
    """Keep non-text objects visible without interpreting executable content."""
    bt = str(block.get("type", "attachment"))
    kind = "image" if "image" in bt else "audio" if "audio" in bt else "video" if "video" in bt else "file"
    source = block.get("source")
    source = source if isinstance(source, dict) else {}
    url = block.get("image_url") or block.get("file_url") or block.get("url") or source.get("url") or block.get("path")
    if isinstance(url, dict):
        url = url.get("url")
    mime = source.get("media_type") or block.get("mime_type")
    if source.get("type") == "base64" and isinstance(source.get("data"), str) and isinstance(mime, str):
        url = f"data:{mime};base64,{source['data']}"
    attachment: Dict[str, Any] = {
        "kind": kind,
        "name": _read_cap(block.get("filename") or block.get("title") or block.get("name") or bt, 256),
    }
    if isinstance(url, str) and len(url) <= 12_000_000:
        attachment["url"] = url
    else:
        attachment["detail"] = _read_cap(_read_as_text(block), _READ_TOOL_CAP)
    return attachment


def _skill_entry(text: str, ts: Any) -> Optional[Dict[str, Any]]:
    body = text.lstrip()
    if body.startswith("<skill>") and "</skill>" in body:
        name = re.search(r"<name>([^<\n]+)</name>", body)
        return {"role": "user", "kind": "skill", "name": name[1] if name else "Skill",
                "text": body, "ts": ts}
    prefix = "Base directory for this skill:"
    if body.startswith(prefix):
        name = body.splitlines()[0][len(prefix):].strip().replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        return {"role": "user", "kind": "skill", "name": name or "Skill", "text": body, "ts": ts}
    return None


_COMMAND_NAME_RE = re.compile(r"^\s*<command-name>([^<]*)</command-name>")
_COMMAND_ARGS_RE = re.compile(r"<command-args>([\s\S]*?)</command-args>")
_COMMAND_ARGS_ONLY_RE = re.compile(r"^<command-args>([\s\S]*?)</command-args>$")


def _command_entry(text: str, ts: Any) -> List[Dict[str, Any]]:
    """A slash-command user line → the entries it represents (D-13).

    Providers record the command as ``<command-name>`` plus the user's
    ``<command-args>``. The question keeps the slash command **exactly as
    typed** — never the translated command name — while the argument (the
    user's original prompt) becomes a separate ``prompt`` entry so the reader
    folds it into "thinking & execution" instead of showing it as the
    question. A standalone ``<command-args>`` line is the b29 rebuilt form of
    that entry and parses back to the same ``prompt`` entry."""
    match = _COMMAND_NAME_RE.match(text.lstrip())
    if match:
        name = match.group(1).strip()
        if not name.startswith("/"):
            return []
        args = _COMMAND_ARGS_RE.search(text)
        provided = (args.group(1) if args else "").strip()
        entries: List[Dict[str, Any]] = [
            {"role": "user", "kind": "command", "name": name, "text": name, "ts": ts}]
        if provided:
            entries.append({"role": "user", "kind": "prompt",
                            "text": provided, "ts": ts})
        return entries
    args_only = _COMMAND_ARGS_ONLY_RE.match(text.strip())
    if args_only and args_only.group(1).strip():
        return [{"role": "user", "kind": "prompt",
                 "text": args_only.group(1).strip(), "ts": ts}]
    return []


def _read_compact_entry(text: Any, ts: Optional[str]) -> List[Dict[str, Any]]:
    """A compact-summary marker → one assistant entry, or nothing when blank.
    Shared by the codex and Claude readers so the rendered contract lives in
    exactly one place."""
    if isinstance(text, str) and text.strip():
        return [{"role": "assistant", "kind": "compact", "text": text, "ts": ts}]
    return []


def _read_entries_codex(obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One codex rollout line → zero or more rendered entries. Rendered:
    user/assistant messages, reasoning summaries, function calls/results.
    Dropped: session_meta, event_msg, world_state, turn_context, developer
    messages, injected-context user blocks."""
    if obj.get("type") == "compacted":
        payload = obj.get("payload")
        text = payload.get("message") if isinstance(payload, dict) else None
        ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
        return _read_compact_entry(text, ts)
    if obj.get("type") != "response_item":
        return []
    payload = obj.get("payload")
    if not isinstance(payload, dict):
        return []
    ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
    kind = payload.get("type")
    if kind == "message":
        role = payload.get("role")
        if role not in ("user", "assistant"):
            return []
        content = payload.get("content")
        text = _read_join_text(content, "input_text" if role == "user" else "output_text") or ""
        if role == "user":
            commands = _command_entry(text, ts)
            if commands:
                return commands
            if (skill := _skill_entry(text, ts)):
                return [skill]
        if role == "user" and _CONTEXT_TITLE_RE.match(text.lstrip()):
            return []
        attachments = [_read_attachment(b) for b in content if isinstance(b, dict) and b.get("type") not in ("input_text", "output_text")] if isinstance(content, list) else []
        if not text.strip() and not attachments:
            return []
        entry = {"role": role, "kind": "message", "text": text, "ts": ts}
        if attachments:
            entry["attachments"] = attachments
        if isinstance(payload.get("phase"), str):
            entry["phase"] = payload["phase"]
        return [entry]
    if kind == "reasoning":
        text = _read_summary_text(payload.get("summary"))
        if not text:
            return []
        return [{"role": "assistant", "kind": "reasoning", "text": text, "ts": ts}]
    if kind in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
        name = payload.get("name")
        call_id = payload.get("call_id")
        return [{
            "role": "assistant", "kind": "tool_use",
            "name": name if isinstance(name, str) else "tool",
            "text": _read_as_text(payload.get("arguments", payload.get("input", payload.get("action")))),
            "call_id": call_id if isinstance(call_id, str) else None,
            "ts": ts,
        }]
    if kind in ("function_call_output", "custom_tool_call_output"):
        call_id = payload.get("call_id")
        output = payload.get("output")
        attachments = [_read_attachment(b) for b in output if isinstance(b, dict) and b.get("type") not in ("text", "input_text", "output_text")] if isinstance(output, list) else []
        return [{
            "role": "tool", "kind": "tool_result",
            "text": _read_join_text(output, "text", "input_text", "output_text") if isinstance(output, list) else _read_as_text(output),
            "attachments": attachments,
            "call_id": call_id if isinstance(call_id, str) else None,
            "ts": ts,
        }]
    return []


_CLAUDE_COMMAND = re.compile(
    r"\s*(?:<command-message>[^<>]*</command-message>\s*)?"
    r"<command-name>(/[^<>\s]+)</command-name>\s*"
    r"(?:<command-message>[^<>]*</command-message>\s*)?"
    r"(?:<command-args>(.*?)</command-args>\s*)?", re.DOTALL,
)


def _input_entry(source: str, ts: Any, *, original: Optional[str] = None,
                 command: Optional[str] = None, arguments: Optional[str] = None,
                 parts: Optional[list] = None, attachments: Optional[list] = None) -> dict:
    """The shared, additive user input contract. Keep text readable for v1 peers."""
    text = original or command or ""
    if original is None and arguments:
        text += (" " if command else "") + arguments
    reconstruction = ("original" if original is not None else
                      "reconstructed" if command and arguments is not None else "missing")
    metadata = {"originalText": original, "command": command, "arguments": arguments,
                "skills": [], "source": source, "reconstruction": reconstruction}
    entry = {"role": "user", "kind": "command" if command else "message",
             "text": text, "ts": ts, "input": metadata}
    if command:
        entry["name"] = command
    if attachments:
        entry["attachments"] = attachments
    if parts and len(parts) > 1:
        metadata["parts"] = parts
    return entry


def _claude_input(obj: dict, *, summary: bool) -> Optional[dict]:
    msg = obj.get("message")
    if (obj.get("type") != "user" or not isinstance(msg, dict) or msg.get("role", "user") != "user"
            or obj.get("isSidechain") or obj.get("isCompactSummary")):
        return None
    content = msg.get("content")
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
    parts, attachments = [], []
    damaged = False
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict) or not isinstance(block.get("type"), str):
            damaged = True
            continue
        kind = block["type"]
        if kind == "text":
            if isinstance(block.get("text"), str):
                parts.append({"text": block["text"]})
            else:
                damaged = True
        elif kind not in ("tool_result", "tool_use", "thinking", "redacted_thinking"):
            parts.append({"attachment": len(attachments)})
            attachments.append({} if summary else _read_attachment(block))
    text = "".join(part.get("text", "") for part in parts)
    original = _identifier(obj.get("originalText")) or _identifier(msg.get("originalText"))
    ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
    if (obj.get("promptSource") == "sdk" or msg.get("promptSource") == "sdk") and text.strip() == "init":
        return None
    # Older unmarked Claude injections have the provider directory preamble
    # followed by a blank line and body. XML alone is never proof of a skill.
    meta = obj.get("isMeta") is True
    if not original and (meta or re.match(r"Base directory for this skill: [^\n]+[/\\]skills[/\\][^\n]+\n\n.", text)):
        if skill := _skill_entry(_input_text(text), ts):
            skill["input"] = _input_entry("claude.skill", ts)["input"]
            return skill
        if meta:
            return None
    command = obj.get("command", msg.get("command"))
    arguments = obj.get("arguments", msg.get("arguments"))
    if match := _CLAUDE_COMMAND.fullmatch(text):
        command, arguments = match.groups()
    elif match := _COMMAND_ARGS_ONLY_RE.fullmatch(text.strip()):
        arguments = match[1]
    command = _input_text(command) if isinstance(command, str) and command.strip() else None
    arguments = _input_text(arguments) if isinstance(arguments, str) else None
    if original.strip():
        source, original = "claude.originalText", _input_text(original)
    elif command and arguments is not None:
        source, original = "claude.command", None
    elif text.strip() and not match:
        source, original = "claude.content", _input_text(text)
    elif command or arguments is not None:
        source, original = "claude.command", None
    elif attachments:
        source, original = "claude.content", ""
    else:
        return None
    # If redaction crossed a block boundary, never expose the original parts.
    if source != "claude.content" or original != text or summary:
        parts = []
    entry = _input_entry(source, ts, original=original, command=command,
                         arguments=arguments, attachments=attachments, parts=parts)
    if damaged and source == "claude.content":
        entry["input"]["reconstruction"] = "missing"
    return entry


def _identifier(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _codex_user_response(obj: dict) -> bool:
    payload = obj.get("payload")
    return (obj.get("type") == "response_item" and isinstance(payload, dict)
            and payload.get("type") == "message" and payload.get("role") == "user")


@dataclass
class _CodexPending:
    entry: dict
    sources: set[str]
    message_id: str


def _merge_codex_input(owner: dict, entry: dict) -> None:
    """Update the first occurrence in place, preserving its timeline position."""
    priority = ("codex.text", "codex.command", "codex.response_item",
                "codex.item_completed", "codex.user_message")

    def rank(msg: dict) -> int:
        return priority.index(msg["input"]["source"]) if msg["text"] else -1

    primary, extra = (entry, owner) if rank(entry) > rank(owner) else (owner, entry)
    info, more = primary["input"], extra["input"]
    for key in ("command", "arguments"):
        if info[key] is None:
            info[key] = more[key]
    if info["command"]:
        primary.update(kind="command", name=info["command"])
        if info["originalText"] is None and info["arguments"] is not None:
            primary["text"] = info["command"] + (" " + info["arguments"] if info["arguments"] else "")
            info["reconstruction"] = "reconstructed"
    if extra.get("attachments"):
        # The completion carries local_image positions. The response
        # carries the embedded bytes, surrounded by synthetic XML.
        if len(primary.get("attachments", [])) != len(extra["attachments"]):
            info.pop("parts", None)
        primary["attachments"] = extra["attachments"]
        if primary["text"] == extra["text"] and "parts" in more:
            info["parts"] = more["parts"]
    owner.update(primary)


def _codex_blocks(content: Any, kinds: Any) -> list:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return []
    # The 0.177 native rollout wraps each embedded image in two text
    # blocks. Require the exact typed triple before dropping either tag.
    blocks = list(content)
    if isinstance(kinds, list):
        for index in range(1, len(blocks) - 1):
            if kinds[index - 1:index + 2] != ["user.text", "user.image", "user.text"]:
                continue
            start, image, end = blocks[index - 1:index + 2]
            if (all(isinstance(b, dict) for b in (start, image, end))
                    and image.get("type") == "input_image"
                    and start.get("type") == end.get("type") == "input_text"
                    and re.fullmatch(r'<image name=\[Image #\d+\] path="[^"]+">',
                                     _identifier(start.get("text")))
                    and end.get("text") == "</image>"):
                blocks[index - 1] = blocks[index + 1] = None
        return [b for b in blocks if b is not None]
    return blocks


def _bind_skill(skill: dict, pending: OrderedDict, session, uid: str, parent: str, owner) -> None:
    # Follow explicit skill-to-skill links to the original input. Keep these
    # aliases out of ordinary message/argument matching and scoped to one session.
    if owner is None and parent:
        owner = pending.get((session, "skill", parent))
    if owner is None:
        return
    skill["_owner"] = owner
    if uid:
        pending[session, "skill", uid] = owner
        while len(pending) > 2 * _READ_MAX_MESSAGES:
            pending.popitem(last=False)


class _CodexHistory:
    """File-local user inputs shared by discovery and preview."""

    def __init__(self, *, summary: bool = False):
        self.summary = summary
        self.context_count = 0
        self.session = ""
        self.pending: OrderedDict = OrderedDict()

    def read(self, obj: dict) -> list:
        payload = obj.get("payload")
        legacy = obj.get("type") in ("user", "user_message") or (
            "type" not in obj and _identifier(obj.get("session_id")) and "text" in obj)
        if legacy:
            payload = obj
        if not isinstance(payload, dict):
            return []
        if obj.get("type") == "session_meta":
            self.session = _identifier(payload.get("id")) or _identifier(payload.get("session_id"))
            return []
        item = payload
        meta = payload.get("internal_chat_message_metadata_passthrough")
        meta = meta if isinstance(meta, dict) else {}
        if legacy:
            source, content = "codex.text", payload.get("text")
        elif _codex_user_response(obj):
            kinds = meta.get("content_item_kinds")
            if isinstance(kinds, list) and kinds and all(
                k in ("agents_md.instructions", "environments.environment_context") for k in kinds
            ):
                self.context_count += 1
                return []
            source, content = "codex.response_item", payload.get("content")
        elif obj.get("type") == "event_msg" and payload.get("type") == "user_message":
            source, content = "codex.user_message", payload.get("message")
        elif obj.get("type") == "event_msg" and payload.get("type") == "item_completed":
            item = payload.get("item")
            if not isinstance(item, dict) or item.get("type") != "UserMessage":
                return []
            source, content = "codex.item_completed", item.get("content")
        else:
            return []
        parts, attachments = [], []
        blocks = _codex_blocks(content, meta.get("content_item_kinds"))
        if source == "codex.user_message":
            for key in ("images", "local_images"):
                images = payload.get(key)
                if isinstance(images, list):
                    blocks.extend({"type": "image", "url": url} for url in images if isinstance(url, str))
        damaged = False
        for block in blocks:
            if not isinstance(block, dict):
                damaged = True
                continue
            if block.get("type") in ("input_text", "text"):
                if not isinstance(block.get("text"), str):
                    damaged = True
                    continue
                parts.append({"text": block["text"]})
            elif block.get("type") in ("input_image", "local_image", "input_file", "image", "file", "input_audio"):
                parts.append({"attachment": len(attachments)})
                attachments.append({} if self.summary else _read_attachment(block))
        text = "".join(part.get("text", "") for part in parts)
        command = item.get("command", obj.get("command"))
        arguments = item.get("arguments", obj.get("arguments"))
        command = _input_text(command) if isinstance(command, str) and command.strip() else None
        arguments = _input_text(arguments) if isinstance(arguments, str) else None
        if not text.strip() and not attachments and not command and not arguments:
            return []
        ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
        original = _input_text(text) if text.strip() or attachments else None
        if original is None or (legacy and command):
            source, original = "codex.command", None
        entry = _input_entry(source, ts, original=original, attachments=attachments,
                             command=command, arguments=arguments,
                             parts=parts if not self.summary and text == original else None)
        if damaged:
            entry["input"]["reconstruction"] = "missing"
        session = (_identifier(payload.get("session_id")) or _identifier(obj.get("session_id"))
                   or _identifier(payload.get("thread_id")) or self.session)
        turn = (_identifier(payload.get("turn_id")) or _identifier(meta.get("turn_id"))
                or _identifier(obj.get("turn_id")))
        message_id = _identifier(item.get("message_id")) or _identifier(obj.get("message_id"))
        uid = message_id or _identifier(item.get("id"))
        message_key = (session, "message", uid)
        turn_key = (session, "turn", turn)
        parent = _identifier(item.get("parent_id")) or _identifier(item.get("parent_message_id"))
        owner = self.pending.get((session, "message", parent or uid)) if parent or uid else None
        # Codex 0.177 records skill provenance separately from user.text.
        # Retain the frozen legacy wrapper, never infer injection from XML alone.
        if source == "codex.response_item" and (
            meta.get("content_item_kinds") == ["skills.selected_skill_instructions"]
            or (not meta and re.fullmatch(
                r"<skill>\n<name>[^<>\n]+</name>\n<body>.*</body>\n</skill>", text, re.DOTALL))
        ):
            skill = _skill_entry(_input_text(text), ts)
            if skill:
                skill["input"] = _input_entry("codex.skill", ts)["input"]
                if not owner and turn and not parent:
                    owner = self.pending.get(turn_key)
                _bind_skill(skill, self.pending, session, uid, parent, owner.entry if owner else None)
                return [skill]
        if owner and parent and source in owner.sources and source != "codex.command":
            # Parent links may also describe a follow-up, not a duplicate.
            owner = None
        if not owner and turn and not parent:
            owner = self.pending.get(turn_key)
            if owner:
                # A native completion uses a separate id namespace. Explicit
                # message_id conflicts and repeated sends defeat a turn match.
                conflict = message_id and owner.message_id and message_id != owner.message_id
                complementary = source == "codex.command" and (
                    (command and owner.entry["input"]["command"] is None)
                    or (arguments is not None and owner.entry["input"]["arguments"] is None))
                if conflict or (source in owner.sources and not complementary):
                    self.pending[turn_key] = None
                    owner = None

        if owner:
            _merge_codex_input(owner.entry, entry)
            owner.sources.add(source)
            owner.message_id = owner.message_id or message_id
            pending = owner
        else:
            pending = _CodexPending(entry, {source}, message_id)
        if uid:
            self.pending[message_key] = pending
        if turn:
            self.pending.setdefault(turn_key, pending)
        while len(self.pending) > 2 * _READ_MAX_MESSAGES:
            self.pending.popitem(last=False)
        return [] if owner else [entry]


class _ClaudeHistory:
    """File-local links. A missing parent never binds to the nearest question."""

    def __init__(self, *, summary: bool = False):
        self.summary = summary
        self.seen: set = set()
        self.pending: OrderedDict = OrderedDict()

    def read(self, obj: dict) -> list:
        entry = _claude_input(obj, summary=self.summary)
        if not entry:
            return []
        info = entry["input"]
        session = (_identifier(obj.get("sessionId")), _identifier(obj.get("session_id")))
        uid = _identifier(obj.get("uuid"))
        if uid:
            key = (session, uid, entry["kind"])
            if key in self.seen:
                return []
            self.seen.add(key)
        prompt = _identifier(obj.get("promptId"))
        parent = _identifier(obj.get("parentUuid"))
        owner = self.pending.get((session, "uuid", parent or uid))
        if not owner and not parent and prompt:
            owner = self.pending.get((session, "prompt", prompt))
        if entry["kind"] == "skill":
            _bind_skill(entry, self.pending, session, uid, parent, owner)
        elif info["command"] or info["originalText"] is not None:
            for field, value in (("uuid", uid), ("prompt", prompt)):
                if value:
                    self.pending[session, field, value] = entry
            while len(self.pending) > 2 * _READ_MAX_MESSAGES:
                self.pending.popitem(last=False)
        elif info["originalText"] is None and info["arguments"] is not None:
            if owner and owner["input"]["command"] and owner["input"]["arguments"] is None:
                owner["input"]["arguments"] = info["arguments"]
                if owner["input"]["originalText"] is None:
                    owner["input"]["reconstruction"] = "reconstructed"
                    if info["arguments"]:
                        owner["text"] += " " + info["arguments"]
                if entry.get("attachments"):
                    owner.setdefault("attachments", []).extend(entry["attachments"])
                return []
        return [entry]


def _read_entries_claude(obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One Claude session line → zero or more rendered entries. Rendered:
    user/assistant text, thinking, tool_use, tool_result. Dropped:
    queue-operation/attachment/last-prompt/atis-latch and sidechain
    (subagent) transcripts — the main thread only."""
    if obj.get("type") not in ("user", "assistant"):
        return []
    if obj.get("isSidechain") is True:
        return []
    msg = obj.get("message")
    if not isinstance(msg, dict):
        return []
    ts = obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None
    role = "user" if obj.get("type") == "user" else "assistant"
    content = msg.get("content")
    if obj.get("isCompactSummary") is True:
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text = _read_join_text(content, "text")
        else:
            text = ""
        return _read_compact_entry(text, ts)
    out: List[Dict[str, Any]] = []

    def _push_text(text: Any) -> None:
        if isinstance(text, str) and text.strip():
            if role == "user":
                commands = _command_entry(text, ts)
                if commands:
                    out.extend(commands)
                    return
            if role == "user" and (skill := _skill_entry(text, ts)):
                out.append(skill)
                return
            if role == "user" and _CONTEXT_TITLE_RE.match(text.lstrip()):
                return
            out.append({"role": role, "kind": "message", "text": text, "ts": ts})

    if isinstance(content, str):
        _push_text(content)
        return out
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            bt = block.get("type")
            if bt == "text":
                _push_text(block.get("text"))
            elif bt == "thinking":
                text = block.get("thinking")
                if isinstance(text, str) and text.strip():
                    out.append({"role": "assistant", "kind": "reasoning",
                                "text": text, "ts": ts})
            elif bt == "tool_use":
                call_id = block.get("id")
                out.append({
                    "role": "assistant", "kind": "tool_use",
                    "name": block.get("name") if isinstance(block.get("name"), str) else "tool",
                    "text": _read_as_text(block.get("input")),
                    "call_id": call_id if isinstance(call_id, str) else None,
                    "ts": ts,
                })
            elif bt == "tool_result":
                inner = block.get("content")
                text = inner if isinstance(inner, str) else _read_join_text(inner, "text")
                attachments = [_read_attachment(b) for b in inner if isinstance(b, dict) and b.get("type") != "text"] if isinstance(inner, list) else []
                call_id = block.get("tool_use_id")
                out.append({
                    "role": "tool", "kind": "tool_result",
                    "text": text,
                    "attachments": attachments,
                    "call_id": call_id if isinstance(call_id, str) else None,
                    "ts": ts,
                })
            elif bt != "redacted_thinking":
                # Image-only user entries must remain a user turn too.
                attachment = _read_attachment(block)
                if out and out[-1]["kind"] == "message":
                    out[-1].setdefault("attachments", []).append(attachment)
                else:
                    out.append({"role": role, "kind": "message", "text": "", "ts": ts,
                                "attachments": [attachment]})
    return out


_READ_EXTRACTORS = {
    "codex": _read_entries_codex,
    "claude": _read_entries_claude,
}


def _conversation_path(workspace: str, conversation_id: str, agent: str) -> Path:
    if not is_conversation_uuid(conversation_id):
        raise CliError(
            message=f"Invalid conversation ID: {conversation_id}",
            exit_code=2,
            error_code=ERROR_INVALID_ID,
        )
    if agent not in _AGENTS:
        raise CliError(
            message=f"Unsupported agent: {agent}",
            exit_code=2,
            error_code=ERROR_INVALID_AGENT,
        )
    ws_dir = _workspace_dir(workspace)
    path = _find_conversation_file(ws_dir, agent, conversation_id)
    if path is None:
        raise CliError(
            message=f"Conversation {conversation_id} not found for agent {agent}",
            exit_code=3,
            error_code=ERROR_UNRESUMABLE,
        )
    return path


def _conversation_entries(path: Path, agent: str, start: int = 0, end: Optional[int] = None) -> Iterator[Optional[Dict[str, Any]]]:
    """Read the provider stream once. None marks a malformed JSON line."""
    extract = _READ_EXTRACTORS[agent]
    history = _ClaudeHistory() if agent == "claude" else _CodexHistory()
    try:
        fh = path.open("rb")
    except OSError as e:
        raise CliError(
            message=f"Conversation file unreadable: {e}",
            exit_code=3,
            error_code=ERROR_UNRESUMABLE,
        )
    with fh:
        fh.seek(start)
        while end is None or fh.tell() < end:
            raw = fh.readline()
            if not raw:
                break
            line = raw.decode("utf8", errors="replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except (ValueError, TypeError):
                yield None
                continue
            if not isinstance(obj, dict):
                continue
            if agent == "codex":
                yield from history.read(obj)
                if not _codex_user_response(obj):
                    yield from extract(obj)
            elif obj.get("type") == "user" and not obj.get("isCompactSummary"):
                yield from history.read(obj)
                msg = obj.get("message")
                content = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(content, list):
                    tools = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
                    if tools:
                        yield from extract({**obj, "message": {"role": "user", "content": tools}})
            else:
                yield from extract(obj)


# b29 (D-21 full fidelity): exported Markdown carries the turn boundaries the
# preview renders — one invisible HTML-comment marker per normalized entry,
# then the entry's user-facing body. Ordinary Markdown viewers hide the
# comments; ``import_conversation_markdown`` consumes them to rebuild the same
# role/kind/turn stream instead of flattening everything into one user turn.
_ENTRY_MARKER_RE = re.compile(r"<!--aisc:entry (\{.*\})-->\n")
_ENTRY_MARKER_KEYS = ("name", "call_id", "phase", "ts", "attachments")


def _entry_marker(entry: Dict[str, Any]) -> str:
    meta: Dict[str, Any] = {"role": entry.get("role"), "kind": entry.get("kind")}
    for key in _ENTRY_MARKER_KEYS:
        if entry.get(key) is not None:
            meta[key] = entry[key]
    payload = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
    return f"<!--aisc:entry {payload}-->"


def _attachment_path(url: str, workspace: str) -> str:
    """Resolve an attachment's local path to an absolute, normalized path.

    D-21: the exported/previewed link must stay clickable even when the agent
    CLI printed only a bare filename. Real URLs and data URIs pass through."""
    if not url:
        return url
    if re.match(r"^[a-zA-Z]:[\\/]", url):  # Windows drive, not a URL scheme
        return os.path.normpath(url).replace("\\", "/")
    if re.match(r"^[a-z][a-z0-9+.-]*:", url, re.I):
        return url
    path = os.path.join(workspace, url.replace("\\", "/"))
    return os.path.normpath(path).replace("\\", "/")


def _attachment_line(attachment: Dict[str, Any], workspace: str = "") -> str:
    """The user-visible ``label: url`` row b24 showed for each attachment.

    Local paths are absolute and normalized (D-21) so the preview can open
    them; web/data URLs are left untouched."""
    label = attachment.get("name") or attachment.get("kind") or "Attachment"
    url = str(attachment.get("url") or "")
    if workspace:
        url = _attachment_path(url, workspace)
    return f"{label}: {url}"


def _markdown_line(raw: bytes, agent: str, workspace: str) -> str:
    if not raw.strip():
        return ""
    try:
        obj = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return ""
    if not isinstance(obj, dict):
        return ""
    parts = []
    for entry in _READ_EXTRACTORS[agent](obj):
        # b24 (Q3) keeps the body user-facing; b29 adds an invisible turn
        # marker so the round-trip can restore role and kind. Attachments
        # stay visible as ``label: url`` rows too (b24), while the marker
        # also carries them for machine fidelity.
        body_parts = []
        text = entry.get("text") or ""
        if text:
            body_parts.append(text)
        body_parts.extend(_attachment_line(a, workspace) for a in entry.get("attachments") or [])
        body = "\n\n".join(body_parts)
        parts.append(f"{_entry_marker(entry)}\n{body}\n\n")
    return "".join(parts)


def conversation_markdown(workspace: str, conversation_id: str, agent: str,
                          cursor: Optional[str] = None) -> Dict[str, Any]:
    """Page from a fixed end-of-file using raw byte and rendered line offsets.

    The visible Markdown is the user-facing record: message bodies plus
    ``label: url`` attachment rows, with no source-id header or
    role/name/timestamp annotations. Each turn also carries an invisible
    ``<!--aisc:entry ...-->`` marker so b29 import can rebuild the stream.
    """
    path = _conversation_path(workspace, conversation_id, agent)
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if cursor is None:
            return {"markdown": "".join(_markdown_line(line, agent, workspace) for line in stream)}
        if cursor == "start":
            offset, skip, end = 0, 0, size
            parts = []
        else:
            if not re.fullmatch(r"\d{1,20}:\d{1,20}:\d{1,20}", cursor):
                raise CliError("Invalid Markdown cursor", 2, ERROR_INVALID_ID)
            offset, skip, end = map(int, cursor.split(":"))
            if not 0 <= offset <= end <= size:
                raise CliError("Transcript changed during export", 3, ERROR_UNRESUMABLE)
            parts = []
        remaining = 256_000
        stream.seek(offset)
        while offset < end:
            raw = stream.readline(end - offset)
            if not raw:
                raise CliError("Transcript changed during export", 3, ERROR_UNRESUMABLE)
            line = _markdown_line(raw, agent, workspace)
            part = line[skip:skip + remaining]
            parts.append(part)
            remaining -= len(part)
            if skip + len(part) < len(line):
                return {"markdown": "".join(parts), "next": f"{offset}:{skip + len(part)}:{end}"}
            offset, skip = stream.tell(), 0
            if remaining == 0 and offset < end:
                return {"markdown": "".join(parts), "next": f"{offset}:0:{end}"}
    return {"markdown": "".join(parts), "next": None}



def _attachment_block(attachment: Dict[str, Any]) -> Dict[str, Any]:
    """Normalized attachment → a provider block readable by ``_read_attachment``."""
    kind = str(attachment.get("kind") or "file")
    block: Dict[str, Any] = {"type": "image" if kind == "image" else kind,
                             "name": attachment.get("name") or kind}
    if isinstance(attachment.get("url"), str):
        block["url"] = attachment["url"]
    return block


def _rebuilt_content(entry: Dict[str, Any], text: str, block_type: str) -> List[Dict[str, Any]]:
    content = [{"type": block_type, "text": text}]
    content.extend(_attachment_block(a) for a in entry.get("attachments") or [])
    return content


def _claude_entry_line(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Normalized entry → one Claude JSONL line that reads back identically."""
    role = "user" if entry.get("role") == "user" else "assistant"
    kind = entry.get("kind") or "message"
    text = entry.get("text") or ""
    line: Dict[str, Any] = {"type": role, "message": {"role": role, "content": []}}
    if entry.get("ts"):
        line["timestamp"] = entry["ts"]
    content = line["message"]["content"]
    if kind == "compact":
        line["isCompactSummary"] = True
        content.append({"type": "text", "text": text})
    elif kind == "reasoning":
        content.append({"type": "thinking", "thinking": text})
    elif kind == "tool_use":
        content.append({"type": "tool_use",
                        "id": entry.get("call_id") or f"tool-{uuid.uuid4()}",
                        "name": entry.get("name") or "tool",
                        "input": text})
    elif kind == "tool_result":
        line["type"] = line["message"]["role"] = "user"
        attachments = entry.get("attachments") or []
        raw = entry.get("text")
        if attachments:
            # None means "no text blocks", not an empty string; omitting the
            # block keeps the reader's None/'' split stable across a round-trip.
            body: Any = [] if raw is None else [{"type": "text", "text": raw}]
            body = body + [_attachment_block(a) for a in attachments]
        else:
            body = raw
        content.append({"type": "tool_result",
                        "tool_use_id": entry.get("call_id") or "", "content": body})
    elif kind == "command":
        line["type"] = line["message"]["role"] = "user"
        name, _, args = text.partition("\n")
        content.append({"type": "text", "text":
                        f"<command-name>{name}</command-name><command-args>{args}</command-args>"})
    elif kind == "prompt":
        line["type"] = line["message"]["role"] = "user"
        content.append({"type": "text", "text": f"<command-args>{text}</command-args>"})
    else:  # message / skill — skill text is recognized again by the reader
        content.extend(_rebuilt_content(entry, text, "text"))
    return line


def _codex_entry_line(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Normalized entry → one Codex rollout line that reads back identically."""
    role = "user" if entry.get("role") == "user" else "assistant"
    kind = entry.get("kind") or "message"
    text = entry.get("text") or ""
    if kind == "compact":
        line: Dict[str, Any] = {"type": "compacted", "payload": {"message": text}}
    elif kind == "reasoning":
        line = {"type": "response_item", "payload": {"type": "reasoning",
                "summary": [{"type": "summary_text", "text": text}]}}
    elif kind == "tool_use":
        line = {"type": "response_item", "payload": {"type": "function_call",
                "name": entry.get("name") or "tool",
                "call_id": entry.get("call_id") or f"call-{uuid.uuid4()}",
                "arguments": text}}
    elif kind == "tool_result":
        attachments = entry.get("attachments") or []
        raw = entry.get("text")
        if attachments:
            # Same None-vs-'' rule as the Claude builder: a missing text
            # payload must not be rewritten as an empty string block.
            output: Any = [] if raw is None else [{"type": "text", "text": raw}]
            output = output + [_attachment_block(a) for a in attachments]
        else:
            output = raw
        line = {"type": "response_item", "payload": {"type": "function_call_output",
                "call_id": entry.get("call_id") or "", "output": output}}
    elif kind == "prompt":
        line = {"type": "response_item", "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text",
                             "text": f"<command-args>{text}</command-args>"}]}}
    else:  # message (Claude-only command/skill degrade to plain text here)
        block_type = "input_text" if role == "user" else "output_text"
        payload: Dict[str, Any] = {"type": "message", "role": role,
                                   "content": _rebuilt_content(entry, text, block_type)}
        if entry.get("phase"):
            payload["phase"] = entry["phase"]
        line = {"type": "response_item", "payload": payload}
    if entry.get("ts"):
        line["timestamp"] = entry["ts"]
    return line


def _parse_exported_entries(markdown: str, workspace: str = "") -> Optional[List[Dict[str, Any]]]:
    """Turn-marker stream → normalized entries, or None for a plain Markdown
    file (b17 external import keeps its single-user-turn fallback).

    A present ``aisc:entry`` marker that cannot be parsed is corruption, not
    plain Markdown: raise instead of silently flattening the comment into a
    user turn (b29 round-trip must never lose the stream that way)."""
    matches = list(_ENTRY_MARKER_RE.finditer(markdown))
    if not matches:
        if "<!--aisc:entry" in markdown:
            raise CliError(
                message="Corrupted AISC turn marker in Markdown",
                exit_code=2,
                error_code=ERROR_INVALID_AGENT,
            )
        return None
    entries: List[Dict[str, Any]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        body = markdown[match.end():end]
        if body.endswith("\n\n"):
            body = body[:-2]
        try:
            meta = json.loads(match.group(1))
        except (ValueError, TypeError):
            raise CliError(
                message="Corrupted AISC turn marker in Markdown",
                exit_code=2,
                error_code=ERROR_INVALID_AGENT,
            )
        if not isinstance(meta, dict):
            raise CliError(
                message="Corrupted AISC turn marker in Markdown",
                exit_code=2,
                error_code=ERROR_INVALID_AGENT,
            )
        # Drop the visible attachment rows emitted after the text; the marker
        # already carries the same attachments, so text stays body-only.
        visible = "\n\n".join(
            _attachment_line(a, workspace) for a in meta.get("attachments") or []
            if isinstance(a, dict))
        if visible:
            if body == visible:
                body = ""
            elif body.endswith("\n\n" + visible):
                body = body[:-(len(visible) + 2)]
        meta["text"] = body
        entries.append(meta)
    return entries


def _import_title(entries: Optional[List[Dict[str, Any]]], markdown: str) -> str:
    if entries:
        for entry in entries:
            if entry.get("role") == "user" and (entry.get("text") or "").strip():
                return sanitize_title(entry["text"])
        for entry in entries:
            if (entry.get("text") or "").strip():
                return sanitize_title(entry["text"])
    return sanitize_title(markdown)


def import_conversation_markdown(workspace: str, markdown: str, *,
                            agent: str = "claude", title: str = "") -> Dict[str, Any]:
    """b17 (T5): import an external Markdown work record as a new unfiled
    conversation.

    b29 (D-21 full fidelity): AISC-exported Markdown carries invisible turn
    markers; they are rebuilt into the same normalized turn stream so the
    preview (``RecordContent`` + ``recordMarkdown`` over the transcript)
    renders identically. A plain external Markdown file keeps the b17
    single-user-turn fallback. The provider never owns this file, so it is
    display + list compatible only (no live resume)."""
    if agent not in _AGENTS:
        raise CliError(
            message=f"Unsupported agent: {agent}",
            exit_code=2,
            error_code=ERROR_INVALID_AGENT,
        )
    if not markdown.strip():
        raise CliError(
            message="Markdown content is empty",
            exit_code=2,
            error_code=ERROR_INVALID_AGENT,
        )
    ws_dir = _workspace_dir(workspace)
    base = ws_dir / agent / ("projects" if agent == "claude" else "sessions")
    base.mkdir(parents=True, exist_ok=True)
    conversation_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    ts = now.isoformat()
    entries = _parse_exported_entries(markdown, workspace)
    if entries is None:
        lines = [{
            "type": "user",
            "message": {"role": "user", "content": [{"type": "text", "text": markdown}]},
            "timestamp": ts,
        }]
    else:
        build = _claude_entry_line if agent == "claude" else _codex_entry_line
        lines = [build(entry) for entry in entries]
        for line in lines:
            line.setdefault("timestamp", ts)
    if agent == "codex":
        # Codex ids are derived from the rollout filename, so an imported
        # record must use the native shape to be listable/resumable-checkable.
        filename = f"rollout-{now.strftime('%Y-%m-%dT%H-%M-%S')}-{conversation_id}.jsonl"
    else:
        filename = f"{conversation_id}.jsonl"
    (base / filename).write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )
    display_title = sanitize_title(title) if title.strip() else _import_title(entries, markdown)
    return {"conversation_id": conversation_id, "agent": agent, "title": display_title}


def _pair_entries(entries, base: int = 0) -> list[dict]:
    # Pair tool results into their calls (nearest preceding unmatched match);
    # unpaired results stay standalone so nothing is silently dropped.
    open_calls: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        if entry["kind"] == "tool_use" and entry.get("call_id"):
            open_calls[entry["call_id"]] = entry
        elif entry["kind"] == "tool_result" and entry.get("call_id"):
            call = open_calls.get(entry["call_id"])
            if call is not None and "result" not in call:
                call["result"] = entry.pop("text")
                if entry.get("attachments"):
                    call["result_attachments"] = entry["attachments"]
                entry["consumed"] = True
    rendered = [e for e in entries if not e.get("consumed")]
    for i, entry in enumerate(rendered, base):
        entry["ordinal"] = i
        owner = entry.pop("_owner", None)
        if owner and "ordinal" in owner:
            owner["input"]["skills"].append({"name": entry["name"], "ordinal": i})
    return rendered


def _segment(entry: dict, base: str, offset: int) -> dict:
    text = entry.get("text") or ""
    end = offset + _SEGMENT_CHARS
    entry["text"] = text[offset:end]
    if end < len(text):
        entry["next_segment"] = f"{base}:{end}"
    if entry.get("name"):
        entry["name"] = _read_cap(entry["name"], _SEGMENT_CHARS)
    if info := entry.get("input"):
        if info["originalText"] is not None:
            info["originalText"] = entry["text"]
        for key in ("command", "arguments"):
            if info[key]:
                info[key] = info[key][:_SEGMENT_CHARS]
        if len(text) > _SEGMENT_CHARS and info.get("parts"):
            # Preserve attachment order even when a text part spans pages.
            parts, pos = [], 0
            for part in info["parts"]:
                if "attachment" in part:
                    if offset <= pos < end or (pos == end == len(text)):
                        parts.append(part)
                    continue
                value = part.get("text", "")
                piece = value[max(0, offset - pos):max(0, end - pos)]
                if piece:
                    parts.append({"text": piece})
                pos += len(value)
            info["parts"] = parts
    if offset:
        entry.pop("attachments", None)
    return entry


_WINDOW = 512 * 1024


def _linked_start(fh, start: int, stop: int) -> int:
    """Keep related native records on the same side of the seek boundary.

    Move the split only. Semantic pairing still goes through provider
    history, including its checks for session, turn and message conflicts.
    """
    if not start:
        return start
    fh.seek(start)
    links = set()
    for _ in range(16):
        if fh.tell() >= stop:
            break
        try:
            row = json.loads(fh.readline())
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        payload = row.get("payload")
        payload = payload if isinstance(payload, dict) else {}
        item = payload.get("item")
        meta = payload.get("internal_chat_message_metadata_passthrough")
        for obj in (row, payload, item, meta):
            if isinstance(obj, dict):
                for key in ("turn_id", "promptId", "parentUuid", "parent_id",
                            "message_id", "parent_message_id", "call_id"):
                    if value := _identifier(obj.get(key)):
                        links.add(value)
    if not links:
        return start
    pos = max(0, start - 2 * _WINDOW)
    fh.seek(pos)
    overlap = fh.read(start - pos)
    for link in links:
        value = re.escape(json.dumps(link, ensure_ascii=False).encode())
        match = re.search(rb'"(?:turn_id|promptId|uuid|id|message_id|call_id)"\s*:\s*' + value, overlap)
        if match:
            boundary = overlap.rfind(b"\n", 0, match.start())
            if boundary >= 0 or not pos:
                start = min(start, pos + boundary + 1)
    return start


def _window(path: Path, agent: str, stop: int) -> tuple[int, list[dict], int]:
    """Replay one deterministic JSONL window. Whole provider records only.

    A long row can extend beyond the window. Seek back one block at a time
    until at least that last row is complete, without copying the prefix.
    """
    start = stop
    with path.open("rb") as fh:
        while start:
            pos = max(0, start - _WINDOW)
            if pos == 0:
                start = 0
                break
            fh.seek(pos - 1)
            data = fh.read(start - pos + 1)
            boundary = data.find(b"\n", 0, min(len(data), stop - pos))
            if boundary != -1:
                start = pos + boundary
                break
            start = pos
        start = _linked_start(fh, start, stop)
    entries, malformed = [], 0
    for item in _conversation_entries(path, agent, start, stop):
        if item is None:
            malformed += 1
        else:
            entries.append(item)
    return start, _pair_entries(entries, start), malformed


def _read_page(path: Path, agent: str, conversation_id: str, cursor: str, tail: int) -> dict:
    stat = path.stat()
    revision = _revision(path, stat)
    if cursor == "latest":
        cursor = f"page:{revision}:{stat.st_size}:0:0"
    try:
        kind, stamp, pos, index, offset = cursor.split(":")
        pos, index, offset = int(pos), int(index), int(offset)
        if (kind not in ("title", "page", "text", "scan") or min(pos, index, offset) < 0
                or offset % _SEGMENT_CHARS or (kind in ("page", "scan") and offset)
                or (kind in ("scan", "title") and index)):
            raise ValueError
    except ValueError:
        raise CliError(message="Invalid conversation cursor", exit_code=2,
                       error_code="AISC_ERR_USAGE") from None
    result = dict(schema=CONVERSATION_READ_SCHEMA, conversation_id=conversation_id, agent=agent,
                  revision=revision, file_size=stat.st_size, total=0, start=0, messages=[],
                  malformed_lines=0, omitted_entries=0, degraded_reason=None)
    if stamp != revision or pos > stat.st_size:
        return {**result, "stale": True}
    if 0 < pos < stat.st_size:
        with path.open("rb") as fh:
            fh.seek(pos - 1)
            if fh.read(1) != b"\n":
                return {**result, "stale": True}
    if kind in ("scan", "title"):
        scan = _scan_file(path, agent, head_only=True, start=pos)
        if kind == "scan":
            result["summary"] = _scan_summary(agent, conversation_id, stat.st_size, revision, scan)
        elif scan.title:
            entry = dict(ordinal=0, role="user", kind="message", text=scan.title)
            result.update(total=1, messages=[_segment(entry, cursor.rsplit(":", 1)[0], offset)])
    else:
        start, entries, malformed = _window(path, agent, pos)
        if kind == "text":
            if index >= len(entries):
                return {**result, "stale": True}
            message = _segment(entries[index], cursor.rsplit(":", 1)[0], offset)
            result.update(total=1, messages=[message])
        else:
            right = max(0, len(entries) - index)
            left = max(0, right - min(100, max(1, tail)))
            for i in range(left, right):
                item = entries[i]
                base = f"text:{revision}:{pos}:{i}"
                if item["kind"] == "skill":
                    item.update(text="", next_segment=f"{base}:0")
                else:
                    _segment(item, base, 0)
                result["messages"].append(item)
            result.update(start=left, total=len(entries), malformed_lines=malformed if not index else 0)
            if left:
                result["earlier"] = f"page:{revision}:{pos}:{len(entries) - left}:0"
            elif start:
                result["earlier"] = f"page:{revision}:{start}:0:0"
    if _revision(path, path.stat()) != revision:
        return {**result, "stale": True, "messages": [], "summary": None}
    return result


def read_conversation(workspace: str, conversation_id: str, agent: str,
                      tail: Optional[int] = None,
                      before: Optional[int] = None,
                      cursor: Optional[str] = None) -> Dict[str, Any]:
    """Keep the legacy ordinal reader for protocol-4 clients without paging."""
    if cursor:
        return _read_page(_conversation_path(workspace, conversation_id, agent), agent,
                          conversation_id, cursor, tail or 100)
    entries: deque[Dict[str, Any]] = deque(maxlen=_READ_MAX_MESSAGES)
    omitted_entries = malformed_lines = 0
    path = _conversation_path(workspace, conversation_id, agent)
    for entry in _conversation_entries(path, agent):
        if entry is None:
            malformed_lines += 1
        else:
            if len(entries) == _READ_MAX_MESSAGES:
                omitted_entries += 1
            entries.append(entry)
    rendered = _pair_entries(entries)
    for entry in rendered:
        if info := entry.get("input"):
            for key in ("originalText", "command", "arguments"):
                if info[key] is not None:
                    info[key] = _read_cap(info[key], _READ_TEXT_CAP)
            if len(entry["text"]) > _READ_TEXT_CAP:
                info.pop("parts", None)
            if entry.get("name"):
                entry["name"] = _read_cap(entry["name"], _READ_TEXT_CAP)
        cap = _READ_TEXT_CAP
        if entry["kind"] == "reasoning":
            cap = _READ_REASONING_CAP
        elif entry["kind"] == "tool_use":
            entry["text"] = _read_cap(entry.get("text"), _READ_TOOL_CAP)
            if "result" in entry:
                entry["result"] = _read_cap(entry["result"], _READ_TOOL_CAP)
            continue
        elif entry["kind"] == "tool_result":
            cap = _READ_TOOL_CAP
        entry["text"] = _read_cap(entry.get("text"), cap)

    total = len(rendered)
    start = 0
    end = total
    if before is not None:
        end = max(0, min(int(before), total))
    if tail is not None and tail > 0:
        start = max(0, end - int(tail))
    return {
        "schema": CONVERSATION_READ_SCHEMA,
        "conversation_id": conversation_id,
        "agent": agent,
        "file_size": path.stat().st_size,
        "total": total,
        "start": start,
        "messages": rendered[start:end],
        "malformed_lines": malformed_lines,
        "degraded_reason": "malformed" if malformed_lines else None,
        "omitted_entries": omitted_entries,
    }
