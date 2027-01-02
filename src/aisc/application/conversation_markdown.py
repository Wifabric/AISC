"""Versioned Markdown frames. Offsets count Unicode code points, never UTF-8 bytes."""
from __future__ import annotations

import html
import json
import os
import re
from typing import Any, Dict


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


_PREFIX = "<!--aisc:entry "
_FIELDS = ("role", "kind", "ts", "phase", "call_id", "name", "_id", "_owner_id")


def _escape(text: str) -> str:
    # Keep Markdown formatting, but user HTML must never close a skill fold.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace("\r", "&#13;")


def _fold(name: str) -> tuple[str, str]:
    return "<details><summary>" + html.escape(name) + "</summary>\n\n<pre>", "</pre>\n\n</details>"


def encode_entry(entry: dict, workspace: str, redact) -> str:
    meta = {key: redact(value) if isinstance(value, str) else value
            for key in _FIELDS if (value := entry.get(key)) is not None}
    text = redact(entry.get("text") or "")
    body = _escape(text)
    if entry.get("text") is None:
        meta["null"] = True
    if entry["kind"] == "skill":
        head, tail = _fold(meta["name"])
        body = head + body + tail
    meta["length"] = len(body)
    if info := entry.get("input"):
        data = meta["input"] = {"source": info["source"], "reconstruction": info["reconstruction"],
                                "original": info["originalText"] is not None}
        for key in ("command", "arguments"):
            if info[key] is None:
                continue
            value = redact(info[key])
            pos = text.rfind(value) if key == "arguments" else text.find(value)
            if pos >= 0:
                data[key] = [pos, len(value)]
            else:
                # Original spelling and structured command can differ.
                data[key] = value
        if info["command"]:
            meta.pop("name", None)
        if "parts" in info and text == entry["text"]:
            data["parts"] = [len(part["text"]) if "text" in part else -1 - part["attachment"]
                             for part in info["parts"]]
    if "attachments" in entry:
        meta["attachments"] = []
        for raw in entry["attachments"]:
            attachment = {k: redact(v) for k, v in raw.items()}
            line = _escape(redact(_attachment_line(attachment, workspace)))
            # Embedded data URIs already appear in full on the visible row.
            if "url" in attachment and attachment["url"] == _attachment_path(attachment["url"], workspace):
                attachment["url"] = len(_escape(attachment["url"]))
            meta["attachments"].append([len(line), attachment])
            body += "\n\n" + line
    payload = json.dumps({"version": 2, **meta}, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("--", "\\u002d\\u002d")
    return f"{_PREFIX}{payload}-->\n{body}\n\n"


def _require(condition):
    if not condition:
        raise ValueError("invalid Markdown frame")


def _number(value, limit):
    _require(type(value) is int and 0 <= value <= limit)
    return value


def _input(data, text, attachments):
    _require(isinstance(data, dict) and type(data["original"]) is bool)
    _require(isinstance(data["source"], str) and data["reconstruction"] in ("original", "reconstructed", "missing"))
    info = dict(source=data["source"], reconstruction=data["reconstruction"], skills=[],
                originalText=text if data["original"] else None)
    for key in ("command", "arguments"):
        value = data.get(key)
        if isinstance(value, list):
            start, length = value
            _number(start, len(text))
            _number(length, len(text) - start)
            value = text[start:start + length]
        _require(value is None or isinstance(value, str))
        info[key] = value
    if "parts" in data:
        parts, pos, index = [], 0, 0
        _require(isinstance(data["parts"], list))
        for n in data["parts"]:
            _require(type(n) is int)
            if n < 0:
                _require(-1 - n == index)
                parts.append({"attachment": index})
                index += 1
            else:
                parts.append({"text": text[pos:pos + n]})
                pos += n
        _require(pos == len(text) and index == len(attachments))
        info["parts"] = parts
    return info


def _decode_frame(doc: str, pos: int, meta: dict, entries: list) -> tuple[dict, int]:
    _require(meta["version"] == 2 and _number(meta["_id"], len(entries)) == len(entries))
    entry = {key: meta[key] for key in _FIELDS if key in meta}
    entry.setdefault("ts", None)
    end = pos + _number(meta["length"], len(doc) - pos)
    body = doc[pos:end]
    if entry["kind"] == "skill":
        _require(isinstance(entry["name"], str))
        head, tail = _fold(entry["name"])
        _require(body.startswith(head) and body.endswith(tail))
        body = body[len(head):-len(tail)]
    text = html.unescape(body)
    _require("null" not in meta or (meta["null"] is True and not text))
    entry["text"] = None if meta.get("null") else text
    if "attachments" in meta:
        _require(isinstance(meta["attachments"], list))
        entry["attachments"] = []
        for size, attachment in meta["attachments"]:
            _require(doc.startswith("\n\n", end) and isinstance(attachment, dict))
            start = end + 2
            end = start + _number(size, len(doc) - start)
            if type(attachment.get("url")) is int:
                length = _number(attachment["url"], size)
                attachment["url"] = html.unescape(doc[end - length:end])
            entry["attachments"].append(attachment)
    if "input" in meta:
        info = entry["input"] = _input(meta["input"], text, entry.get("attachments", []))
        if info["command"]:
            entry["name"] = info["command"]
    if "_owner_id" in entry:
        owner = entries[_number(entry["_owner_id"], len(entries) - 1)]
        _require(entry["kind"] == "skill" and "input" in owner and owner["kind"] != "skill")
    _require(doc.startswith("\n\n", end))
    return entry, end + 2


_FENCE = re.compile(r" {0,3}([~]{3,}|[\x60]{3,})")


def _legacy_frame(doc: str, pos: int, meta: dict, workspace: str):
    # b29 has no lengths. Recognize only blank-line boundaries outside
    # fenced examples, after a real marker at the beginning of the file.
    end, fence = pos, ""
    while end < len(doc):
        line_end = doc.find("\n", end)
        if line_end < 0:
            line_end = len(doc)
        line = doc[end:line_end]
        if match := _FENCE.match(line):
            token = match[1]
            if not fence:
                fence = token
            elif token.startswith(fence) and not line[match.end():].strip():
                fence = ""
        elif not fence and doc[end - 2:end] == "\n\n" and line.startswith("<!--aisc:entry"):
            break
        end = line_end + 1
    entry = {k: meta[k] for k in ("role", "kind", "name", "phase", "ts", "call_id", "attachments") if k in meta}
    entry.setdefault("ts", None)
    body = doc[pos:end].removesuffix("\n\n")
    for attachment in reversed(entry.get("attachments", [])):
        _require(isinstance(attachment, dict))
        row = _attachment_line(attachment, workspace)
        if body == row:
            body = ""
        else:
            body = body.removesuffix("\n\n" + row)
    entry["text"] = body
    return entry, end


def _validate(entry: dict, redact):
    allowed = {"user": ("message", "command", "prompt", "skill"),
               "assistant": ("message", "tool_use", "reasoning", "compact"), "tool": ("tool_result",)}
    _require(entry["kind"] in allowed[entry["role"]])
    if entry["kind"] in ("skill", "command"):
        _require(isinstance(entry["name"], str))
    parts = entry.get("input", {}).get("parts")
    for key in ("name", "phase", "call_id", "ts", "text"):
        if entry.get(key) is not None:
            _require(isinstance(entry[key], str))
            entry[key] = redact(entry[key], parts) if key == "text" and parts else redact(entry[key])
    _require(isinstance(entry.get("attachments", []), list))
    for attachment in entry.get("attachments", []):
        _require(attachment["kind"] in ("file", "audio", "video", "image"))
        for key, value in attachment.items():
            _require(key in ("name", "kind", "url", "detail") and isinstance(value, str))
            attachment[key] = redact(value)
    if info := entry.get("input"):
        _require(entry["role"] == "user" and isinstance(entry["text"], str))
        if info["originalText"] is not None:
            info["originalText"] = entry["text"]
        for key in ("command", "arguments", "source"):
            if info[key] is not None:
                info[key] = redact(info[key])


def copy_entry(row, redact):
    """Older records may store pre-redaction text blocks beside a safe body."""
    try:
        entry = row["entry"]
        info = entry.get("input", {})
        parts = info.pop("parts", None)
        _validate(entry, redact)
        if info:
            info["skills"] = []
        if isinstance(parts, list):
            blocks, index = [], 0
            for part in parts:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    blocks.append({"text": part["text"]})
                elif isinstance(part, dict) and part.get("attachment") == index:
                    blocks.append({"attachment": index})
                    index += 1
                else:
                    break
            else:
                text = "".join(b.get("text", "") for b in blocks)
                if index == len(entry.get("attachments", [])) and redact(text, blocks) == entry["text"]:
                    info["parts"] = blocks
        return entry
    except (KeyError, ValueError, AttributeError, TypeError):
        return None


def _unique_fields(pairs):
    fields = dict(pairs)
    _require(len(fields) == len(pairs))
    return fields


def decode_entries(markdown: str, workspace: str, redact):
    doc = markdown.removeprefix("\ufeff").replace("\r\n", "\n")
    if not doc.startswith("<!--aisc:entry"):
        return None
    entries = []
    version = None
    pos = 0
    while pos < len(doc):
        _require(doc.startswith(_PREFIX, pos))
        end = doc.index("\n", pos)
        _require(doc[end - 3:end] == "-->")
        meta = json.loads(doc[pos + len(_PREFIX):end - 3], object_pairs_hook=_unique_fields)
        _require(isinstance(meta, dict))
        pos = end + 1
        if not entries:
            version = meta.get("version", 1)
        _require(type(version) is int and meta.get("version", 1) == version)
        if version == 1:
            _require("length" not in meta)
            entry, pos = _legacy_frame(doc, pos, meta, workspace)
        else:
            entry, pos = _decode_frame(doc, pos, meta, entries)
        _validate(entry, redact)
        json.dumps(entry, ensure_ascii=False).encode("utf8")  # Reject unpaired surrogate escapes.
        entries.append(entry)
    return entries
