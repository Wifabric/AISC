"""Document placement, lifecycle and link regressions. No network or project imports."""
from pathlib import Path
import runpy
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
check = runpy.run_path(str(ROOT / "scripts/check-doc-layout.py"))
BASE = {"docs/ARCHITECTURE.md", "docs/TODO.md", "docs/DEVLOG.md",
        "docs/archive/README.md", "docs/plans/README.md",
        "docs/releases/v0.3.2.md", "docs/releases/v2.2.2.md"}
PLAN = "docs/plans/2.2.3-dev-plans/README.md"


def issues(*paths, index=""):
    return check["structure"](BASE.union(paths), index, "0.3.2", "2.2.2")


class DocumentLayoutTests(unittest.TestCase):
    def test_between_versions(self):
        self.assertFalse(issues())
        for item in ("plans/2.1.19-dev-plans/DELIVERY.md", "plans/pr-intake-workflow.md",
                     "architecture/index.html", "integrations/old.md", "win-dev-on-linux.md",
                     "workflows/DEVLOG.md", "releases/v2.2.2-preview.1.md", "releases/v0.3.1.md"):
            with self.subTest(path=item):
                self.assertTrue(issues("docs/" + item))

    def test_explicit_exceptions_have_a_lifetime(self):
        index = "<!-- keep-plan: topic.md | trial -->"
        self.assertFalse(issues("docs/plans/topic.md", index=index))
        self.assertTrue(issues(index=index))
        self.assertTrue(issues("docs/plans/topic.md", index=index.replace("trial", "")))
        release = "<!-- keep-release: v0.3.1.md | rollback -->"
        self.assertFalse(issues(PLAN, "docs/releases/v0.3.1.md", index=release))
        self.assertTrue(issues("docs/releases/v0.3.1.md", index=release))

    def test_active_and_archived(self):
        self.assertFalse(issues(PLAN, "docs/releases/v2.2.3-preview.1.md"))
        self.assertTrue(issues(PLAN, PLAN.replace("2.2.3", "2.2.4")))
        self.assertTrue(issues(PLAN, PLAN.replace("/plans/", "/archive/")))
        self.assertTrue(issues(PLAN, PLAN.replace("README", "decisions")))
        self.assertTrue(issues("docs/archive/releases/v0.3.2.md"))
        self.assertTrue(issues("docs/archive/v/decisions.md", "docs/archive/v/DECISION.md"))
        for path in BASE:
            self.assertTrue(check["structure"](BASE - {path}, "", "0.3.2", "2.2.2"))

    def test_empty_folder(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in BASE | {"src/aisc/VERSION", "workbench/src-tauri/tauri.conf.json"}:
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('{"version":"2.2.2"}' if name.endswith(".json") else "0.3.2")
            (root / "docs/obsolete").mkdir()
            with patch.dict(check["audit"].__globals__, inventory=lambda _: BASE):
                self.assertIn("empty directory: docs/obsolete", check["audit"](root))

    def test_paths_fragments_and_examples(self):
        docs = {"docs/Guide.md": '# 中文 标题\n# 中文 标题\n<a id="D-1"></a>',
                "README.md": """
[guide](docs/Guide.md#中文-标题)
[repeat](docs/Guide.md#中文-标题-1)
[id]: docs/Guide.md#D-1
[external](https://example.org)
`[example](gone)`
~~~
[example](gone)
~~~
[case](docs/guide.md)
[bad](docs/Guide.md#d-1)
[escape](../README.md)
"""}
        errors, total, fragments = check["links"](set(docs), docs)
        self.assertEqual((len(errors), total, fragments), (3, 6, 4))
        self.assertIn("case mismatch", errors[0])
        self.assertIn("missing anchor", errors[1])

    def test_wiring(self):
        for name in ("scripts/local-gates.sh", ".github/workflows/documentation.yml"):
            self.assertIn("scripts/check-plan-consistency.sh", (ROOT / name).read_text(encoding="utf8"))
        self.assertIn("scripts/check-doc-layout.py",
                      (ROOT / "scripts/check-plan-consistency.sh").read_text(encoding="utf8"))
