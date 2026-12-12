"""b7 / D-11: cc-switch management-folder one-way reconcile."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "container" / "lib"
ADAPTER_PATH = ROOT / "container" / "aisc-extensions-adapter"

sys.path.insert(0, str(LIB))
import cc_switch_folder_sync as sync  # noqa: E402

_loader = SourceFileLoader("aisc_extensions_adapter_b7", str(ADAPTER_PATH))
_spec = importlib.util.spec_from_loader("aisc_extensions_adapter_b7", _loader)
assert _spec and _spec.loader
A = importlib.util.module_from_spec(_spec)
_loader.exec_module(A)


def create_db(config_dir: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(config_dir / "cc-switch.db")
    conn.execute(
        "CREATE TABLE skills (id TEXT, name TEXT, description TEXT, directory TEXT, "
        "repo_owner TEXT, repo_name TEXT, repo_branch TEXT, readme_url TEXT, "
        "enabled_claude INTEGER, enabled_codex INTEGER, enabled_gemini INTEGER, "
        "enabled_grokbuild INTEGER, enabled_opencode INTEGER, enabled_hermes INTEGER, "
        "installed_at TEXT, content_hash TEXT, updated_at TEXT)"
    )
    conn.commit()
    return conn


def add_row(conn, row_id: str, name: str, directory: str) -> None:
    conn.execute(
        "INSERT INTO skills VALUES (?,?,?,?,?,?,?,?,1,1,0,0,0,0,'2026-01-01','x','2026-01-02')",
        (row_id, name, "", directory, "", "", "", ""),
    )
    conn.commit()


class FakeRunner:
    def __init__(self, fail_on: tuple[str, ...] = ()) -> None:
        self.calls: list[list[str]] = []
        self.fail_on = fail_on

    def __call__(self, args: list[str]) -> str:
        self.calls.append(list(args))
        if tuple(args) in self.fail_on or (
            self.fail_on and args[: len(self.fail_on)] == list(self.fail_on)
        ):
            raise RuntimeError("cc-switch refused")
        return ""


class ReconcileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.conn = create_db(self.root)
        self.addCleanup(self.conn.close)
        (self.root / "skills").mkdir()

    def skill(self, name: str, *, display: str | None = None) -> Path:
        folder = self.root / "skills" / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(
            "---\n"
            f"name: {display or name}\n"
            "description: Synced from the management folder\n"
            "---\n",
            encoding="utf-8",
        )
        return folder

    def test_new_folder_is_enabled_on_both_sides_then_synced(self) -> None:
        self.skill("new-skill", display="Human Name")
        runner = FakeRunner()
        result = sync.reconcile(self.root, runner=runner)

        row = self.conn.execute(
            "SELECT id, name, description, directory, enabled_claude, enabled_codex "
            "FROM skills WHERE directory = 'new-skill'"
        ).fetchone()
        self.assertEqual(row[0], "new-skill")
        # Directory is the stable identity cc-switch commands address.
        self.assertEqual(row[1], "new-skill")
        self.assertIn("management folder", row[2])
        self.assertEqual(row[4:], (1, 1))
        self.assertEqual(result["added"], ["new-skill"])
        self.assertTrue(result["synced"])
        self.assertEqual(runner.calls, [["skills", "sync"]])

    def test_modified_folder_is_resynced_without_touching_the_source(self) -> None:
        folder = self.skill("edited")
        add_row(self.conn, "edited", "edited", "edited")
        (folder / "SKILL.md").write_text("---\nname: edited\ndescription: v2\n---\n")
        runner = FakeRunner()
        result = sync.reconcile(self.root, only="edited", runner=runner)

        self.assertEqual(result["added"], [])
        self.assertEqual(result["removed"], [])
        self.assertEqual(runner.calls, [["skills", "sync"]])
        # Source content is authoritative and must be left intact.
        self.assertIn("v2", (folder / "SKILL.md").read_text())

    def test_deleted_folder_only_removes_engine_entries(self) -> None:
        add_row(self.conn, "gone", "gone", "gone")
        runner = FakeRunner()
        result = sync.reconcile(self.root, runner=runner)

        # Native uninstall removes the DB row + Claude/Codex entries; the
        # missing source folder is never recreated.
        self.assertEqual(runner.calls[0], ["skills", "uninstall", "gone"])
        self.assertEqual(runner.calls[-1], ["skills", "sync"])
        self.assertEqual(result["removed"], ["gone"])
        self.assertFalse((self.root / "skills" / "gone").exists())
        self.assertIsNone(
            self.conn.execute("SELECT 1 FROM skills WHERE directory='gone'").fetchone()
        )

    def test_uninstall_failure_falls_back_to_db_only(self) -> None:
        add_row(self.conn, "gone", "gone", "gone")
        runner = FakeRunner(fail_on=("skills", "uninstall", "gone"))
        sync.reconcile(self.root, only="gone", runner=runner)
        self.assertIsNone(
            self.conn.execute("SELECT 1 FROM skills WHERE directory='gone'").fetchone()
        )

    def test_only_limits_the_scan_to_one_folder(self) -> None:
        self.skill("a")
        self.skill("b")
        runner = FakeRunner()
        sync.reconcile(self.root, only="a", runner=runner)
        rows = {row[0] for row in self.conn.execute("SELECT directory FROM skills")}
        self.assertEqual(rows, {"a"})

    def test_symlinked_skill_folder_is_registered(self) -> None:
        external = self.root / "external-skill"
        external.mkdir()
        (external / "SKILL.md").write_text("---\nname: external\n---\n")
        link = self.root / "skills" / "linked"
        try:
            link.symlink_to(external, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 1314:
                raise
            # A directory junction also resolves to an external skill without elevation.
            import _winapi
            _winapi.CreateJunction(str(external), str(link))
        runner = FakeRunner()
        sync.reconcile(self.root, only="linked", runner=runner)
        row = self.conn.execute(
            "SELECT name, directory, enabled_claude, enabled_codex FROM skills "
            "WHERE directory = 'linked'"
        ).fetchone()
        self.assertEqual(row, ("linked", "linked", 1, 1))

    def test_unsafe_names_are_skipped(self) -> None:
        runner = FakeRunner()
        result = sync.reconcile(self.root, only="../escape", runner=runner)
        self.assertEqual(result["added"], [])
        self.assertEqual(runner.calls, [["skills", "sync"]])

    def test_missing_database_is_a_noop(self) -> None:
        self.conn.close()  # Windows locks open database files.
        (self.root / "cc-switch.db").unlink()
        runner = FakeRunner()
        result = sync.reconcile(self.root, runner=runner)
        self.assertEqual(result, {"added": [], "removed": [], "synced": False})
        self.assertEqual(runner.calls, [])


class AdapterOpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        create_db(self.root).close()
        self._patcher = mock.patch.dict(
            "os.environ", {"CC_SWITCH_CONFIG_DIR": str(self.root)}
        )
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

    def test_sync_management_op_delegates_to_reconciler(self) -> None:
        module = mock.Mock()
        module.reconcile.return_value = {"added": ["a"], "removed": [], "synced": True}
        with mock.patch.dict(sys.modules, {"cc_switch_folder_sync": module}):
            result = A.sync_management("a")
        module.reconcile.assert_called_once_with(self.root, only="a")
        self.assertEqual(result["added"], ["a"])

    def test_sync_management_rejects_path_escapes(self) -> None:
        with self.assertRaises(A.AdapterError):
            A.sync_management("../escape")

    def test_sync_management_envelope_carries_reconcile_detail(self) -> None:
        module = mock.Mock()
        module.reconcile.return_value = {"added": [], "removed": ["gone"], "synced": True}
        with mock.patch.dict(sys.modules, {"cc_switch_folder_sync": module}):
            code = A._main(["sync-management", "--id", "gone"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
