"""Failure-safe tool dispatch for the loop engine.

Two contracts, both exercised through the real engine (only the model
is faked; ``execute_tool`` is patched at the ``tool_calls`` binding so
no tool side effects run):

1. A tool whose function raises ``Exception`` produces an ``error: ...``
   tool result the model can react to — logged at warning with the tool
   name and call_id — instead of aborting the loop run. The run
   continues and can still complete.
2. Malformed tool-call arguments JSON also produces the tool_call and
   tool_result event rows (with the error string), so the event log
   shows the failure the model already sees.

Run with:  python -m unittest ralphman.loop.tests.test_tool_dispatch_failure -v
"""

from __future__ import annotations

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

import ralphman.loop.tool_calls as tool_calls_module  # noqa: E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from .engine_test_base import GOAL, EngineTestBase  # noqa: E402
from .fakes import FakeChat, tool_call  # noqa: E402

BOOM_CALL = tool_call("c1", "read_file", {"path": "GOAL.md"})
DONE = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


def _events_of(sink: MemorySink, kind: str) -> list[dict]:
    return [e for e in sink.events if e["kind"] == kind]


class _RaisingToolBase(EngineTestBase):
    """Shared harness: one read_file call whose dispatch raises."""

    #: Set by concrete classes to the exception the tool raises.
    RAISES = RuntimeError

    def setUp(self):
        super().setUp()
        self._real_execute = tool_calls_module.execute_tool

        def _boom(name, arguments, **kwargs):
            raise self.RAISES("boom from the tool")

        tool_calls_module.execute_tool = _boom

    def tearDown(self):
        tool_calls_module.execute_tool = self._real_execute
        super().tearDown()

    def _run(self, script=None):
        sink = MemorySink()
        chat = FakeChat(script or [
            {"content": "", "tool_calls": [BOOM_CALL]},
            DONE,
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        return result, sink, chat


class ToolRaisesExceptionTest(_RaisingToolBase):
    """An escaping tool exception becomes an error tool result."""

    RAISES = RuntimeError

    def test_run_continues_and_completes(self):
        result, _sink, chat = self._run()
        # The exception did not abort the run: the model saw the error
        # result and the loop finished on its next reply.
        self.assertEqual(result.status, "complete")
        tool = [m for m in chat.calls[1] if m["role"] == "tool"][0]
        self.assertEqual(tool["tool_call_id"], "c1")
        self.assertIn("error:", tool["content"])
        self.assertIn("RuntimeError", tool["content"])

    def test_warning_log_carries_tool_name_and_call_id(self):
        import logging

        with self.assertLogs("ralphman.loop.tool_calls",
                             level="WARNING") as logs:
            self._run()
        records = [r for r in logs.records
                   if "read_file" in r.getMessage() and "c1" in r.getMessage()]
        self.assertEqual(len(records), 1)
        # exc_info=True: the traceback (exception type and message) is
        # attached to the record.
        self.assertIsNotNone(records[0].exc_info)
        formatted = logging.Formatter().format(records[0])
        self.assertIn("RuntimeError", formatted)
        self.assertIn("boom from the tool", formatted)

    def test_event_log_shows_tool_call_and_result(self):
        _result, sink, _chat = self._run()
        self.assertEqual(sink.kinds(1), [
            "iteration_start",
            "system_prompt",
            "goal_phase", "model_message",
            "goal_phase", "tool_call", "tool_result",
            "goal_phase", "model_message",
            "complete",
        ])
        call_event = _events_of(sink, "tool_call")[0]
        result_event = _events_of(sink, "tool_result")[0]
        self.assertEqual(call_event["payload"]["call_id"], "c1")
        self.assertEqual(call_event["payload"]["name"], "read_file")
        self.assertEqual(result_event["payload"]["call_id"], "c1")
        self.assertIn("error:", result_event["payload"]["result"])
        self.assertIn("RuntimeError", result_event["payload"]["result"])


class ToolRaisesOtherExceptionTest(_RaisingToolBase):
    """The conversion is exception-type agnostic."""

    RAISES = IndexError

    def test_index_error_becomes_an_error_tool_result(self):
        result, sink, chat = self._run()
        self.assertEqual(result.status, "complete")
        tool = [m for m in chat.calls[1] if m["role"] == "tool"][0]
        self.assertIn("error: IndexError", tool["content"])
        result_event = _events_of(sink, "tool_result")[0]
        self.assertIn("error: IndexError", result_event["payload"]["result"])


class MalformedArgumentsJsonTest(EngineTestBase):
    """Bad tool-call JSON: error result for the model, rows in the log."""

    def test_both_events_carry_the_error_string(self):
        sink = MemorySink()
        bad = {
            "id": "c1",
            "type": "function",
            "function": {"name": "read_file", "arguments": "{not json"},
        }
        chat = FakeChat([
            {"content": "", "tool_calls": [bad]},
            DONE,
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(sink.kinds(1), [
            "iteration_start",
            "system_prompt",
            "goal_phase", "model_message",
            "goal_phase", "tool_call", "tool_result",
            "goal_phase", "model_message",
            "complete",
        ])
        call_event = _events_of(sink, "tool_call")[0]
        result_event = _events_of(sink, "tool_result")[0]
        self.assertEqual(call_event["payload"]["name"], "read_file")
        self.assertEqual(call_event["payload"]["call_id"], "c1")
        error_text = result_event["payload"]["result"]
        self.assertIn("error: tool arguments are not valid JSON",
                      error_text)
        # The model sees the same error string the log carries.
        tool = [m for m in chat.calls[1] if m["role"] == "tool"][0]
        self.assertEqual(tool["content"], error_text)


if __name__ == "__main__":
    unittest.main()
