import runpy
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def test_gate_snapshot_detects_rewrites_and_additions(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    git("init", "-q")
    path = tmp_path / "计划.md"
    path.write_text("a")
    git("add", ".")
    git("-c", "user.name=test", "-c", "user.email=test@example.org",
        "commit", "-qm", "baseline")
    state = runpy.run_path(str(SCRIPTS / "agent-gates.py"))["state"]
    state.__globals__["ROOT"] = tmp_path
    path.write_text("b")
    first = state()
    assert first == state()
    path.write_text("c")
    assert first != state()
    second = state()
    extra = tmp_path / "new.md"
    extra.write_text("1")
    assert second != state()
    third = state()
    extra.write_text("2")
    assert third != state()


def test_paginated_inventory_rejects_missing_duplicate_or_partial_results():
    inventory = runpy.run_path(str(SCRIPTS / "agent-inspect.py"))["inventory"]
    page = dict(total=2, partial=False, numbers=[160])
    last = dict(page, numbers=[133])
    assert inventory([page, last]) == [133, 160]
    for pages in ([], [page], [page, page], [page, dict(last, partial=True)]):
        with pytest.raises(ValueError):
            inventory(pages)


def test_diagnostics_keep_exit_and_only_known_events(tmp_path, capsys):
    diagnose = runpy.run_path(str(SCRIPTS / "agent-inspect.py"))["diagnose"]
    diagnose.__globals__["ROOT"] = tmp_path
    assert diagnose([sys.executable, "-c", "print('FAIL private-value'); exit(7)"]) == 7
    log, = tmp_path.rglob("*.log")
    assert log.read_text().strip() == "1 FAIL"
    assert "private-value" not in capsys.readouterr().out
