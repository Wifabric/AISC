"""Windows upgrade preflight, through the same CLI that NSIS extracts."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DOWNLOADS = Path("aisc-bundle/container/downloads")


def run_preflight(tmp_path, candidate, history=None):
    manifest = tmp_path / "downloads.json"
    manifest.write_text(json.dumps({"candidate": candidate, "history": history or {}}))
    report = tmp_path / "report.json"
    proc = subprocess.run(
        [sys.executable, "-m", "aisc", "maintenance", "upgrade-preflight",
         "--install-dir", str(tmp_path / "old"), "--manifest", str(manifest),
         "--report", str(report)],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, capture_output=True,
    )
    assert report.exists(), proc.stderr
    return proc.returncode, json.loads(report.read_text(encoding="utf-8"))


def test_independent_cli_and_helper_block_install_before_any_write(tmp_path):
    target = tmp_path / "old"
    target.mkdir()
    original = {"aisc.exe": b"independent", "wg-transcode.ps1": b"private", "aisc-other.exe": b"user"}
    for name, body in original.items():
        (target / name).write_bytes(body)
    status, report = run_preflight(tmp_path, {"country.mmdb": "0" * 64})
    assert status != 0
    assert set(report["conflicts"]) == {"aisc.exe", "wg-transcode.ps1"}
    assert {p.name: p.read_bytes() for p in target.iterdir()} == original
    (target / "aisc.exe").unlink()
    (target / "wg-transcode.ps1").unlink()
    assert run_preflight(tmp_path, {"country.mmdb": "0" * 64})[0] == 0
    assert (target / "aisc-other.exe").read_bytes() == b"user"


def test_modified_replacement_blocks_before_write(tmp_path):
    dl = tmp_path / "old" / DOWNLOADS
    dl.mkdir(parents=True)
    (dl / "country.mmdb").write_bytes(b"user edits")
    status, report = run_preflight(tmp_path, {"country.mmdb": "0" * 64})
    assert status != 0
    assert report["conflicts"] == ["aisc-bundle/container/downloads/country.mmdb"]
    assert (dl / "country.mmdb").read_bytes() == b"user edits"


def test_multiple_releases_unproven_files_and_user_data(tmp_path):
    dl = tmp_path / "old" / DOWNLOADS
    dl.mkdir(parents=True)
    for name in ("codex-old.tgz", "claude-code-old.tgz", "yazi-custom.zip",
                 "cc-switch-user.tar.gz", "codex-unknown.tgz", "笔记.txt"):
        (dl / name).write_bytes(b"abc")
    known = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    status, report = run_preflight(tmp_path, {"codex-new.tgz": known}, {
        "codex-old.tgz": [known], "claude-code-old.tgz": [known],
        "yazi-custom.zip": [], "cc-switch-user.tar.gz": ["0" * 64],
    })
    assert status != 0
    assert report["obsolete"] == [
        "aisc-bundle/container/downloads/claude-code-old.tgz",
        "aisc-bundle/container/downloads/codex-old.tgz",
    ]
    assert report["conflicts"] == [
        "aisc-bundle/container/downloads/codex-unknown.tgz",
        "aisc-bundle/container/downloads/yazi-custom.zip",
    ]
    assert "aisc-bundle/container/downloads/笔记.txt" in report["protected"]
    assert "aisc-bundle/container/downloads/cc-switch-user.tar.gz" in report["protected"]
    assert all(p.read_bytes() == b"abc" for p in dl.iterdir())


def test_fresh_then_known_and_unrelated_files_can_proceed(tmp_path):
    candidate = {"codex-new.tgz": "0" * 64}
    assert run_preflight(tmp_path, candidate)[0] == 0
    dl = tmp_path / "old" / DOWNLOADS
    dl.mkdir(parents=True)
    (dl / "notes.txt").write_text("keep")
    (dl / "codex-old.tgz").write_bytes(b"abc")
    status, report = run_preflight(tmp_path, candidate, {
        "codex-old.tgz": ["ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"]
    })
    assert status == 0
    assert report["obsolete"] == ["aisc-bundle/container/downloads/codex-old.tgz"]
    assert (dl / "notes.txt").read_text() == "keep"


def test_strict_bundle_conflicts_are_reported_before_replacement(tmp_path):
    root = tmp_path / "old" / "aisc-bundle"
    paths = ["container/downloads/user.pyc", "config/.env", "extra/sub/api-keys",
             "container/downloads/nested/.git-credentials", "apps/__pycache__",
             "tests", "config/.pytest_cache-private"]
    for name in paths:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.name in {"user.pyc", ".env", "api-keys", ".git-credentials"}:
            path.write_bytes(b"keep")
        else:
            path.mkdir()
    status, report = run_preflight(tmp_path, {"x.dat": "0" * 64})
    assert status != 0
    expected = {"aisc-bundle/" + name for name in paths}
    assert set(report["conflicts"]) == expected
    assert set((tmp_path / "report.json.txt").read_text(encoding="utf-16-le").splitlines()) == expected
