#!/usr/bin/env python3
"""Guard: no raw ``sqlite3.connect`` in test files.

Tests open throwaway databases only through ``tools/support/test_db.py`` (the
shared test helper) or the template harnesses
(``ralphman/tests/db_template.py``, ``tools/support/db_template.py``). This
guard text-scans the test trees for ``sqlite3.connect(`` and fails if
any occurrence is found outside the allowlist below.

Run with:  python -m unittest tools.tests.test_no_raw_connect -v
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

ROOT = Path(__file__).resolve().parent.parent.parent

#: Test trees scanned for raw ``sqlite3.connect(`` occurrences.
TEST_TREES = (
    "ralphman/tests",
    "ralphman/loop/tests",
    "tools",
)

#: Files allowed to contain raw ``sqlite3.connect(``, with the reason.
ALLOWLIST = {
    # The production factory's own self-tests: testing the factory with
    # the factory would be circular.
    "tools/test_sqlite_conn.py",
    # The helper's implementation — the one place tests are allowed to
    # decide how a throwaway database is opened.
    "tools/support/test_db.py",
    # Read-only-URI tests in test_board_query.py: these deliberately
    # bypass the tool's connection layer to prove the ``mode=ro`` URI
    # itself refuses writes (and never creates a database). Routing
    # them through the helper would defeat the point.
    "tools/feature_board/test_board_query.py",
    # This guard itself: its docstring and NEEDLE constant mention the
    # scanned pattern.
    "tools/tests/test_no_raw_connect.py",
}

NEEDLE = "sqlite3.connect("


def _scan():
    """Yield ``(relative_path, line_number, line)`` for every hit."""
    for tree in TEST_TREES:
        for dirpath, dirnames, filenames in os.walk(ROOT / tree):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in sorted(filenames):
                if not name.startswith("test_") or not name.endswith(".py"):
                    continue
                path = Path(dirpath) / name
                rel = path.relative_to(ROOT).as_posix()
                if rel in ALLOWLIST:
                    continue
                text = path.read_text(encoding="utf-8")
                for lineno, line in enumerate(text.splitlines(), 1):
                    if NEEDLE in line:
                        yield rel, lineno, line


class NoRawConnectTest(unittest.TestCase):
    def test_no_raw_sqlite3_connect_in_test_files(self):
        hits = list(_scan())
        if hits:
            detail = "\n".join("%s:%d: %s" % hit for hit in hits)
            self.fail(
                "raw sqlite3.connect() found in test files — open "
                "throwaway databases through tools/support/test_db.py "
                "(inspect_connect/connection) or the template "
                "harnesses instead:\n" + detail)


if __name__ == "__main__":
    unittest.main()
