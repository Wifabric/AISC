"""Global test isolation (2.1.11 P1 manual-test finding).

2026-09-10 audit: the real data root carried **3637 empty workspace
skeletons** (`workspaces/<hash>/{claude,codex,cc-switch,runtime,toolchain}`
with zero files). Root cause: isolation relied on per-file
`os.environ.setdefault("AISC_DATA_ROOT", …)` (the #53-era discipline), and
any test module without it — or running after a test that popped the
variable in tearDown — resolved temp workspaces against the REAL root,
where the container-prep mkdirs left skeletons behind.

This conftest makes isolation structural: one session-scoped autouse
fixture pins AISC_DATA_ROOT to a tempdir for every test in the tree,
re-asserting it before each test (individual tests may still override it
inside themselves — that is their business — but they can no longer
inherit "unset").

ruff: noqa: E402
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

import pytest

# Resolve: macOS TMPDIR sits behind the /var symlink and the CLI's data-root
# reparse guard correctly rejects symlinked path components.
_ISOLATED_ROOT = os.environ.get("AISC_TEST_DATA_ROOT") or os.path.realpath(
    tempfile.mkdtemp(prefix="aisc-conftest-data-"))


# Same macOS rule applies to EVERY temp dir a test hands to the CLI as a data
# root or workspace: yield the real path so the reparse guard never sees /var.
class _RealPathTemporaryDirectory(tempfile.TemporaryDirectory):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Also covers direct ``.name`` consumers that never enter the context.
        self.name = os.path.realpath(self.name)


tempfile.TemporaryDirectory = _RealPathTemporaryDirectory


# mkdtemp-based test roots need the same treatment (e.g. network subscription).
_raw_mkdtemp = tempfile.mkdtemp


def _realpath_mkdtemp(*args, **kwargs):
    return os.path.realpath(_raw_mkdtemp(*args, **kwargs))


tempfile.mkdtemp = _realpath_mkdtemp
os.environ["AISC_DATA_ROOT"] = _ISOLATED_ROOT
# The config/ subdir satisfies the resolver's layout expectations.
os.makedirs(os.path.join(_ISOLATED_ROOT, "config"), exist_ok=True)


@pytest.fixture(autouse=True)
def _pin_isolated_data_root():
    """Re-assert the isolated root before EVERY test.

    A previous test's tearDown may have restored the env to "unset" (the
    #53 pattern), which would silently fall later modules back onto the
    real root — the exact leak this conftest exists to close.
    """
    previous = os.environ.get("AISC_DATA_ROOT")
    os.environ["AISC_DATA_ROOT"] = _ISOLATED_ROOT
    yield
    if previous is None:
        # Leave the pin in place: the next test gets re-pinned anyway, and
        # "unset" is never a state we want to hand back mid-session.
        os.environ["AISC_DATA_ROOT"] = _ISOLATED_ROOT
    else:
        os.environ["AISC_DATA_ROOT"] = previous


# --- docker-gated test skip (2.2.1 preview.5 retro #3) ---
# A bare `pytest tests/` used to hang because the docker-dependent modules
# block on the daemon socket. Skip them up-front when the daemon is absent so
# the suite fails fast instead of timing out. Module-name based, so a new
# docker-only module only needs its stem added here (or "docker" in its name).

_DOCKER_ONLY_MODULES = frozenset({
    "test_build_base_image",
    "test_image_rebuild",
    "test_image_rename",
})


def _docker_daemon_available() -> bool:
    """Fast probe: docker CLI present AND `docker info` returns 0 in 5s."""
    if shutil.which("docker") is None:
        return False
    try:
        proc = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
        return proc.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


_DOCKER_AVAILABLE = _docker_daemon_available()


def pytest_collection_modifyitems(config, items):
    if _DOCKER_AVAILABLE:
        return
    skip = pytest.mark.skip(reason="Docker daemon unavailable")
    for item in items:
        module = getattr(item, "module", None)
        stem = (module.__name__.rsplit(".", 1)[-1]
                if module is not None
                else os.path.basename(str(item.fspath)).rsplit(".", 1)[0])
        # Executes Dockerfile fragments with local fixtures, no daemon needed.
        if stem == "test_b7_docker_staging":
            continue
        if "docker" in stem or stem in _DOCKER_ONLY_MODULES:
            item.add_marker(skip)
