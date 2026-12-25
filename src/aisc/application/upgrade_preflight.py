"""Read-only classification of installed offline packages for NSIS."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import stat

from aisc.application.bundle_fetch import forbidden_entries

DOWNLOADS = Path("aisc-bundle/container/downloads")


def _hashes(path: Path, sizes):
    # Release checksums are SHA-256. npm companion integrity uses SHA-512.
    algorithms = {64: hashlib.sha256, 128: hashlib.sha512}
    hashes = [factory() for size, factory in algorithms.items()
              if size in sizes]
    if not hashes:
        return []
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            for digest in hashes:
                digest.update(chunk)
    return [h.hexdigest() for h in hashes]


def sha256(path: Path) -> str:
    return _hashes(path, {64})[0]


def _matches(path: Path, digests: list[str]) -> bool:
    sizes = {len(d) for d in digests if isinstance(d, str)}
    return any(value in digests for value in _hashes(path, sizes))


def _linked(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def check_downloads(install_dir: Path, manifest: Path) -> dict:
    """Trust only the incoming installer's catalog, never the installed copy."""
    catalog = json.loads(manifest.read_text(encoding="utf-8"))
    result = classify_downloads(install_dir, catalog)
    # The registry check already rules out Workbench and its uninstallers.
    # These other top-level destinations can belong to a standalone install.
    for name in ("aisc.exe", "wg-transcode.ps1"):
        try:
            (install_dir / name).lstat()
        except FileNotFoundError:
            continue
        result["conflicts"].append(name)
    return result


def release_digests(catalog: dict, name: str) -> list[str]:
    digests = list(catalog["history"].get(name, []))
    if name in catalog["candidate"]:
        digests.append(catalog["candidate"][name])
    return digests


def classify_downloads(install_dir: Path, catalog: dict) -> dict:
    candidate = catalog["candidate"]
    if not candidate:
        raise ValueError("empty download catalog")
    replacements = {name.casefold() for name in candidate}
    result = {"conflicts": [], "obsolete": [], "protected": []}
    directory = install_dir
    for part in (".", *DOWNLOADS.parts):
        directory /= part
        try:
            info = directory.lstat()
        except FileNotFoundError:
            break
        if _linked(info) or not stat.S_ISDIR(info.st_mode):
            result["conflicts"].append(directory.relative_to(install_dir).as_posix())
            return result

    bundle = install_dir / "aisc-bundle"
    for _, name in forbidden_entries(bundle):
        result["conflicts"].append(f"aisc-bundle/{name}")
    if not directory.exists():
        return result
    for path in sorted(directory.iterdir(), key=lambda p: p.name):
        name = path.name
        relative = (DOWNLOADS / name).as_posix()
        info = path.lstat()
        if (not _linked(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and _matches(path, release_digests(catalog, name))):
            if name not in candidate:
                result["obsolete"].append(relative)
            continue
        result["protected"].append(relative)
        # Match the Windows globs in verify_staged_bundle, including case aliases.
        key = name.casefold()
        if (key in replacements or
                (key.startswith(("codex-", "claude-code-")) and key.endswith(".tgz")) or
                (key.startswith("yazi-") and key.endswith(".zip"))):
            result["conflicts"].append(relative)
    return result
