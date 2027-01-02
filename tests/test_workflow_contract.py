"""Workflow path-filter contract (06-implementation-plan.md §0.3 / A-INFRA-4).

Bundle/NSIS/workbench CI must trigger on frontend, package, Tauri and CLI
changes. Parse the workflow YAML and assert the required path filters, so a
missing `paths` entry fails the test instead of silently skipping CI.
"""

import json
import os
from pathlib import Path
import subprocess

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = REPO_ROOT / ".github" / "workflows"

REQUIRED_PATHS = [
    "workbench/src/**",
    "workbench/package.json",
    "workbench/package-lock.json",
    "workbench/vite.config.*",
    "workbench/tsconfig*.json",
    "workbench/src-tauri/**",
    "src/aisc/**",
]

WORKFLOWS_REQUIRING_PATHS = {
    "bundle-linux-macos.yml",
    "workbench-ci.yml",
}


def _triggers(data) -> dict:
    # PyYAML 1.1 parses the `on:` key as boolean True; accept both spellings.
    triggers = data.get("on", data.get(True, {}))
    if isinstance(triggers, str):  # legacy single-trigger shorthand
        return {"push": triggers}
    return triggers


def _push_paths(name: str) -> set[str]:
    path = WORKFLOW_DIR / name
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    push = _triggers(data).get("push", {})
    return set(push.get("paths", []))


@pytest.mark.parametrize("name", sorted(WORKFLOWS_REQUIRING_PATHS))
def test_push_path_filters_cover_required_paths(name):
    paths = _push_paths(name)
    missing = [p for p in REQUIRED_PATHS if p not in paths]
    assert not missing, f"{name} push.paths missing: {missing}"


@pytest.mark.parametrize("name", sorted(WORKFLOWS_REQUIRING_PATHS))
def test_workflow_has_required_triggers(name):
    path = WORKFLOW_DIR / name
    assert path.is_file(), f"workflow {name} missing"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    triggers = _triggers(data)
    assert "push" in triggers, f"{name} must have a push trigger"
    if name == "workbench-ci.yml":
        assert "pull_request" in triggers, "workbench-ci.yml must run on PRs"


# --- Stage 0 (S0.3, B-A04): baseline tooling / fixtures trigger workbench CI ---

WORKBENCH_ONLY_PATHS = [
    "scripts/baseline/**",
    "tests/fixtures/**",
    "tests/test_baseline.py",
    "tests/test_cli_fixtures.py",
    "tests/test_workflow_contract.py",
]


def test_picker_upgrade_triggers_workbench_checks():
    data = yaml.safe_load((WORKFLOW_DIR / "workbench-ci.yml").read_text(encoding="utf-8"))
    for event in ("push", "pull_request"):
        assert {"config/versions.env", "container/Dockerfile"} <= set((data.get("on") or data[True])[event]["paths"])


def test_workbench_ci_covers_baseline_and_fixture_paths():
    """Changes to baseline tooling / contract fixtures must trigger CI."""
    paths = _push_paths("workbench-ci.yml")
    missing = [p for p in WORKBENCH_ONLY_PATHS if p not in paths]
    assert not missing, f"workbench-ci.yml push.paths missing: {missing}"


def test_workbench_cli_job_runs_baseline_probe():
    """The cli job must run the Unix baseline (B-A02/B-A04) and keep artifacts."""
    data = yaml.safe_load((WORKFLOW_DIR / "workbench-ci.yml").read_text(encoding="utf-8"))
    steps = data["jobs"]["cli"]["steps"]
    run_lines = [s["run"] for s in steps if isinstance(s, dict) and "run" in s]
    joined = "\n".join(run_lines)
    assert "scripts/baseline/run_baseline.py" in joined
    assert "--strict" in joined
    names = [s.get("name", "") for s in steps if isinstance(s, dict)]
    assert any("Upload baseline artifact" in n for n in names)


