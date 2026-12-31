"""Engine test: the session identity reaches the tool dispatch.

The scheduler maps the goal id onto ``run_loop(session_id=...)``; the
engine must carry it into the tool layer's generic ``session_id``
contract (the browser lease identity). The tool layer is faked here:
the fake registry replaces ``ralphman.loop.steps``' module-level
``execute_tool`` and records the keyword arguments the engine passes,
so the assertion is on forwarding, not on any real browser.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

import ralphman.loop.tool_calls as loop_steps  # noqa: E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402
from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class _RecordingOutcome:
    """A ToolOutcome stand-in: only the fields tool_calls.py consumes."""

    def __init__(self, result="fake ok"):
        self.result = result
        self.exit_code = None
        self.duration_s = 0.0
        self.timed_out = False
        self.images = None


class FakeToolRegistry:
    """Records every dispatch call; answers with a canned outcome."""

    def __init__(self):
        self.calls = []

    def execute_tool(self, name, arguments, **kwargs):
        self.calls.append((name, arguments, kwargs))
        return _RecordingOutcome()

    def tool_metadata(self, name, arguments):
        return {"tool": name}


class TestRunLoopForwardsSessionIdentity(EngineTestBase):
    def setUp(self):
        super().setUp()
        self.registry = FakeToolRegistry()
        self._orig_execute = loop_steps.execute_tool
        loop_steps.execute_tool = self.registry.execute_tool

    def tearDown(self):
        loop_steps.execute_tool = self._orig_execute
        super().tearDown()

    def _run(self, session_id):
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "browser_status", {})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, MemorySink(),
                          self.settings(), chat=chat,
                          session_id=session_id)
        return result

    def test_session_id_reaches_tool_dispatch(self):
        result = self._run("host-42")
        self.assertEqual(result.status, "complete")
        browser_calls = [c for c in self.registry.calls
                         if c[0] == "browser_status"]
        self.assertEqual(len(browser_calls), 1)
        self.assertEqual(browser_calls[0][2]["session_id"], "host-42")

    def test_none_session_id_stays_none(self):
        # Standalone/CLI runs stay browser-unbound: None is forwarded
        # as None (the tool layer reports the structural error there).
        result = self._run(None)
        self.assertEqual(result.status, "complete")
        browser_calls = [c for c in self.registry.calls
                         if c[0] == "browser_status"]
        self.assertEqual(len(browser_calls), 1)
        self.assertIsNone(browser_calls[0][2]["session_id"])


if __name__ == "__main__":
    unittest.main()
