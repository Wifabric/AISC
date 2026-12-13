"""Install the private NSIS payload before NSIS publishes registration."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import stat
import tempfile

from aisc.application.bundle_fetch import verify_staged_bundle
from aisc.application.upgrade_preflight import (
    DOWNLOADS, _linked, _matches, classify_downloads, release_digests,
)

CATALOG = Path("aisc-bundle/config/upgrade-downloads.json")


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def _inventory(stage: Path) -> tuple[dict[Path, str], dict]:
    if {p.name for p in stage.iterdir()} != {
        "aisc-bundle", "aisc.exe", "workbench.exe", "wg-transcode.ps1", "uninstall.exe"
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
        files[path.relative_to(stage)] = _digest(path)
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
        self.written: list[Path] = []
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

    def replace(self, stage: Path, relative: Path, catalog: dict):
        destination = self.target / relative
        for directory in reversed(relative.parents):
            if directory != Path("."):
                _directory(self.target / directory, self.created)
        self.save(relative, catalog)
        with (stage / relative).open("rb") as source, destination.open("xb") as output:
            self.written.append(destination)
            shutil.copyfileobj(source, output)

    def rollback(self) -> bool:
        restored = True
        for path in reversed(self.written):
            if path not in self.saved:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    restored = False
        for path, original in reversed(self.saved.items()):
            try:
                original.replace(path)
            except OSError:
                restored = False
        # Retain recoverable originals if even restoration was blocked.
        if restored and self.backup is not None:
            shutil.rmtree(self.backup, ignore_errors=True)
        for directory in reversed(self.created):
            try:
                directory.rmdir()
            except OSError:
                restored = False
        return restored


def install_payload(stage: Path, target: Path):
    transaction = _Replacement(target)
    code = 43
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
        code = 44
        transaction.begin()
        for obsolete in plan["obsolete"]:
            transaction.save(Path(obsolete), catalog)
        for relative in sorted(files):
            transaction.replace(stage, relative, catalog)
        code = 45
        if verify_staged_bundle(target / "aisc-bundle") or any(
            _digest(target / p) != digest for p, digest in files.items()
        ):
            raise ValueError("installed payload mismatch")
    except Exception:
        if not transaction.rollback():
            code = 46
        return {"installed": False}, code, []
    assert transaction.backup is not None
    shutil.rmtree(transaction.backup, ignore_errors=True)
    return {"installed": True}, 0, []