def test_all_workflows_are_valid_yaml():
    """Every workflow file must parse and declare jobs (fail early on typos)."""
    for path in sorted(WORKFLOW_DIR.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{path.name} must parse to a mapping"
        assert "jobs" in data, f"{path.name} must define jobs"


@pytest.mark.parametrize("name", ["bundle-linux-macos.yml", "nsis-installer.yml", "artifact.yml"])
def test_release_staging_targets_runner_architecture_only(name):
    """Each artifact carries its runner's Linux payload, not both architectures."""
    data = yaml.safe_load((WORKFLOW_DIR / name).read_text(encoding="utf-8"))
    invocations = [
        line for job in data["jobs"].values() for step in job.get("steps", [])
        for line in step.get("run", "").splitlines()
        if "bash scripts/stage-npm.sh" in line and not line.lstrip().startswith("#")
    ]
    assert invocations, f"{name} must stage the offline resource closure"
    for line in invocations:
        assert "--yazi" in line, (name, line)
        assert "--all-arches" not in line, (name, line)


def test_artifact_macos_runner_follows_supported_bundle_runner():
    """Artifact must use the currently supported macOS runner label."""
    data = yaml.safe_load((WORKFLOW_DIR / "artifact.yml").read_text(encoding="utf-8"))
    mac = next(row for row in data["jobs"]["build"]["strategy"]["matrix"]["include"] if row["arch"] == "arm64")
    assert mac["runner"] == "macos-latest"


def test_yazi_distribution_payload_is_staged_not_tracked():
    """Yazi is integrity-pinned and staged per target, not committed twice."""
    tracked = subprocess.run(
        ["git", "ls-files", "--", "container/downloads/yazi-*.zip"],
        cwd=REPO_ROOT,
        # Windows putenv drops empty Git config values after patch.dict restores
        # the environment. Pass Python's intact mapping, including empty values.
        env=os.environ.copy(),
        check=False,
        capture_output=True,
        text=True,
    )
    assert tracked.returncode == 0, tracked.stderr
    assert tracked.stdout.strip() == ""
    versions = (REPO_ROOT / "config" / "versions.env").read_text(encoding="utf-8")
    assert "YAZI_X86_64_SHA256=" in versions
    assert "YAZI_ARM64_SHA256=" in versions


@pytest.mark.parametrize("name", ["bundle-linux-macos.yml"])
def test_bundle_push_filters_cover_staging_implementation(name):
    assert {"scripts/stage-npm.sh", "scripts/stage_npm.py"} <= _push_paths(name)


def test_windows_staging_propagates_failure_before_packaging():
    """pwsh must not let a later successful native command hide staging failure."""
    data = yaml.safe_load((WORKFLOW_DIR / "nsis-installer.yml").read_text(encoding="utf-8"))
    steps = data["jobs"]["nsis"]["steps"]
    staging = next(step for step in steps if "bash scripts/stage-npm.sh" in step.get("run", ""))
    assert staging["shell"] == "pwsh"
    script = staging["run"]
    between = script.split("bash scripts/stage-npm.sh", 1)[1].split("python packaging/artifact.py", 1)[0]
    assert "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }" in between


def test_pypi_publish_is_dispatch_only_with_oidc_gates():
    """0.1.0 A6: pypi-publish.yml must never auto-trigger (CLI-D08), must
    use Trusted Publishing (no static tokens), and must gate the real
    index on final-only tags inside the job."""
    data = yaml.safe_load((WORKFLOW_DIR / "pypi-publish.yml").read_text(encoding="utf-8"))
    triggers = data.get("on", data.get(True, {}))
    assert set(triggers.keys()) == {"workflow_dispatch"}, (
        f"pypi-publish must be dispatch-only, got {sorted(triggers.keys())}")
    text = (WORKFLOW_DIR / "pypi-publish.yml").read_text(encoding="utf-8")
    assert "gh-action-pypi-publish@release/v1" in text
    assert "api-token" not in text.lower(), "Trusted Publishing only — no static tokens"
    assert "environment: pypi" in text and "environment: testpypi" in text
    # the mechanical final-only gate lives in the publish-pypi job
    assert "Final-only gate" in text
    # top-level permissions stay empty; jobs declare their own
    assert data.get("permissions") in ({}, None)


def test_real_terminal_checks_are_wired():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    ci = (root / ".github/workflows/workbench-ci.yml").read_text(encoding="utf8")
    release = (root / "scripts/local-gates.sh").read_text(encoding="utf8").split("# 发布前门禁（D-28）")[-1]
    for text in (release, ci):
        assert "run test:protocol" in text
        assert "node --test scripts/acceptance/desktop/screen.test.mjs" in text
        assert text.index("run build") < text.index("run test:protocol")

    package = json.loads((root / "workbench/package.json").read_text(encoding="utf8"))
    protocol = package["scripts"]["test:protocol"]
    assert [step.strip() for step in protocol.split("&&")] == [
        "node src/features/terminal/__tests__/productionProtocol.mjs",
        "node src/features/terminal/__tests__/recovery.mjs",
        "node src/features/terminal/__tests__/resumeView.mjs",
    ]
