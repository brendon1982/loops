"""Shared base class for the split engine test modules.

``EngineTestBase`` provides the per-test workspace (GOAL.md +
PROGRESS.md) and a ``settings()`` helper with loop-test defaults.
Split out of the former ``test_engine.py``; see the ``test_engine_*``
modules for the actual tests.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from ralphman.loop.settings import Settings  # noqa: E402

GOAL = "Goal: do the thing."


class EngineTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-engine-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8"
        )

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def settings(self, **overrides) -> Settings:
        base = dict(
            max_iterations=3,
            max_steps=6,
            progress_steps=2,
            interval=0.0,
        )
        base.update(overrides)
        return Settings(**base)
