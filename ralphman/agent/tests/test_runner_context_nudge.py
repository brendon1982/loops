"""The agent runner's context-pressure nudge wiring.

``ralphman/agent/steps.py::_run_iteration`` mirrors the loop engine's
contract: one ``shared.context_pressure.NudgeDecision`` per iteration,
fed each model call's usage; before the next call, a crossed threshold
injects the advisory nudge message and records a ``context_nudge``
event. The agent registry has no compact tool — the nudge text simply
tells the model older tool results may be dropped.

Run with:  python -m unittest ralphman.agent.tests.test_runner_context_nudge -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.context_pressure import nudge_text  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402

from ralphman.agent.tests.runner_test_base import RunnerTestBase  # noqa: E402

#: Small window so the scripted usage lands above the threshold
#: (``compact_at_percent`` defaults to 80).
WINDOW = 1000

#: 90% of the window — above the default threshold.
HOT_USAGE = {"prompt_tokens": 900, "completion_tokens": 10}

#: 10% of the window — below the default threshold.
COOL_USAGE = {"prompt_tokens": 100, "completion_tokens": 10}


def _read_turn(call_id: str, usage: dict | None = None) -> dict:
    """One working step: a read of a missing file (never a duplicate).

    The read fails, but a tool result still lands in the conversation —
    exactly the collapsible content the nudge checks for.
    """
    return dict(
        {"content": "", "tool_calls": [
            tool_call(call_id, "read_file", {"path": "missing.txt"})]},
        **({"usage": usage} if usage is not None else {}))


def _nudge_events(sink: MemorySink) -> list[dict]:
    return [e for e in sink.events if e["kind"] == "context_nudge"]


class AgentNudgeTests(RunnerTestBase):
    def test_nudge_fires_at_threshold_and_only_once(self):
        # Call 1 reports 90% of the window with a tool result already
        # in the list; call 2 must be preceded by exactly one nudge
        # message + ``context_nudge`` event. Later high usage must not
        # trigger a second nudge (at most once per iteration).
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", HOT_USAGE),
            _read_turn("c2", HOT_USAGE),
            {"content": "done", "tool_calls": [], "usage": HOT_USAGE},
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        nudges = _nudge_events(sink)
        self.assertEqual(len(nudges), 1)
        self.assertEqual(nudges[0]["payload"]["percent"], 90)
        self.assertEqual(nudges[0]["payload"]["content"], nudge_text(90))
        # The nudge message reaches the conversation from call 2
        # onward, and exactly once in each later call's list.
        expected = nudge_text(90)
        self.assertNotIn(expected, chat.user_snapshots[0])
        self.assertEqual(chat.user_snapshots[1].count(expected), 1)
        # And the event precedes the next call's model_message in the
        # log (diagnosability: the message log shows the nudge before
        # the model reply that saw it).
        next_model = [e for e in sink.events
                      if e["kind"] == "model_message" and e["step"] == 2]
        self.assertEqual(len(next_model), 1)
        self.assertLess(sink.events.index(nudges[0]),
                        sink.events.index(next_model[0]))

    def test_cool_usage_changes_nothing(self):
        # The pre-nudge wiring must be invisible without pressure: no
        # nudge event, no advisory text in any call's conversation.
        sink = MemorySink()
        chat = FakeChat([
            _read_turn("c1", COOL_USAGE),
            {"content": "done", "tool_calls": [], "usage": COOL_USAGE},
        ])
        result = self.run_agent(
            chat, sink, settings=self.settings(context_window=WINDOW))

        self.assertEqual(result.status, "complete")
        self.assertEqual(_nudge_events(sink), [])
        for snapshot in chat.user_snapshots:
            for content in snapshot:
                self.assertNotIn("Context is at", content)


if __name__ == "__main__":
    pass
