"""Scan-root resolution tests: every repo scanner walks the configured tree.

The scanners (dup_lint, the file-size guardrail, the ruff gate, the
semgrep wrapper, the parallel runner) must all resolve their walk root
through the single explicit-base notion — ``RALPH_SCAN_ROOT`` when it
names an existing directory, else the resolved source checkout — so
worktree mode scans the active worktree without double-walking the
checkout copy, and a plain setup scans the checkout exactly as before.

These tests build fake temp trees and point the scanners at them via
the environment; nothing here walks the real checkout. The default
branches are asserted against patched resolution values (``paths.ROOT_DIR``
or each module's own root constant), never by scanning.

Run with:  python -m unittest tests.guardrails.test_scan_root -v
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
# ``paths`` (the module under test's ROOT_DIR seam) lives under the
# src layout (``src/ralphman/``), not at the repo root, so that
# directory must be importable too.
for _p in (str(REPO_ROOT), str(REPO_ROOT / "tools"),
           str(REPO_ROOT / "src" / "ralphman")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Fail-fast network guard: block non-loopback egress for this module.
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: E402

import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import dup_lint as ds  # noqa: E402
import semgrep_run as sg  # noqa: E402
import run_tests_parallel as rtp  # noqa: E402
from ralphman import source_root as sr  # noqa: E402
from tests.guardrails import test_file_size_guardrail as fsg  # noqa: E402

SCAN_ENV = sr.SCAN_ROOT_ENV          # RALPH_SCAN_ROOT
SOURCE_ENV = sr.SOURCE_ROOT_ENV      # RALPH_SOURCE_ROOT

# A structural duplicate pair: identical logic, renamed locals. Two
# files with this content must group into one duplicate group; distinct
# code must not.
DUP_A = """
def handle(a, b):
    total = a + b
    if total > 10:
        return total * 2
    return total - 1
"""

DUP_B = """
def process(x, y):
    result = x + y
    if result > 10:
        return result * 2
    return result - 1
"""

DISTINCT = """
def unrelated(items):
    out = []
    for item in items:
        out.append(item.strip())
    return out
"""


@contextlib.contextmanager
def env_vars(**values):
    """Set (or unset, for ``None``) env vars for the block, then restore."""
    old = {k: os.environ.get(k) for k in values}
    try:
        for k, v in values.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def patched_root_dir(value):
    """Point ``paths.ROOT_DIR`` at *value* for the block (test seam)."""
    old = paths.ROOT_DIR
    paths.ROOT_DIR = value
    try:
        yield
    finally:
        paths.ROOT_DIR = old


def write_tree(root, names=(("a.py", DUP_A), ("b.py", DUP_B),
                            ("c.py", DISTINCT))):
    """Create the named files under *root* and return the root."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for name, content in names:
        (root / name).write_text(content, encoding="utf8")
    return root


class SourceRootScanTests(unittest.TestCase):
    """``ralphman.source_root.resolve_scan_root``: the single notion."""

    def test_scan_root_env_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "worktree")
            with env_vars(**{SCAN_ENV: tree, SOURCE_ENV: None}):
                os.makedirs(tree)
                self.assertEqual(sr.resolve_scan_root(),
                                 os.path.abspath(tree))

    def test_scan_root_missing_dir_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = os.path.join(tmp, "checkout")
            os.makedirs(checkout)
            with env_vars(**{SCAN_ENV: os.path.join(tmp, "gone"),
                             SOURCE_ENV: checkout}):
                self.assertEqual(sr.resolve_scan_root(),
                                 os.path.abspath(checkout))

    def test_blank_scan_root_env_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = os.path.join(tmp, "checkout")
            os.makedirs(checkout)
            with env_vars(**{SCAN_ENV: "   ", SOURCE_ENV: checkout}):
                self.assertEqual(sr.resolve_scan_root(),
                                 os.path.abspath(checkout))

    def test_no_env_resolves_source_root(self):
        # Default behaviour (single-workspace setup): the scan root IS
        # the resolved source checkout — RALPH_SOURCE_ROOT ?? paths.ROOT_DIR.
        with tempfile.TemporaryDirectory() as tmp:
            checkout = os.path.join(tmp, "checkout")
            os.makedirs(checkout)
            with env_vars(**{SCAN_ENV: None, SOURCE_ENV: checkout}), \
                    patched_root_dir(os.path.join(tmp, "dist")):
                self.assertEqual(sr.resolve_scan_root(),
                                 sr.resolve_source_root())
                self.assertEqual(sr.resolve_scan_root(),
                                 os.path.abspath(checkout))

    def test_no_env_without_source_root_uses_paths_root_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "fake-root")
            os.makedirs(fake)
            with env_vars(**{SCAN_ENV: None, SOURCE_ENV: None}), \
                    patched_root_dir(fake):
                self.assertEqual(sr.resolve_scan_root(),
                                 os.path.abspath(fake))


