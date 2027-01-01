"""Runner test: the per-run session identity reaches tool dispatch.

The subagent runner maps its durable ``run_id`` onto the tool layer's
generic ``session_id`` contract (the browser lease identity): every
dispatch carries ``subagent:<run_id>`` so a run's browser tools bind a
lease owned by that run and concurrent runs never share one. The tool
layer is faked here: the fake registry replaces
``ralphman.subagent.runner``'s module-level ``execute_tool`` and
records the keyword arguments the runner passes, so the assertion is
on forwarding, not on any real browser (the pattern of
``ralphman/loop/tests/test_engine_session_identity.py``).

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_runner_session_identity -v
"""

import os
import sys
import unittest
from pathlib import Path

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401

from ralphman.shared import network_guard


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()


import ralphman.subagent.tool_dispatch as subagent_tool_dispatch
from ralphman.subagent.tools_exec import session_identity

from ralphman.loop.tests.fakes import FakeChat, tool_call

from ralphman.tests.subagent_runner_helpers import (
    REPORT_ARGS,
    SubagentRunnerTemplateMixin,
)


class _RecordingOutcome:
    """A ToolOutcome stand-in: only the fields the runner consumes."""

    def __init__(self, result="fake ok"):
        self.result = result
        self.exit_code = None
        self.duration_s = 0.0
        self.timed_out = False


class FakeToolRegistry:
    """Records every dispatch call; answers with a canned outcome."""

    def __init__(self):
        self.calls = []

    def execute_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments, kwargs))
        return _RecordingOutcome()


class TestSubagentRunForwardsSessionIdentity(SubagentRunnerTemplateMixin,
                                             unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.registry = FakeToolRegistry()
        self._orig_execute = subagent_tool_dispatch.execute_tool
        subagent_tool_dispatch.execute_tool = self.registry.execute_tool

    def tearDown(self):
        subagent_tool_dispatch.execute_tool = self._orig_execute
        super().tearDown()

    def _run(self, run_id):
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "browser_status", {})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        return self.run_it(run_id, chat)

    def test_run_identity_reaches_tool_dispatch(self):
        run = self.new_run()
        result = self._run(run["id"])
        self.assertEqual(result.status, "complete")
        browser_calls = [c for c in self.registry.calls
                         if c[0] == "browser_status"]
        self.assertEqual(len(browser_calls), 1)
        self.assertEqual(
            browser_calls[0][2]["session_id"],
            session_identity(run["id"]))
        self.assertTrue(
            browser_calls[0][2]["session_id"].endswith(run["id"]))

    def test_distinct_runs_get_distinct_identities(self):
        run_a = self.new_run(brief="Context: task A.\n\n"
                                   "## Task\nDo task A.")
        run_b = self.new_run(brief="Context: task B.\n\n"
                                   "## Task\nDo task B.")
        self.assertEqual(self._run(run_a["id"]).status, "complete")
        self.assertEqual(self._run(run_b["id"]).status, "complete")
        session_ids = {c[2]["session_id"] for c in self.registry.calls
                       if c[0] == "browser_status"}
        self.assertEqual(len(session_ids), 2)
        self.assertNotIn(session_identity(run_a["id"]),
                         session_identity(run_b["id"]))


if __name__ == "__main__":
    unittest.main()
