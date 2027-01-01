"""Guard: the runners discover test modules in subfolders of every tree.

Discovery lives in ``run_tests_discovery.discover_tasks(root)`` and
recurses into subfolders of every test tree (``tests/``, ``tools/``,
``src/ralphman/shared/tests/``, ``src/ralphman/tests/``,
``src/ralphman/loop/tests/``). This test proves discovery with
synthetic trees in a temp dir -- no permanent probe subfolders live in
the repo. Every tree follows one convention: a package tree (dotted
module labels; a subfolder must have ``__init__.py`` to be discovered).

The synthetic trees mirror the real layout, so the ``src/`` prefix in
the discovery directories is exercised here too; the task labels stay
tree-relative (``ralphman/tests/...``), the runner's documented
convention.

The sequential ``run_tests.py`` SUITES rely on ``unittest discover``'s
own recursion from each suite's tree root; a separate check asserts each
discover invocation still targets a tree root rather than a file.
"""

import os
import sys
import tempfile
import unittest

from ralphman.testing import bootstrap  # noqa: F401
import run_tests  # noqa: E402
import run_tests_discovery  # noqa: E402


# The repository root, derived from this file's location (tests/
# guardrails/ -> repo root); the SUITES roots are asserted against it.
REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))


def _write(path, body="import unittest\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)


class SubfolderDiscoveryTests(unittest.TestCase):
    """discover_tasks() must find modules nested in subfolders."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _labels(self):
        return {t[0]: t
                for t in run_tests_discovery.discover_tasks(self._tmp.name)}

    def test_package_tree_finds_nested_module(self):
        # Package tree: a nested subfolder with __init__.py yields a
        # dotted-module task run from the (fake) repo root.
        _write(os.path.join(self._tmp.name, "tests", "__init__.py"))
        _write(os.path.join(self._tmp.name, "tests", "browser",
                            "__init__.py"))
        _write(os.path.join(self._tmp.name, "tests", "browser",
                            "test_deep.py"))
        _write(os.path.join(self._tmp.name, "tests", "test_flat.py"))
        tasks = self._labels()
        self.assertIn("tests/browser/test_deep", tasks)
        self.assertIn("tests/test_flat", tasks)
        _label, cwd, argv = tasks["tests/browser/test_deep"]
        self.assertEqual(cwd, self._tmp.name)
        self.assertIn("tests.browser.test_deep", argv)
        self.assertEqual(argv[:2], [sys.executable, "-m"])

    def test_package_tree_skips_subfolder_without_init(self):
        # Mirrors unittest discovery semantics: a subfolder without
        # __init__.py is not importable as a dotted module.
        _write(os.path.join(self._tmp.name, "tools", "__init__.py"))
        _write(os.path.join(self._tmp.name, "tools", "loose",
                            "test_orphan.py"))
        self.assertNotIn("tools/loose/test_orphan", self._labels())

    def test_ralphman_tests_tree_finds_nested_module(self):
        # src/ralphman/tests/ is a real package like every other tree:
        # dotted-module tasks with stable tree-relative labels; the
        # subfolder needs __init__.py to be discovered.
        rm_sub = os.path.join(self._tmp.name, "src", "ralphman", "tests",
                              "sub")
        _write(os.path.join(rm_sub, "__init__.py"))
        _write(os.path.join(rm_sub, "test_nested.py"))
        tasks = self._labels()
        self.assertIn("ralphman/tests/sub/test_nested", tasks)
        _label, cwd, argv = tasks["ralphman/tests/sub/test_nested"]
        self.assertEqual(cwd, self._tmp.name)
        self.assertIn("ralphman.tests.sub.test_nested", argv)
        self.assertEqual(argv[:2], [sys.executable, "-m"])

    def test_non_test_files_ignored(self):
        _write(os.path.join(self._tmp.name, "src", "ralphman", "shared",
                            "tests", "__init__.py"))
        _write(os.path.join(self._tmp.name, "src", "ralphman", "shared",
                            "tests", "deep", "__init__.py"))
        _write(os.path.join(self._tmp.name, "src", "ralphman", "shared",
                            "tests", "deep", "helper_module.py"))
        _write(os.path.join(self._tmp.name, "src", "ralphman", "shared",
                            "tests", "deep", "test_ok.py"))
        tasks = self._labels()
        self.assertIn("shared/tests/deep/test_ok", tasks)
        self.assertIn("ralphman.shared.tests.deep.test_ok",
                      tasks["shared/tests/deep/test_ok"][2])
        self.assertFalse(any("helper_module" in label for label in tasks))


class SequentialSuitesDiscoveryTests(unittest.TestCase):
    """Sequential SUITES must keep discover pointed at tree roots.

    ``unittest discover`` recurses into subfolders itself, so each
    unittest suite's ``-s`` argument must remain the suite's tree root
    (a file-level ``-s`` would silently stop recursion).
    """

    def test_unittest_suites_discover_from_tree_roots(self):
        roots = {
            "tests": os.path.join(REPO_ROOT, "tests"),
            "tools": os.path.join(REPO_ROOT, "tools"),
            "ralphman": os.path.join(REPO_ROOT, "src", "ralphman",
                                     "tests"),
            "loop": os.path.join(REPO_ROOT, "src", "ralphman", "loop",
                                 "tests"),
        }
        seen = set()
        for name, kind, cwd, argv in run_tests.SUITES:
            if kind != "unittest":
                continue
            seen.add(name)
            self.assertIn("discover", argv)
            s_arg = argv[argv.index("-s") + 1]
            resolved = (s_arg if os.path.isabs(s_arg)
                        else os.path.normpath(os.path.join(cwd, s_arg)))
            self.assertEqual(resolved, roots[name])
            self.assertTrue(os.path.isdir(resolved))
        self.assertEqual(seen, set(roots))


if __name__ == "__main__":
    unittest.main()
