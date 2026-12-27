"""Unit tests for the defensive board store helper (tools/feature_board/board_support.py)."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.board_support import (  # noqa: E402
    DEFAULT_BOARD_PATH,
    get_board_store,
    resolve_board_path,
)


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class ResolveBoardPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_none_uses_default_under_workspace(self):
        resolved = resolve_board_path(None, self.workspace)
        expected = os.path.normpath(os.path.join(
            str(self.workspace), *DEFAULT_BOARD_PATH.split(os.sep)))
        self.assertEqual(resolved, expected)
        self.assertTrue(resolved.endswith(os.path.join("data", "board.db")))

    def test_blank_uses_default(self):
        self.assertEqual(resolve_board_path("   ", self.workspace),
                         resolve_board_path(None, self.workspace))

    def test_relative_path_joined_onto_workspace(self):
        resolved = resolve_board_path("data/board.db", self.workspace)
        self.assertEqual(
            resolved,
            os.path.normpath(os.path.join(str(self.workspace),
                                          "data", "board.db")))

    def test_absolute_path_used_as_is(self):
        absolute = os.path.join(str(self.workspace), "elsewhere", "b.db")
        self.assertEqual(resolve_board_path(absolute, self.workspace),
                         os.path.normpath(absolute))


class GetBoardStoreTests(unittest.TestCase):
    # Left un-templated: constructing (and failing to construct) the
    # board store IS the subject of this module — a pre-migrated
    # template would hide the behaviour under test (path resolution,
    # lazy construction, degradation on import/construction failure).
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_real_path_returns_working_store(self):
        board_path = os.path.join(str(self.workspace), "data", "board.db")
        store = get_board_store(board_path, self.workspace)
        self.assertNotIsInstance(store, str)
        self.assertEqual(store.board_path, os.path.normpath(board_path))
        # The store is functional: create a card and read it back.
        card = store.create_card("Test card", "desc", feature_id=_fid(store))
        self.assertEqual(card["title"], "Test card")
        self.assertEqual(store.get_card(card["id"])["title"], "Test card")

    def test_default_path_under_workspace(self):
        store = get_board_store(None, self.workspace)
        self.assertNotIsInstance(store, str)
        expected = os.path.normpath(os.path.join(
            str(self.workspace), *DEFAULT_BOARD_PATH.split(os.sep)))
        self.assertEqual(store.board_path, expected)

    def test_bogus_path_returns_error_string(self):
        # A path whose parent cannot be created (a file stands in the way)
        # makes BoardStore construction fail.
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        board_path = os.path.join(str(blocker), "board.db")
        store = get_board_store(board_path, self.workspace)
        self.assertIsInstance(store, str)
        self.assertTrue(store.startswith("error:"))
        self.assertIn("cannot open board database", store)

    def test_import_failure_returns_error_string(self):
        """A missing/broken ralphman.board degrades to an error string."""
        import builtins
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "ralphman.board":
                raise ImportError("no module named ralphman.board")
            return real_import(name, *args, **kwargs)

        builtins.__import__ = fake_import
        try:
            store = get_board_store(None, self.workspace)
        finally:
            builtins.__import__ = real_import
        self.assertIsInstance(store, str)
        self.assertTrue(store.startswith("error:"))
        self.assertIn("cannot import ralphman.board.BoardStore", store)


if __name__ == "__main__":
    unittest.main()
