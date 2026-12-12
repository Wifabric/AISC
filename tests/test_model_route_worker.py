"""Local test double for model_route_worker.endpoint (preview.5 retro #2).

The real endpoint spawns ``cc-switch`` (``provider list`` + ``proxy serve``),
which needs a real CLI + daemon — untestable in this container (no Docker),
so the "adapter dispatch" path was permanently NOT RUN. A fake cc-switch on
PATH exercises the spawn -> port-handshake -> yield path locally.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
from pathlib import Path

import pytest

# This Linux container module uses select() on a pipe and a shebang executable.
# Windows select() only accepts sockets. Run both handshakes in the Linux gate.
pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX worker handshake, run via dev-test")


_CONTAINER = Path(__file__).resolve().parents[1] / "container"
_loader = importlib.machinery.SourceFileLoader(
    "model_route_worker", str(_CONTAINER / "lib" / "model_route_worker.py"))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
mw = importlib.util.module_from_spec(_spec)
_loader.exec_module(mw)

_FAKE = Path(__file__).resolve().parent / "fixtures" / "cc-switch" / "fake-cc-switch"

_PROVIDER = {
    "base_url": "https://example.invalid",
    "api_key": "sk-test-key",
    "key_env": "ANTHROPIC_API_KEY",
    "transport_meta": {"isFullUrl": False, "apiKeyField": "x-api-key"},
    "api_format": "anthropic",
}


def _put_cc_switch_on_path(tmp_path, script: str, monkeypatch) -> None:
    fake = tmp_path / "cc-switch"
    fake.write_text(script, encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")


def test_endpoint_yields_a_per_provider_worker_url(tmp_path, monkeypatch):
    _put_cc_switch_on_path(tmp_path, _FAKE.read_text(encoding="utf-8"), monkeypatch)
    with mw.endpoint("claude", _PROVIDER) as base:
        assert base.startswith("http://127.0.0.1:")
        port = int(base.rsplit(":", 1)[1])
        assert 1024 <= port <= 65535


def test_endpoint_rejects_a_worker_that_never_binds(tmp_path, monkeypatch):
    # A cc-switch that creates the db on `provider list` but exits immediately
    # on `proxy serve` (no URL on stdout) must fail the handshake, not hang.
    dead = """#!/usr/bin/env python3
import os, sqlite3, sys
if sys.argv[1:3] == ["provider", "list"]:
    root = os.environ.get("CC_SWITCH_CONFIG_DIR", "")
    if root:
        os.makedirs(root, exist_ok=True)
        c = sqlite3.connect(os.path.join(root, "cc-switch.db"))
        c.execute("CREATE TABLE IF NOT EXISTS providers(id TEXT, app_type TEXT, "
                  "name TEXT, settings_config TEXT, meta TEXT, is_current INTEGER)")
        c.commit(); c.close()
sys.exit(0)
"""
    _put_cc_switch_on_path(tmp_path, dead, monkeypatch)
    with pytest.raises(OSError):
        with mw.endpoint("claude", _PROVIDER):
            pass
