"""Install the private NSIS payload and register it before discarding backups."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
import shutil
import stat
import tempfile

from aisc.application.bundle_fetch import verify_staged_bundle
from aisc.application.upgrade_preflight import (
    DOWNLOADS, _linked, _matches, classify_downloads, release_digests, sha256,
)

CATALOG = Path("aisc-bundle/config/upgrade-downloads.json")


STAGE_FAILED = 43
REPLACEMENT_FAILED = 44
VERIFICATION_FAILED = 45
ROLLBACK_BLOCKED = 46
CLEANUP_PENDING = 48


def _move_exclusive(source: Path, destination: Path):
    if os.name == "nt":
        source.rename(destination)  # Windows refuses existing destinations.
    else:
        os.link(source, destination, follow_symlinks=False)
        source.unlink()


def _cleanup(backup: Path) -> bool:
    for delay in (0, 0.1, 0.3):
        time.sleep(delay)
        try:
            shutil.rmtree(backup)
            return True
        except OSError:
            if not backup.exists():
                return True
    return False


def _inventory(stage: Path) -> tuple[dict[Path, str], dict]:
    if {p.name for p in stage.iterdir()} != {
        "aisc-bundle", "aisc.exe", "workbench.exe", "wg-transcode.ps1",
        "uninstall.exe", "uninstall-ui.exe",
    }:
        raise ValueError("unexpected NSIS payload")
    files = {}
    for path in stage.rglob("*"):
        info = path.lstat()
        if _linked(info):
            raise ValueError("linked payload")
        if stat.S_ISDIR(info.st_mode) and (path.parent != stage or path.name == "aisc-bundle"):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("invalid payload file")
        files[path.relative_to(stage)] = sha256(path)
    catalog = json.loads((stage / CATALOG).read_text(encoding="utf-8"))
    if {p.name: digest for p, digest in files.items() if p.parent == DOWNLOADS} != catalog["candidate"]:
        raise ValueError("download inventory mismatch")
    if verify_staged_bundle(stage / "aisc-bundle"):
        raise ValueError("invalid staged bundle")
    return files, catalog


def _directory(path: Path, created: list[Path]) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        path.mkdir()
        created.append(path)
        return
    if _linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("unsafe install directory")


class _Replacement:
    """Keep originals on the destination volume. Never remove an entire user tree."""

    def __init__(self, target: Path):
        self.target = target
        self.created: list[Path] = []
        self.saved: dict[Path, Path] = {}
        self.written: dict[Path, tuple[os.stat_result, str]] = {}
        self.backup: Path | None = None

    def begin(self):
        for directory in reversed(self.target.parents):
            _directory(directory, self.created)
        _directory(self.target, self.created)
        self.backup = Path(tempfile.mkdtemp(prefix=".aisc-rollback-", dir=self.target))

    def save(self, relative: Path, catalog: dict):
        assert self.backup is not None
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("unsafe replacement path")
        path = self.target / relative
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("unsafe destination")
        # Keep backups short even when the installed resource nearly fills
        # MAX_PATH. Record the mapping before moving anything, including for
        # manual recovery when Windows denies a rollback rename.
        original = self.backup / str(len(self.saved))
        with (self.backup / "files.jsonl").open("a", encoding="utf-8") as index:
            index.write(json.dumps({original.name: relative.as_posix()}) + "\n")
        # A preflight result is not authority to move a file edited since then.
        allowed = release_digests(catalog, relative.name) if relative.parent == DOWNLOADS else None
        if allowed is not None and not _matches(path, allowed):
            raise ValueError("download changed before replacement")
        path.rename(original)
        self.saved[path] = original
        if allowed is not None and not _matches(original, allowed):
            raise ValueError("download changed during replacement")

    def replace(self, stage: Path, relative: Path, catalog: dict, digest: str):
        destination = self.target / relative
        for directory in reversed(relative.parents):
            if directory != Path("."):
                _directory(self.target / directory, self.created)
        self.save(relative, catalog)
        # Publish only complete copies. A short write stays in private storage.
        assert self.backup is not None
        pending = self.backup / "pending"
        with (stage / relative).open("rb") as source, pending.open("xb") as output:
            shutil.copyfileobj(source, output)
        info = pending.lstat()
        _move_exclusive(pending, destination)
        self.written[destination] = info, digest

    def rollback(self, restored=True) -> bool:
        for number, (path, (identity, digest)) in enumerate(reversed(self.written.items())):
            assert self.backup is not None
            # Check the actual displaced object, never unlink a name after a
            # check at that name. Concurrent edits must survive even on failure.
            displaced = self.backup / ("undo-" + str(number))
            try:
                _move_exclusive(path, displaced)
            except FileNotFoundError:
                continue
            except OSError:
                restored = False
                continue
            try:
                info = displaced.lstat()
                if (_linked(info) or info.st_nlink != 1 or not os.path.samestat(identity, info)
                        or sha256(displaced) != digest):
                    restored = False
                    _move_exclusive(displaced, path)
                else:
                    displaced.unlink()
            except OSError:
                restored = False
                if displaced.exists():
                    try:
                        _move_exclusive(displaced, path)
                    except OSError:
                        pass  # Retained in backup with the originals.
        for path, original in reversed(self.saved.items()):
            try:
                _move_exclusive(original, path)
            except OSError:
                restored = False
        # Retain recoverable originals if even restoration was blocked.
        if restored and self.backup is not None:
            restored = _cleanup(self.backup)
        for directory in reversed(self.created):
            try:
                directory.rmdir()
            except OSError:
                restored = False
        return restored


def install_payload(stage: Path, target: Path, registration=None):
    transaction = _Replacement(target)
    code = STAGE_FAILED
    try:
        if (not stage.is_absolute() or not target.is_absolute() or target == target.parent
                or ".." in target.parts or _linked(stage.lstat())):
            raise ValueError("unsafe root")
        candidate, installed = stage.resolve(), target.resolve()
        if candidate.is_relative_to(installed) or installed.is_relative_to(candidate):
            raise ValueError("overlapping roots")
        files, catalog = _inventory(stage)
        plan = classify_downloads(target, catalog)
        if plan["conflicts"]:
            raise ValueError("download conflict")
        if registration:
            registration.snapshot(stage, target)
        code = REPLACEMENT_FAILED
        transaction.begin()
        for obsolete in plan["obsolete"]:
            transaction.save(Path(obsolete), catalog)
        for relative in sorted(files):
            transaction.replace(stage, relative, catalog, files[relative])
        code = VERIFICATION_FAILED
        if verify_staged_bundle(target / "aisc-bundle") or any(
            sha256(target / p) != digest for p, digest in files.items()
        ):
            raise ValueError("installed payload mismatch")
        if registration:
            registration.publish()
    except Exception:
        restored = registration is None or registration.rollback()
        if not transaction.rollback(restored):
            code = ROLLBACK_BLOCKED
        return {"installed": False}, code, []
    assert transaction.backup is not None
    clean = _cleanup(transaction.backup)
    return {"installed": True, "cleanup_pending": not clean}, 0, []
