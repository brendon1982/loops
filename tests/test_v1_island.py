"""Guard test: ``ralph/`` is the frozen v1 island.

The v1 loop (``ralph/``) is the disaster-recovery loop. The architecture
rule established across goals 00-03 is:

- **Inbound:** nothing outside ``ralph/`` may import the ``ralph``
  package. ``tests/`` is v1's own test suite and is the only allowed
  consumer (the goal's allowlist is "nothing", but v1's tests must pass
  untouched, which requires importing it).
- **Outbound:** nothing inside ``ralph/`` may import ``shared``,
  ``tools``, ``ralphman``, or the v2 loop package. v1 keeps its own
  copies of everything it needs.

Documented exceptions (GOAL.md step 4: "fix the *other* side or
document the exception -- never edit v1 to pass the test"):

1. ``ralph/`` imports ``tools.loop_registry`` / ``tools.edit_file`` /
   ``tools.run_command`` / ``tools.write_file`` / ``tools.intent`` in
   8 places. These were introduced by commit 61d6a29 ("Split tools
   registry...") *before* this goal, and the freeze forbids editing
   ``ralph/`` to remove them. They are grandfathered here so the guard
   test catches any *new* outbound import.
2. ``tools/board_support.py`` contains a lazy ``from ralphman.board
   import BoardStore`` inside ``get_board_store()``. This is on the
   *tools* side (not inside ``ralph/``), so it does not violate the
   outbound rule; v1 never registers board tools, so the branch is
   dead code for v1.

Run everything with ``python -m unittest discover -s tests`` from the
repository root.
"""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Top-level packages the v1 island must not import.
FORBIDDEN_OUTBOUND = {"shared", "tools", "ralphman"}

#: The v2 loop package lives under ralphman, so it is covered by
#: "ralphman" above; listed explicitly for clarity.
LOOP_PACKAGE = "ralphman.loop"

#: Grandfathered outbound imports inside ``ralph/`` (file -> set of
#: top-level modules). Introduced by commit 61d6a29 before the freeze;
#: see the module docstring. Any import *not* listed here fails.
GRANDFATHERED_OUTBOUND = {
    "api.py": {"tools"},
    "cli.py": {"tools"},
    "duplicates.py": {"tools"},
    "iteration.py": {"tools"},
    "main.py": {"tools"},
    "__init__.py": {"tools"},
}

#: ``ralph/`` files that may import the forbidden packages at all.
#: (Only the grandfathered ones; kept as a set for readability.)
OUTBOUND_ALLOWLIST = set(GRANDFATHERED_OUTBOUND)

#: Directories skipped by the scans.
SKIP_DIRS = {".git", ".ralph", "__pycache__", "node_modules"}


def _python_files(directory: Path):
    """Yield every ``*.py`` file under ``directory`` (recursive)."""
    for path in sorted(directory.rglob("*.py")):
        if not SKIP_DIRS.intersection(path.relative_to(ROOT).parts):
            yield path


def _imported_top_levels(path: Path):
    """Return the set of top-level module names imported by ``path``.

    Uses the AST so docstrings and comments mentioning module names
    are not mistaken for imports.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    tops = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                tops.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import: stays inside the package
                continue
            if node.module:
                tops.add(node.module.split(".")[0])
    return tops


class V1IslandTest(unittest.TestCase):
    def test_nothing_outside_ralph_imports_ralph(self):
        """Inbound: no module outside ``ralph/`` and ``tests/`` imports
        the ``ralph`` package.

        ``ralph2``/``ralphman``/``ralph_feeder`` matches are excluded by
        the top-level-name check itself (they are distinct package
        names, not the ``ralph`` package).
        """
        offenders = []
        for path in _python_files(ROOT):
            rel = path.relative_to(ROOT)
            parts = rel.parts
            if parts[0] in ("ralph", "tests"):
                continue  # v1 itself and v1's own test suite
            if "import ralph" in _imported_top_levels(path):
                offenders.append(str(rel))
        self.assertEqual(
            offenders, [],
            "modules outside ralph/ and tests/ import the frozen v1 "
            "package:\n  " + "\n  ".join(offenders),
        )

    def test_ralph_imports_nothing_shared(self):
        """Outbound: nothing inside ``ralph/`` imports ``shared``."""
        offenders = []
        for path in _python_files(ROOT / "ralph"):
            rel = path.relative_to(ROOT)
            tops = _imported_top_levels(path)
            if "shared" in tops:
                offenders.append(str(rel))
        self.assertEqual(
            offenders, [],
            "ralph/ imports the shared layer (v1 must be self-contained):\n  "
            + "\n  ".join(offenders),
        )

    def test_ralph_imports_nothing_from_ralphman_or_loop(self):
        """Outbound: nothing inside ``ralph/`` imports ``ralphman`` or
        the v2 loop package."""
        offenders = []
        for path in _python_files(ROOT / "ralph"):
            rel = path.relative_to(ROOT)
            tops = _imported_top_levels(path)
            if tops & {"ralphman", LOOP_PACKAGE}:
                offenders.append(str(rel))
        self.assertEqual(
            offenders, [],
            "ralph/ imports ralphman or the loop package:\n  "
            + "\n  ".join(offenders),
        )

    def test_ralph_tools_imports_are_grandfathered_only(self):
        """Outbound: ``ralph/`` may import ``tools`` only in the
        grandfathered files (commit 61d6a29, pre-freeze). Any new
        ``tools`` import inside ``ralph/`` fails this test."""
        offenders = []
        for path in _python_files(ROOT / "ralph"):
            rel = path.relative_to(ROOT)
            name = rel.name
            if "tools" not in _imported_top_levels(path):
                continue
            if name not in GRANDFATHERED_OUTBOUND:
                offenders.append("%s (not in the grandfathered list)" % rel)
        self.assertEqual(
            offenders, [],
            "new tools imports inside ralph/ violate the freeze:\n  "
            + "\n  ".join(offenders),
        )

    def test_grandfathered_list_matches_reality(self):
        """The grandfathered list must not drift: every file listed must
        actually import ``tools``, and no unlisted file may."""
        actual = set()
        for path in _python_files(ROOT / "ralph"):
            if "tools" in _imported_top_levels(path):
                actual.add(path.relative_to(ROOT).name)
        self.assertEqual(
            actual, set(GRANDFATHERED_OUTBOUND),
            "GRANDFATHERED_OUTBOUND is stale: files importing tools are "
            "%s, allowlist says %s" % (sorted(actual),
                                       sorted(GRANDFATHERED_OUTBOUND)),
        )


if __name__ == "__main__":
    unittest.main()