class DupLintScanRootTests(unittest.TestCase):
    """dup_lint's default root routes through the scan-root notion."""

    def test_resolve_default_root_follows_scan_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = write_tree(os.path.join(tmp, "wt"))
            with env_vars(**{SCAN_ENV: str(tree), SOURCE_ENV: None}):
                self.assertEqual(ds.resolve_default_root().resolve(),
                                 tree.resolve())

    def test_resolve_default_root_default_matches_source_root(self):
        # Without the env var the default is the resolved source
        # checkout, NOT dup_lint.py's own directory (the pre-change
        # behaviour walked the checkout, which in a dist-run is the
        # same tree the source resolution names).
        with tempfile.TemporaryDirectory() as tmp:
            checkout = os.path.join(tmp, "checkout")
            os.makedirs(checkout)
            with env_vars(**{SCAN_ENV: None, SOURCE_ENV: checkout}), \
                    patched_root_dir(os.path.join(tmp, "dist")):
                self.assertEqual(ds.resolve_default_root().resolve(),
                                 Path(checkout).resolve())

    def test_main_scans_only_the_env_tree(self):
        # The proof that matters: with RALPH_SCAN_ROOT pointed at a
        # temp tree, a no-arg run scans exactly that tree (3 files),
        # never the checkout copy alongside it.
        with tempfile.TemporaryDirectory() as tmp:
            tree = write_tree(os.path.join(tmp, "wt"))
            with env_vars(**{SCAN_ENV: str(tree), SOURCE_ENV: None}):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    code = ds.main(["--json"])
            self.assertEqual(code, 0)
            summary = json.loads(buf.getvalue())
            self.assertEqual(summary["stats"]["files"], 3)
            members = {m["file"]
                       for g in summary["top_groups"] for m in g["members"]}
            self.assertTrue(members, "expected a duplicate group")
            for f in members:
                self.assertIn(f, {"a.py", "b.py", "c.py"})


class GuardrailScanRootTests(unittest.TestCase):
    """The file-size guardrail walks the env tree when configured."""

    def test_env_tree_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "wt")
            os.makedirs(tree)
            with env_vars(**{SCAN_ENV: tree}):
                self.assertEqual(fsg.resolve_scan_root(),
                                 Path(os.path.realpath(tree)))

    def test_blank_or_missing_env_falls_back_to_checkout(self):
        with env_vars(**{SCAN_ENV: "   "}):
            self.assertEqual(fsg.resolve_scan_root(), fsg.REPO_ROOT)
        with env_vars(**{SCAN_ENV: os.path.join(tempfile.gettempdir(),
                                                "ralph-scan-root-gone")}):
            self.assertEqual(fsg.resolve_scan_root(), fsg.REPO_ROOT)

    def test_iter_python_files_walks_only_the_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "wt"
            (tree / "pkg").mkdir(parents=True)
            (tree / "pkg" / "a.py").write_text("x = 1\n", encoding="utf8")
            (tree / "pkg" / "__init__.py").write_text("", encoding="utf8")
            # Excluded dirs must be skipped even inside the scanned tree.
            (tree / "__pycache__").mkdir()
            (tree / "__pycache__" / "stale.py").write_text(
                "x = 1\n", encoding="utf8")
            names = sorted(p.relative_to(tree).as_posix()
                           for p in fsg.iter_python_files(tree))
            self.assertEqual(names, ["pkg/__init__.py", "pkg/a.py"])

    def test_worktree_root_scans_its_own_files(self):
        # Pins the worktree-root case: when the scan root itself lives
        # under a ``.worktrees`` directory (the real layout for feature
        # worktrees), the exclusion must NOT drop the whole tree. The
        # iterators match excluded parts relative to the scan root, so
        # the root's own ``.worktrees`` ancestor is not an exclusion.
        # This test fails against the pre-fix logic, which matched any
        # path part including the root's ancestors (a silent no-op).
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / ".worktrees" / "feature" / "wt"
            (tree / "pkg").mkdir(parents=True)
            (tree / "pkg" / "a.py").write_text("x = 1\n", encoding="utf8")
            (tree / "pkg" / "__init__.py").write_text("", encoding="utf8")
            py = sorted(p.relative_to(tree).as_posix()
                        for p in fsg.iter_python_files(tree))
            self.assertEqual(py, ["pkg/__init__.py", "pkg/a.py"])
            # Client-side scan root too: JS under the worktree's client
            # root must be found when the worktree is the scan root.
            # The client root lives under the src layout, so the
            # fixture tree mirrors that.
            (tree / "src" / "ralphman" / "static" / "js").mkdir(
                parents=True)
            (tree / "src" / "ralphman" / "static" / "js" / "app.js").write_text(
                "// app\n", encoding="utf8")
            js = sorted(p.relative_to(tree).as_posix()
                        for p in fsg.iter_client_files(tree))
            self.assertEqual(js, ["src/ralphman/static/js/app.js"])

    def test_checkout_side_exclusion_of_nested_worktrees(self):
        # The checkout-side intent still holds: scanning a checkout
        # root must not descend into a ``.worktrees/`` subdirectory
        # (every in-flight feature's copy lives there).
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp) / "checkout"
            (tree / "pkg").mkdir(parents=True)
            (tree / "pkg" / "a.py").write_text("x = 1\n", encoding="utf8")
            nested = tree / ".worktrees" / "other" / "tree"
            nested.mkdir(parents=True)
            (nested / "x.py").write_text("x = 1\n", encoding="utf8")
            names = sorted(p.relative_to(tree).as_posix()
                           for p in fsg.iter_python_files(tree))
            self.assertEqual(names, ["pkg/a.py"])


