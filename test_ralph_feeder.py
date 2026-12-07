#!/usr/bin/env python3
"""Unit tests for ralph_feeder.py."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ralph_feeder  # noqa: E402


class ClearProgressFileTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.progress_file = os.path.join(self.tmpdir, "PROGRESS.md")
        self._orig_progress_file = ralph_feeder.PROGRESS_FILE
        ralph_feeder.PROGRESS_FILE = self.progress_file

    def tearDown(self):
        ralph_feeder.PROGRESS_FILE = self._orig_progress_file
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_clears_existing_contents(self):
        with open(self.progress_file, "w", encoding="utf-8") as fh:
            fh.write("# Progress\n\nLots of old notes.\n")
        ralph_feeder.clear_progress_file()
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_creates_file_when_missing(self):
        self.assertFalse(os.path.exists(self.progress_file))
        ralph_feeder.clear_progress_file()
        self.assertTrue(os.path.exists(self.progress_file))
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_does_not_raise_when_write_fails(self):
        # Point at a path that cannot be opened (a directory).
        ralph_feeder.PROGRESS_FILE = self.tmpdir
        ralph_feeder.clear_progress_file()  # must not raise


class PromoteGoalFileTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.goals_dir = os.path.join(self.tmpdir, "goals")
        os.makedirs(self.goals_dir)
        self.goal_file = os.path.join(self.tmpdir, "GOAL.md")
        self.progress_file = os.path.join(self.tmpdir, "PROGRESS.md")
        self._orig = (ralph_feeder.GOALS_DIR, ralph_feeder.GOAL_FILE,
                      ralph_feeder.PROGRESS_FILE)
        ralph_feeder.GOALS_DIR = self.goals_dir
        ralph_feeder.GOAL_FILE = self.goal_file
        ralph_feeder.PROGRESS_FILE = self.progress_file

    def tearDown(self):
        (ralph_feeder.GOALS_DIR, ralph_feeder.GOAL_FILE,
         ralph_feeder.PROGRESS_FILE) = self._orig
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_promote_moves_goal_and_clears_progress(self):
        self._write(os.path.join(self.goals_dir, "goal-a.md"), "Goal A")
        self._write(self.progress_file, "# Progress\n\nOld notes.\n")
        self.assertTrue(ralph_feeder.promote_goal_file())
        with open(self.goal_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "Goal A")
        self.assertFalse(os.path.exists(os.path.join(self.goals_dir, "goal-a.md")))
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_progress_cleared_before_each_new_loop(self):
        # Simulate two consecutive loops: progress written between loops
        # must be cleared again when the next goal is promoted.
        self._write(os.path.join(self.goals_dir, "goal-a.md"), "Goal A")
        self._write(os.path.join(self.goals_dir, "goal-b.md"), "Goal B")
        self.assertTrue(ralph_feeder.promote_goal_file())
        self._write(self.progress_file, "Progress from loop A.\n")
        self.assertTrue(ralph_feeder.promote_goal_file())
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_no_goal_file_leaves_progress_untouched(self):
        self._write(self.progress_file, "# Progress\n\nKeep me.\n")
        self.assertFalse(ralph_feeder.promote_goal_file())
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "# Progress\n\nKeep me.\n")


if __name__ == "__main__":
    unittest.main()
