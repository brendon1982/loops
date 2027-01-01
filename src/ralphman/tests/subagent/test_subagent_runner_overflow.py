#!/usr/bin/env python3
"""Context-overflow detection tests for the subagent runner.

The run never sends a request that provably exceeds the context
window: the pre-flight estimate (the last observed prompt plus the
content appended since, vs. the hard cliff ``contextWindow -
max_tokens``) ends the run failed with the legible overflow error
BEFORE any model call, and a provider context-exceeded 400 becomes
the same failure via the reactive catch. No automatic recovery is
attempted and the stored transcript is never touched.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_runner_overflow -v
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
sys.path.insert(0, _HERE)

from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()


from ralphman.subagent.runner import (  # noqa: E402
    STATUS_FAILED,
)
from ralphman.subagent.settings import SubagentSettings  # noqa: E402

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)
from fakes import FakeChat, tool_call  # noqa: E402

from ralphman.shared.context_overflow import (  # noqa: E402
    SUBAGENT_CONTEXT_OVERFLOW_ERROR,
)

from subagent_runner_helpers import (  # noqa: E402
    REPORT_ARGS,
    SubagentRunnerTemplateMixin,
)

#: The settings the overflow tests drive: a small window makes the
#: arithmetic legible — the cliff is 1000 - 0 = 1000 and the nudge
#: line is 1000 - 0 - 512 = 488.
OVERFLOW_SETTINGS = SubagentSettings(context_window=1000, max_tokens=0)
CLIFF = 1000


def _usage(prompt_tokens):
    return {"prompt_tokens": prompt_tokens, "completion_tokens": 5}


class SubagentRunnerOverflowTest(SubagentRunnerTemplateMixin,
                                 unittest.TestCase):
    """Run-level context-overflow behaviour against a fake client."""

    def test_preflight_over_budget_ends_run_without_model_call(self):
        # Call 1 reports usable usage OVER the cliff: the call is
        # sent (the estimate had no anchor when the pre-flight ran)
        # and the observation sets the anchor. The next iteration's
        # pre-flight now has an anchor over the cliff and must refuse
        # before call 2 — the run ends failed with the overflow error.
        # (A realistic crossing is a growth past the cliff; the
        # anchor is the last usable observation of THIS run.)
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "usage": _usage(CLIFF + 1), "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=OVERFLOW_SETTINGS)
        self.assertEqual(result.status, STATUS_FAILED)
        self.assertEqual(result.error, SUBAGENT_CONTEXT_OVERFLOW_ERROR)
        # The pre-flight refused before the second call: the model
        # client was invoked exactly once.
        self.assertEqual(len(chat.calls), 1)
        # The stored transcript is intact: the seeded task turn, the
        # first call's assistant row and tool result — nothing the
        # refused call would have written.
        rows = self.store.list_subagent_messages(run["id"])
        self.assertEqual([r["role"] for r in rows],
                         ["user", "user", "assistant", "tool"])

    def test_context_400_converts_to_legible_failure(self):
        # The estimate was wrong (or no anchor existed yet): the
        # provider still rejects the first request as
        # context-exceeded. The reactive catch converts the raw 400
        # into the same legible run failure.
        run = self.new_run()

        class RejectingChat:
            def __init__(self):
                self.calls = []

            def __call__(self, messages):
                self.calls.append(messages)
                raise RuntimeError(
                    "HTTP 400 from /chat/completions: this model's "
                    "maximum context length is 128000, but you have "
                    "sent 130000 tokens — please reduce the length "
                    "of the prompt")

        chat = RejectingChat()
        result = self.run_it(run["id"], chat, settings=OVERFLOW_SETTINGS)
        self.assertEqual(result.status, STATUS_FAILED)
        self.assertEqual(result.error, SUBAGENT_CONTEXT_OVERFLOW_ERROR)
        self.assertEqual(len(chat.calls), 1)
        # The stored transcript is untouched: only the seeded task
        # turn (the run never got a model reply to persist).
        rows = self.store.list_subagent_messages(run["id"])
        self.assertEqual([r["role"] for r in rows], ["user", "user"])

    def test_non_context_400_propagates_untouched(self):
        # A 400 WITHOUT a context signature is not the runner's to
        # relabel: it propagates to the run's top-level handler and
        # the run fails with the raw error, not the overflow text.
        run = self.new_run()

        class RejectingChat:
            def __call__(self, messages):
                raise RuntimeError(
                    "HTTP 400 from /chat/completions: invalid api key")

        result = self.run_it(run["id"], RejectingChat(),
                             settings=OVERFLOW_SETTINGS)
        self.assertEqual(result.status, STATUS_FAILED)
        self.assertIn("invalid api key", result.error)
        self.assertNotIn("context window exceeded", result.error)

    def test_no_preflight_without_anchor(self):
        # Without a usable usage observation the estimate is
        # undefined: the pre-flight is skipped even at extreme
        # scripted usage, and the call goes out (the reactive catch
        # still covers it).
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat, settings=OVERFLOW_SETTINGS)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(chat.calls), 2)


if __name__ == "__main__":
    unittest.main()
