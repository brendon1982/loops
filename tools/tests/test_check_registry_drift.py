"""Unit tests for the registry drift-check CLI (tools/support/check_registry_drift).

Covers the behaviours the tool exists to guarantee:

* exit 0 when every entry's declared layout matches reality;
* exit 1 with per-entry findings when an entry has drifted;
* ``--registry-path`` / ``--data-dir`` registry resolution;
* a missing or unreadable registry file is an operational error (1).

The filesystem boundary is injected via ``main(..., exists=...)`` so the
tests never depend on real directories beyond their temp dirs.

Run with:  python -m unittest tools.tests.test_check_registry_drift -v
"""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent
                 / "src" / "ralphman"))

from ralphman.shared import network_guard  # noqa: E402

from tools.support import check_registry_drift  # noqa: E402
from ralphman.registry.store import RegistryStore  # noqa: E402


def setUpModule():
    network_guard.setUpModule()


def tearDownModule():
    network_guard.tearDownModule()


def _make_store(path: str, **overrides) -> dict:
    """Create a registry entry with fully-declared, absolute paths."""
    entry = {
        "name": "alpha",
        "workspace_directory": r"C:\ws\alpha-src",
        "data_dir": r"D:\data\alpha",
        "port": 8100,
    }
    entry.update(overrides)
    store = RegistryStore(path)
    store.create_entry(**entry)
    return store


class CheckRegistryDriftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "registry.db")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, argv, real_paths):
        """Run main() with an exists predicate backed by ``real_paths``.

        The fixture's declared paths never exist on disk, so the
        predicate consults the scripted set instead of the filesystem.
        """
        def exists(path):
            return path in real_paths
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_registry_drift.main(argv, exists=exists)
        return code, out.getvalue(), err.getvalue()

    def test_ok_verdict_exits_zero(self):
        _make_store(self.db)
        code, out, _ = self._run(["--registry-path", self.db], {
            r"C:\ws\alpha-src", r"D:\data\alpha"})
        self.assertEqual(code, 0)
        self.assertIn("OK", out)
        self.assertIn("verdict ok", out)
        self.assertIn("Checked 1 entry", out)

    def test_missing_directory_is_drift_and_exits_one(self):
        _make_store(self.db)
        code, out, _ = self._run(["--registry-path", self.db], set())
        self.assertEqual(code, 1)
        self.assertIn("DRIFT", out)
        self.assertIn("workspace_directory does not exist", out)
        self.assertIn("verdict drift", out)

    def test_registry_path_flag_selects_the_database(self):
        other_db = os.path.join(self.tmp, "other.db")
        _make_store(other_db)
        code, out, _ = self._run(
            ["--registry-path", other_db],
            {r"C:\ws\alpha-src", r"D:\data\alpha"})
        self.assertEqual(code, 0)
        self.assertIn("alpha", out)

    def test_data_dir_flag_appends_default_filename(self):
        data_dir = os.path.join(self.tmp, "relocated-data")
        os.makedirs(data_dir)
        _make_store(os.path.join(data_dir, "registry.db"))
        code, out, _ = self._run(
            ["--data-dir", data_dir],
            {r"C:\ws\alpha-src", r"D:\data\alpha"})
        self.assertEqual(code, 0)
        self.assertIn("Checked 1 entry", out)

    def test_registry_path_takes_precedence_over_data_dir(self):
        _make_store(self.db)
        code, _, _ = self._run(
            ["--registry-path", self.db, "--data-dir",
             os.path.join(self.tmp, "nope")],
            {r"C:\ws\alpha-src", r"D:\data\alpha"})
        self.assertEqual(code, 0)

    def test_missing_registry_file_is_operational_error(self):
        code, _, err = self._run(
            ["--registry-path", os.path.join(self.tmp, "nope.db")], set())
        self.assertEqual(code, 1)
        self.assertIn("No registry database", err)

    def test_unreadable_registry_is_operational_error(self):
        not_a_db = os.path.join(self.tmp, "junk.db")
        with open(not_a_db, "wb") as file_obj:
            file_obj.write(b"not sqlite")
        code, _, err = self._run(["--registry-path", not_a_db], set())
        self.assertEqual(code, 1)
        self.assertIn("Cannot open registry", err)

    def test_empty_registry_is_ok(self):
        RegistryStore(self.db)
        code, out, _ = self._run(["--registry-path", self.db], set())
        self.assertEqual(code, 0)
        self.assertIn("Checked 0 entries", out)


if __name__ == "__main__":
    unittest.main()
