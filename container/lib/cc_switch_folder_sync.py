#!/usr/bin/python3
"""One-way reconcile: cc-switch management folder -> Claude / Codex (D-11).

The cc-switch management folder (``CC_SWITCH_CONFIG_DIR``) is the single
source of truth for skills.  ``reconcile`` scans ``<config-dir>/skills``,
brings the cc-switch database in line with the folders, and runs cc-switch's
own ``skills sync`` so both engines (copy / symlink mode) see the same content.

Semantics (2.2.2 D-11):
* new folder     -> registered with ``enabled_claude = enabled_codex = 1``
* deleted folder -> ``cc-switch skills uninstall <folder>`` drops the DB row
                    and the Claude/Codex entries; the source is already gone
                    and is never recreated or touched
* edited folder  -> ``cc-switch skills sync`` refreshes both engines

The folder scan generalises the factory-skill loop in
``container/cc_switch_skills.py`` (``synchronize``): that helper only knows the
bundled skill list, while this module reconciles every folder the user adds.
"""

from __future__ import annotations

import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional

_SIMPLE_NAME = re.compile(r"^[^/\\\x00]+$")


def _is_simple_name(name: str) -> bool:
    return bool(_SIMPLE_NAME.match(name)) and name not in (".", "..")


def _frontmatter(skill_dir: Path) -> tuple[str, str]:
    """Read ``name`` / ``description`` from SKILL.md frontmatter (best-effort)."""
    try:
        text = (skill_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", ""
    if not text.startswith("---"):
        return "", ""
    end = text.find("\n---", 3)
    if end < 0:
        return "", ""
    values: dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        if key not in ("name", "description"):
            continue
        values.setdefault(key, value.strip().strip('"').strip("'"))
    return values.get("name", ""), values.get("description", "")


def _run_cc_switch(args: list[str], *, timeout: float = 120.0) -> str:
    proc = subprocess.run(
        ["cc-switch", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(f"cc-switch {' '.join(args)} exit {proc.returncode}: {tail}")
    return proc.stdout or ""


def reconcile(
    config_dir: Path,
    *,
    only: Optional[str] = None,
    runner: Optional[Callable[[list[str]], str]] = None,
) -> dict[str, object]:
    """Reconcile one skill folder (``only``) or the whole management folder.

    Returns ``{"added": [...], "removed": [...], "synced": bool}``.  The source
    folder is never modified; ``cc-switch skills sync`` performs the one-way
    copy/symlink into Claude and Codex.
    """
    runner = runner or _run_cc_switch
    config_dir = Path(config_dir)
    skills_root = config_dir / "skills"
    skills_root.mkdir(parents=True, exist_ok=True)
    db_path = config_dir / "cc-switch.db"
    if not db_path.is_file():
        return {"added": [], "removed": [], "synced": False}

    added: list[str] = []
    removed: list[str] = []
    connection = sqlite3.connect(str(db_path), timeout=30)
    try:
        rows = connection.execute(
            "SELECT id, name, directory FROM skills ORDER BY id"
        ).fetchall()
        by_directory: dict[str, list[tuple[str, str, str]]] = {}
        existing_ids = set()
        for row in rows:
            by_directory.setdefault(row[2] or "", []).append(row)
            existing_ids.add(row[0] or "")
        on_disk = {
            entry.name
            for entry in skills_root.iterdir()
            if entry.is_dir() and _is_simple_name(entry.name)
        }
        targets = [only] if only is not None else sorted(set(by_directory) | on_disk)
        now = int(time.time())
        for name in targets:
            if not name or not _is_simple_name(name):
                continue
            source = skills_root / name
            if source.is_dir():
                if name in by_directory:
                    continue
                _, description = _frontmatter(source)
                # cc-switch's CLI (enable/disable/uninstall/set-apps) addresses
                # skills by name, so the folder name is the stable identity;
                # the SKILL.md description is still surfaced in the UI.
                row_id = name
                if row_id in existing_ids:
                    row_id = f"aisc-folder:{name}"
                    suffix = 1
                    while row_id in existing_ids:
                        row_id = f"aisc-folder:{name}-{suffix}"
                        suffix += 1
                connection.execute(
                    """
                    INSERT INTO skills (
                        id, name, description, directory,
                        enabled_claude, enabled_codex, installed_at, updated_at
                    ) VALUES (?, ?, ?, ?, 1, 1, ?, ?)
                    """,
                    (row_id, name, description, name, now, now),
                )
                existing_ids.add(row_id)
                added.append(name)
                continue
            if name in by_directory:
                # The source folder was deleted.  Native uninstall removes the
                # DB row plus Claude/Codex entries and never touches the
                # management folder; the DELETE keeps the DB consistent even
                # if the CLI version refuses the row.
                try:
                    runner(["skills", "uninstall", name])
                except Exception:
                    pass
                connection.execute("DELETE FROM skills WHERE directory = ?", (name,))
                removed.append(name)
        connection.commit()
    finally:
        connection.close()

    runner(["skills", "sync"])
    return {"added": sorted(added), "removed": sorted(removed), "synced": True}