class SemgrepWrapperScanRootTests(unittest.TestCase):
    """The semgrep wrapper targets the env tree; rules stay in checkout."""

    def test_resolve_follows_scan_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "wt")
            os.makedirs(tree)
            with env_vars(**{SCAN_ENV: tree, SOURCE_ENV: None}):
                self.assertEqual(sg.resolve_scan_root(),
                                 os.path.abspath(tree))

    def test_resolve_falls_back_to_source_root_then_module_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = os.path.join(tmp, "checkout")
            os.makedirs(checkout)
            with env_vars(**{SCAN_ENV: None, SOURCE_ENV: checkout}):
                self.assertEqual(sg.resolve_scan_root(),
                                 os.path.abspath(checkout))
            with env_vars(**{SCAN_ENV: None, SOURCE_ENV: None}):
                self.assertEqual(sg.resolve_scan_root(), sg.ROOT)

    def test_build_scan_args_targets_scan_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "wt")
            os.makedirs(tree)
            # The scan target is the last non-extra argument (extra
            # flags append after it).
            args = sg.build_scan_args([], tree)
            self.assertEqual(args[-1], tree)
            self.assertEqual(args[1], "--config")
            # The rule config always comes from the checkout, never the
            # scanned tree: rules are part of the gate itself.
            self.assertEqual(args[2], sg.RULES_DIR)
            args = sg.build_scan_args(["--quiet"], tree)
            self.assertEqual(args[-2], tree)
            self.assertEqual(args[-1], "--quiet")
            with env_vars(**{SCAN_ENV: tree, SOURCE_ENV: None}):
                args = sg.build_scan_args([])
            self.assertEqual(args[-1], os.path.abspath(tree))

    def test_format_findings_strips_scan_root_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Windows paths are case-insensitive: semgrep's paths may
            # carry different casing than the scan root, so the tree
            # path used here goes through the same normalization the
            # production path does.
            tree = os.path.normcase(os.path.abspath(
                os.path.join(tmp, "wt")))
            os.makedirs(tree)
            raw = json.dumps({"results": [
                {"check_id": "rules.some-rule",
                 "path": os.path.join(tree, "bad.py"),
                 "start": {"line": 3},
                 "extra": {"message": "fix it", "lines": "x = 1"}}]})
            report = sg.format_findings(raw, tree)
            self.assertIn("some-rule", report)
            self.assertIn("bad.py:3", report)
            # The scanned tree's absolute path must not leak into the
            # report (it is stripped down to the tree-relative path).
            self.assertNotIn(tree, report)
            self.assertNotIn(tree.upper(), report)


class RunnerScanRootTests(unittest.TestCase):
    """The parallel runner's ruff gate resolves the same rule."""

    def test_scan_env_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, "wt")
            os.makedirs(tree)
            with env_vars(**{SCAN_ENV: tree, SOURCE_ENV: None}):
                self.assertEqual(rtp.resolve_scan_root(),
                                 os.path.abspath(tree))

    def test_source_root_used_when_no_scan_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = os.path.join(tmp, "checkout")
            os.makedirs(checkout)
            with env_vars(**{SCAN_ENV: None, SOURCE_ENV: checkout}):
                self.assertEqual(rtp.resolve_scan_root(),
                                 os.path.abspath(checkout))

    def test_default_is_checkout_root(self):
        with env_vars(**{SCAN_ENV: None, SOURCE_ENV: None}):
            self.assertEqual(rtp.resolve_scan_root(), rtp.ROOT)


if __name__ == "__main__":
    unittest.main()
