"""Run the real gate driver against tiny disposable worktrees."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="Linux shell harness")


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=t@example.org", *args],
                       cwd=tmp_path, check=True)
    git("init", "-q")
    for directory in ("scripts", "tools", "src", "tests", "container", "workbench/src-tauri",
                      "docs/plans/1.2.3-dev-plans", "bin", ".venv/bin"):
        (tmp_path / directory).mkdir(parents=True)
    for script in ("local-gates.sh", "setup-subagent-worktree.sh", "gate-scope.sh", "plan-phase.py"):
        shutil.copy(ROOT / "scripts" / script, tmp_path / "scripts")
    for script in ("scripts/check-plan-consistency.sh", "scripts/check-release-deps.sh",
                   "tools/vendor-verify.sh", "bin/npx", ".venv/bin/python"):
        path = tmp_path / script
        path.write_text('#!/bin/sh\necho "ran $0 $*"\n')
        path.chmod(0o755)
    (tmp_path / "docs/plans/1.2.3-dev-plans/README.md").write_text("**状态：阶段 4（实施）**\n")
    (tmp_path / "workbench/tracked.ts").touch()
    git("add", ".")
    git("commit", "-qm", "base")
    git("branch", "origin/develop")
    git("branch", "1.2.3-owner-integration")
    return git


def run(root, *args, script="local-gates.sh"):
    for command in ("bash", "dirname", "basename", "git", "sed", "grep", "mktemp",
                    "rm", "tail", "cat", "sort", "tr", "uname", "python3"):
        dest = root / "bin" / command
        if not dest.exists():
            dest.symlink_to(shutil.which(command))
    return subprocess.run(["bash", "scripts/" + script, *args], cwd=root, text=True,
                          capture_output=True, env=dict(os.environ, HOME=str(root), AISC_DOCKER_SCOPE="",
                          AISC_RUST_CI_RUN="",
                          PATH=f"{root}/bin"))


def test_scope_includes_all_four_sources(repo, tmp_path):
    (tmp_path / "tests/a").touch()
    repo("add", "tests")
    repo("commit", "-qm", "python")
    (tmp_path / "container/a").touch()
    repo("add", "container")
    (tmp_path / "workbench/src-tauri/新文件.rs").touch()
    (tmp_path / "workbench/tracked.ts").write_text("edit")
    (tmp_path / "scripts/check-plan-consistency.sh").write_text("echo ok")
    result = run(tmp_path, "--scoped")
    assert "python full tests" in result.stdout
    assert "vendor verify" in result.stdout
    assert "vitest run" in result.stdout
    assert "LOCAL GATES: PARTIAL" in result.stdout
    assert result.returncode == 0


def test_release_cannot_skip_required_checks(repo, tmp_path):
    assert run(tmp_path, "--release", "--scoped").returncode != 0
    result = run(tmp_path, "--release")
    assert result.returncode != 0
    assert "PARTIAL" in result.stdout
    assert "ALL GREEN" not in result.stdout


def test_scope_no_change_and_missing_baseline(repo, tmp_path):
    result = run(tmp_path, "--scoped")
    assert "N/A" in result.stdout and "LOCAL GATES: PASS" in result.stdout
    repo("branch", "-D", "origin/develop")
    assert run(tmp_path, "--scoped").returncode != 0


def test_setup_checks_tip_before_linking(repo, tmp_path):
    script = "setup-subagent-worktree.sh"
    assert run(tmp_path, "--check-only", script=script).returncode == 0
    plan = tmp_path / "docs/plans/1.2.3-dev-plans/README.md"
    marker = "<!-- version-cycle:phases=1-5 -->\n"
    plan.write_text(marker + "**状态：阶段 6**\n", encoding="utf8")
    assert run(tmp_path, "--check-only", script=script).returncode != 0
    plan.write_text(marker + "**状态：阶段 2**\n", encoding="utf8")
    assert run(tmp_path, "--check-only", script=script).returncode == 0
    repo("tag", "1.2.3-tag-integration")
    assert run(tmp_path, "--check-only", "1.2.3-tag-integration", script=script).returncode != 0
    repo("commit", "--allow-empty", "-qm", "other")
    (tmp_path / "keep").write_text("keep")
    result = run(tmp_path, "--check-only", script=script)
    assert result.returncode != 0
    assert "1.2.3-owner-integration" in result.stdout
    assert (tmp_path / "keep").read_text() == "keep"
    assert "reset --hard" not in result.stdout


def test_ci_evidence_requires_exact_sha_and_real_cargo_step():
    import runpy
    accepts = runpy.run_path(str(ROOT / "scripts/verify-rust-ci.py"))["accepts"]
    run = dict(head_sha="abc", path=".github/workflows/workbench-ci.yml",
               event="push", conclusion="success")
    step = dict(name="Cargo test", conclusion="success")
    job = dict(head_sha="abc", name="rust", conclusion="success", steps=[step])
    assert accepts("abc", run, [job])
    assert not accepts("old", run, [job])
    assert not accepts("abc", dict(run, path="other"), [job])
    assert not accepts("abc", run, [])
    assert not accepts("abc", run, [dict(job, steps=[dict(step, conclusion="skipped")])])
