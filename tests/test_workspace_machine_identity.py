"""D-2: workspace identity carries the machine dimension (additive).

The reconcile / lease / registry workspace key must treat the same path on
two machines as two workspaces, while a single machine keeps the legacy
path-only key byte-identical. Root cause map: docs/agents/hidden-dependencies.md §6.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aisc.adapters.container_registry import register
from aisc.application.runtime import workspace_key_for
from aisc.application.workspace_reconcile import reconcile_workspace
from aisc.domain.data_root import (
    LOCAL_MACHINE,
    normalize_machine_identity,
    workspace_key_from_canonical,
)
from aisc.domain.models import ProcessResult

INST_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
RID = "11111111-1111-4111-8111-111111111111"


class MachineIdentityUnitTests(unittest.TestCase):
    def test_same_path_two_machines_differ(self) -> None:
        path = "/tmp/同一个路径"
        a = workspace_key_for(path, "machine-a")
        b = workspace_key_for(path, "machine-b")
        self.assertEqual(len(a), 64)
        self.assertNotEqual(a, b)

    def test_same_path_same_machine_stable(self) -> None:
        path = "/tmp/同一路径"
        self.assertEqual(
            workspace_key_for(path, "machine-a"),
            workspace_key_for(path, "machine-a"),
        )

    def test_local_default_is_legacy_path_only_key(self) -> None:
        path = "/tmp/local-legacy"
        legacy = workspace_key_for(path)
        for local in (None, "", "   ", LOCAL_MACHINE):
            with self.subTest(local=local):
                self.assertEqual(workspace_key_for(path, local), legacy)

    def test_remote_key_is_not_the_path_only_key(self) -> None:
        path = "/tmp/remote"
        self.assertNotEqual(
            workspace_key_for(path, "machine-a"), workspace_key_for(path)
        )

    def test_normalize_machine_identity(self) -> None:
        self.assertIsNone(normalize_machine_identity(None))
        self.assertIsNone(normalize_machine_identity(""))
        self.assertIsNone(normalize_machine_identity(" local "))
        self.assertEqual(normalize_machine_identity(" machine-a "), "machine-a")

    def test_different_paths_same_machine_differ(self) -> None:
        self.assertNotEqual(
            workspace_key_for("/tmp/a", "machine-a"),
            workspace_key_for("/tmp/b", "machine-a"),
        )


class ReconcileMachineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._ws = tempfile.TemporaryDirectory()
        self._root = tempfile.TemporaryDirectory()
        self.ws = str(Path(self._ws.name) / "proj")
        Path(self.ws).mkdir(parents=True)
        self.data_root = self._root.name
        self.addCleanup(self._ws.cleanup)
        self.addCleanup(self._root.cleanup)

        from aisc.adapters.data_root_store import DataRootStore
        from aisc.application.data_root import DataRootResolver

        resolved = DataRootResolver(
            env={"AISC_DATA_ROOT": self.data_root}
        ).resolve(Path(self.ws))
        store = DataRootStore(resolved)
        store.prepare()
        self.reg_root = resolved.workspace_dir / "runtime"
        self.reg_root.mkdir(parents=True, exist_ok=True)

    def _ex(self, containers):
        class Fake:
            def __init__(self, containers):
                self.containers = containers
                self.stopped = []
                self.removed = []

            def preflight(self):
                class R:
                    available = True

                return R()

            def run_captured(self, argv, timeout=None):
                if argv[0] == "ps":
                    lines = [
                        f"cid-{name[:6]}\t{name}\t{c['status']}\t"
                        f"{c.get('runtime_id', '')}\t{c.get('owner', 'workbench')}"
                        for name, c in self.containers.items()
                    ]
                    return ProcessResult(exit_code=0, stdout="\n".join(lines))
                raise AssertionError(f"unexpected argv {argv}")

            def inspect_container(self, name):
                if name not in self.containers:
                    return ProcessResult(exit_code=1, stderr="No such object: " + name)
                return ProcessResult(exit_code=0, stdout="[]")

            def stop_container(self, name, timeout=10):
                self.stopped.append(name)
                self.containers[name]["status"] = "Exited (0) 1 second ago"
                return ProcessResult(exit_code=0)

            def remove_container(self, name, force=False):
                self.removed.append(name)
                self.containers.pop(name, None)
                return ProcessResult(exit_code=0)

        return Fake(containers)

    def _seed(self, name, key):
        register(self.reg_root, name, {
            "image": "super-claude:latest",
            "workspace": self.ws,
            "runtime_id": RID,
            "owner": "workbench",
            "scope": "project",
            "config_fingerprint": "f" * 64,
            "container_id": "cid",
            "workspace_key": key,
            "lifecycle": "ephemeral",
            "retention": "remove_on_close",
        })

    def _reconcile(self, ex, machine):
        return reconcile_workspace(
            self.ws, INST_A, ex,
            registry_root=self.reg_root,
            env={"AISC_DATA_ROOT": self.data_root},
            machine=machine,
        )

    def test_envelope_key_carries_machine(self) -> None:
        r = self._reconcile(self._ex({}), "machine-a")
        self.assertEqual(r["workspace_key"], workspace_key_for(self.ws, "machine-a"))
        self.assertNotEqual(r["workspace_key"], workspace_key_for(self.ws))

    def test_own_machine_entry_is_recycled(self) -> None:
        key = workspace_key_for(self.ws, "machine-a")
        self._seed("aisc-wb-11111111", key)
        ex = self._ex({
            "aisc-wb-11111111": {"status": "Up 3 hours", "runtime_id": RID},
        })
        r = self._reconcile(ex, "machine-a")
        self.assertEqual(r["classification"], "stale_ephemeral")
        self.assertEqual(ex.stopped, ["aisc-wb-11111111"])

    def test_other_machine_entry_is_never_touched(self) -> None:
        # Same path, registry record from another machine (path-only key,
        # i.e. that machine's local default). machine-a must NOT recycle it.
        self._seed("aisc-wb-11111111", workspace_key_for(self.ws))
        ex = self._ex({
            "aisc-wb-11111111": {"status": "Up 3 hours", "runtime_id": RID},
        })
        r = self._reconcile(ex, "machine-a")
        self.assertEqual(ex.stopped, [])
        self.assertEqual(ex.removed, [])
        self.assertEqual(r["classification"], "clean")

    def test_local_reconcile_keeps_path_fallback(self) -> None:
        # Single-machine behavior unchanged: a path-only registry record is
        # still the local workspace's own record.
        self._seed("aisc-wb-11111111", workspace_key_for(self.ws))
        ex = self._ex({
            "aisc-wb-11111111": {"status": "Up 3 hours", "runtime_id": RID},
        })
        r = self._reconcile(ex, None)
        self.assertEqual(r["classification"], "stale_ephemeral")
        self.assertEqual(ex.stopped, ["aisc-wb-11111111"])


class LeaseKeyTests(unittest.TestCase):
    def test_lease_response_key_carries_machine(self) -> None:
        from aisc.cli.commands.runtime import cmd_runtime_lease

        with tempfile.TemporaryDirectory() as ws_dir, tempfile.TemporaryDirectory() as root:
            ws = Path(ws_dir) / "proj"
            ws.mkdir()
            with patch.dict(os.environ, {"AISC_DATA_ROOT": root}):
                a = cmd_runtime_lease("inspect", workspace=str(ws), machine="machine-a")
                b = cmd_runtime_lease("inspect", workspace=str(ws), machine="machine-b")
                local = cmd_runtime_lease("inspect", workspace=str(ws))
            self.assertEqual(a["workspace_key"], workspace_key_for(str(ws), "machine-a"))
            self.assertEqual(b["workspace_key"], workspace_key_for(str(ws), "machine-b"))
            self.assertEqual(local["workspace_key"], workspace_key_for(str(ws)))
            self.assertNotEqual(a["workspace_key"], b["workspace_key"])


if __name__ == "__main__":
    unittest.main()
