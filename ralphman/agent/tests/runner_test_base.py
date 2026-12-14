"""Shared base class for the split agent runner test modules.

``RunnerTestBase`` provides the per-test workspace, a ``settings()``
helper with runner-test defaults, and a ``run_agent()`` convenience
wrapper. Split out of the former ``test_runner.py``; see the
``test_runner_*`` modules for the actual tests.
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

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

GOAL = "Review the change and report problems."
INSTRUCTIONS = "You are a code reviewer. Report concrete problems."


class RunnerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-agent-runner-test-")
        self.workspace = Path(self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def settings(self, **overrides) -> Settings:
        base = dict(
            max_iterations=3,
            max_steps=6,
            interval=0.0,
        )
        base.update(overrides)
        return Settings(**base)

    def run_agent(self, chat, sink=None, settings=None, **kwargs):
        return run_agent(
            GOAL, INSTRUCTIONS, sink if sink is not None else MemorySink(),
            settings if settings is not None else self.settings(),
            workspace=self.workspace, chat=chat,
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
            **kwargs,
        )
