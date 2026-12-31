"""Engine-level tests for the loop's context-recovery ladder.

Covers :mod:`ralphman.loop.context_recovery` end to end through
``ralphman.loop.engine.run_loop``: the pre-flight estimate sending
normally under budget, the collapse-first ladder over budget, the
turn-aligned rewind when collapse is insufficient, the legible
failure when the checkpoints run out, the reactive backstop (a
provider context-exceeded 400 runs the ladder once and retries), and
non-context errors propagating untouched.

The budget arithmetic is anchored on the estimate contract in
``ralphman.loop.context_recovery``: estimate = last observed prompt
tokens + chars-per-token of content appended since that observation.
With WINDOW=1000, CAP=20 the hard cliff is 980, and the scripted
usages below place every scenario on exactly one side of it.

The scripted-chat pattern from the loop tests scripts usage values
and raises the 400-style error on demand (:class:`RaisingChat`); the
network guard is installed per module (repo convention).

Run with:  python -m unittest ralphman.loop.tests.test_context_recovery -v
"""

from __future__ import annotations

import sys
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402
from ralphman.loop.context_recovery import (  # noqa: E402
    CONTEXT_EXHAUSTED_ERROR,
    is_context_exceeded,
)
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import tool_call  # noqa: E402

#: Budget inputs: the hard cliff is WINDOW - CAP = 980 prompt tokens.
WINDOW = 1000
CAP = 20

#: Under the cliff; over the cliff (collapse clears it); and higher
#: (collapse cannot clear it — the estimate stays over and the ladder
#: must rewind). The estimate anchored on any of these plus the
#: content appended since that call.
COOL_USAGE = {"prompt_tokens": 300, "completion_tokens": 10}
HOT_USAGE = {"prompt_tokens": 900, "completion_tokens": 10}
HOTTER_USAGE = {"prompt_tokens": 960, "completion_tokens": 10}

#: High usage that keeps the step-4 pre-flight estimate under the
#: cliff WITHOUT any collapse — the anchor the incident-replay
#: scenario in ``ReactiveBackstopTests`` needs. The anchor is
#: observed after call 3's own turn was appended, so step 4 adds one
#: turn (~124 tokens) on top: 800 + 124 = ~924 < the 980 cliff. (The
#: advisory nudge does fire at step 4 — 800 is over even the
#: growth-widened trigger line — but the nudge message is tiny and
#: does not change the outcome; the scenario asserts the collapse,
#: not the absence of the nudge.)
NEAR_CLIFF_USAGE = {"prompt_tokens": 800, "completion_tokens": 10}

#: One big tool result: the read_file wrapper plus a 400-char content
#: line, ~405 tokens by the estimator. Written into GOAL.md so
#: ``read_file`` returns it verbatim.
BIG_LINE = "x" * 400

DONE = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


def _context_400() -> RuntimeError:
    """A fresh 400-style error per call.

    The shared clients raise
    ``RuntimeError("HTTP 400 from <path>: <detail>")`` for an
    oversized request. A factory, not a shared instance: a raised
    exception carries a mutating traceback, so one instance reused
    across two raises (the backstop test raises it twice) would chain
    the tracebacks.
    """
    return RuntimeError(
        "HTTP 400 from /v1/chat/completions: This model's maximum "
        "context length is 8192 tokens, but your prompt has 9000 "
        "tokens.")


def _auth_400() -> RuntimeError:
    """A 400 WITHOUT the context signature (bad auth): not recoverable."""
    return RuntimeError(
        "HTTP 400 from /v1/chat/completions: invalid api key")


def _turn(call_id: str, name: str, arguments: dict, **extra) -> dict:
    return dict({"content": "",
                 "tool_calls": [tool_call(call_id, name, arguments)]},
                **extra)


def _read_turn(call_id: str, line: int, **extra) -> dict:
    """One working step: a read of a distinct line (never a duplicate)."""
    return _turn(call_id, "read_file",
                 {"path": "GOAL.md", "start_line": line,
                  "end_line": line}, **extra)


class RaisingChat:
    """Scripted chat client that raises instead of returning.

    ``script`` entries are message dicts (returned one per call, last
    one repeats) or exception instances (raised on that call). The
    call-time conversation snapshots work exactly like
    :class:`~ralphman.loop.tests.fakes.FakeChat`'s — needed to assert
    on the message list a post-recovery retry actually sends.
    """

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.calls: list[list[dict]] = []
        self.conversation_snapshots: list[list[dict]] = []
        self.index = 0

    def __call__(self, messages: list[dict]) -> dict:
        self.calls.append(messages)
        self.conversation_snapshots.append(
            [dict(m, content=m.get("content")) for m in messages])
        if self.index < len(self.script):
            entry = self.script[self.index]
            self.index += 1
        else:
            entry = self.script[-1]
        if isinstance(entry, BaseException):
            raise entry
        return dict(entry)


def _events_of(sink: MemorySink, kind: str) -> list[dict]:
    return [e for e in sink.events if e["kind"] == kind]


def _no_orphaned_tool_calls(messages: list[dict]) -> bool:
    """Every assistant tool_calls entry is answered by its tool result.

    The well-formedness invariant a rewind must preserve: after the
    last assistant message carrying tool calls, each call id appears
    among the tool-result ids that follow it.
    """
    for i, message in enumerate(messages):
        if not (isinstance(message, dict)
                and message.get("role") == "assistant"):
            continue
        calls = message.get("tool_calls") or []
        if not calls:
            continue
        answered = {
            m.get("tool_call_id")
            for m in messages[i + 1:]
            if isinstance(m, dict) and m.get("role") == "tool"
        }
        if any(call.get("id") not in answered for call in calls):
            return False
    return True


def _write_big_goal(case: EngineTestBase, lines: int = 4) -> None:
    """GOAL.md with big content lines so read_file results are ~405 tokens."""
    (case.workspace / "GOAL.md").write_text(
        "\n".join(BIG_LINE for _ in range(lines)), encoding="utf-8")


class ContextClassifierTests(unittest.TestCase):
    """The conservative 400 classifier, in isolation."""

    def test_context_400_with_signature_classifies(self):
        self.assertTrue(is_context_exceeded(_context_400()))
        self.assertTrue(is_context_exceeded(RuntimeError(
            "HTTP 400 from /v1/chat/completions: prompt is too long")))
        self.assertTrue(is_context_exceeded(ValueError(
            "context_length_exceeded")))

    def test_plain_400_and_unrelated_errors_do_not_classify(self):
        # A 400 without the context signature (auth, bad shape) is not
        # a context failure: it must propagate untouched.
        self.assertFalse(is_context_exceeded(_auth_400()))
        self.assertFalse(is_context_exceeded(RuntimeError("HTTP 500 boom")))
        self.assertFalse(is_context_exceeded(ValueError("bad arguments")))


class UnderBudgetTests(EngineTestBase):
    """An estimate under the budget cliff sends normally, no ladder."""

    def test_under_budget_sends_without_recovery(self):
        _write_big_goal(self)
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _read_turn("c2", 2, usage=COOL_USAGE),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=4, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(_events_of(sink, "context_collapse_forced"), [])
        self.assertEqual(_events_of(sink, "context_rewind"), [])
        self.assertEqual(_events_of(sink, "context_exhausted"), [])


class ForcedCollapseTests(EngineTestBase):
    """Over budget: the ladder collapses first; enough collapse clears it."""

    def test_over_budget_collapses_first_and_run_completes(self):
        # Anchor 900 (call 3's observation) + one turn of growth
        # (~123) = ~1,023 > the 980 cliff at the pre-flight check for
        # call 4. Collapsing the oldest tool result (the newest two
        # stay verbatim) saves ~98 — enough: ~925 < 980. The run
        # completes without a rewind (an insufficient collapse is what
        # triggers a rewind — covered separately below).
        _write_big_goal(self)
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _read_turn("c2", 2, usage=COOL_USAGE),
            _read_turn("c3", 3, usage=HOT_USAGE),
            _read_turn("c4", 4, usage=COOL_USAGE),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=6, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        collapses = _events_of(sink, "context_collapse_forced")
        self.assertEqual(len(collapses), 1)
        self.assertGreater(collapses[0]["payload"]["collapsed"], 0)
        self.assertEqual(collapses[0]["payload"]["keep_recent"], 2)
        self.assertEqual(_events_of(sink, "context_rewind"), [])
        # The run record ends complete, not error.
        self.assertEqual(sink.iterations[-1]["status"], "complete")
        # No orphaned tool_calls in any conversation the model saw.
        for snapshot in chat.conversation_snapshots:
            self.assertTrue(_no_orphaned_tool_calls(snapshot))


class RewindTests(EngineTestBase):
    """Collapse insufficient: rewind to the right, turn-aligned boundary."""

    def test_collapse_insufficient_rewinds_to_turn_boundary(self):
        # Anchor 960 (call 3's observation) + one turn of growth
        # (~123) = ~1,083 > the 980 cliff at the pre-flight check for
        # call 4. Collapsing the oldest tool result saves ~98 — but
        # the newest two results stay verbatim and the anchor still
        # counts them, so the estimate stays over (~985 > 980). The
        # ladder rewinds to a turn boundary instead — the popped span
        # is aligned so no tool_calls entry is orphaned — and the
        # retried call completes.
        _write_big_goal(self)
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _read_turn("c2", 2, usage=COOL_USAGE),
            _read_turn("c3", 3, usage=HOTTER_USAGE),
            _read_turn("c4", 4, usage=COOL_USAGE),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=6, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        rewinds = _events_of(sink, "context_rewind")
        self.assertGreaterEqual(len(rewinds), 1)
        # Every conversation the model saw stays turn-aligned.
        for snapshot in chat.conversation_snapshots:
            self.assertTrue(_no_orphaned_tool_calls(snapshot))
        self.assertEqual(sink.iterations[-1]["status"], "complete")

    def test_reactive_400_runs_recovery_and_retries_once(self):
        # The estimate stayed under the cliff (anchor 300), so the
        # pre-flight check passed — but the provider still rejected
        # the call (call 4 raises). The backstop runs the ladder once
        # and retries: the retry succeeds and the run completes.
        _write_big_goal(self)
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _read_turn("c2", 2, usage=COOL_USAGE),
            _read_turn("c3", 3, usage=COOL_USAGE),
            _context_400(),
            _read_turn("c5", 5, usage=COOL_USAGE),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=6, progress_steps=1),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        # The retry (call index 4) saw a turn-aligned list.
        self.assertTrue(_no_orphaned_tool_calls(
            chat.conversation_snapshots[4]))
        self.assertEqual(sink.iterations[-1]["status"], "complete")
        # A thinking phase precedes EVERY model call, including the
        # post-recovery retry: step 4 emits its usual thinking phase,
        # then the forced collapse, then a SECOND thinking phase for
        # the retry (the duplicate is harmless — the client mode is
        # already thinking). Four read turns execute, so four
        # thinking and four executing phases.
        kinds = sink.kinds(1)
        step_block = ["goal_phase", "model_message",
                      "goal_phase", "tool_call", "tool_result"]
        self.assertEqual(kinds, ["iteration_start", "system_prompt"]
                         + step_block * 3
                         + ["goal_phase", "context_collapse_forced",
                            "goal_phase", "model_message",
                            "goal_phase", "tool_call", "tool_result"]
                         + ["goal_phase", "model_message"]
                         + ["complete"])
        self.assertEqual(
            [e["payload"]["mode"] for e in sink.events
             if e["kind"] == "goal_phase"],
            ["thinking", "executing"] * 3
            + ["thinking", "thinking", "executing", "thinking"])


class RewindExhaustedTests(EngineTestBase):
    """No checkpoint fits: the iteration fails legibly, no doomed send."""

    def test_exhausted_ladder_fails_with_clear_status(self):
        # A 5,000-token observation puts the estimate far past the 980
        # cliff and past what any collapse can clear; every rewind
        # lands on a checkpoint whose estimate stays over the cliff,
        # the checkpoints run out, and the iteration reports
        # ``context_exhausted`` with the ladder's error text. No
        # doomed request is sent after the failure. max_iterations=1
        # keeps the run from retrying.
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage={"prompt_tokens": 5000,
                                       "completion_tokens": 10}),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=4, progress_steps=1,
                                        max_iterations=1),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error, CONTEXT_EXHAUSTED_ERROR)
        exhausted = _events_of(sink, "context_exhausted")
        self.assertEqual(len(exhausted), 1)
        self.assertGreater(exhausted[0]["payload"]["estimate"],
                           WINDOW - CAP)
        # No doomed request was sent after the ladder failed.
        self.assertEqual(len(chat.calls), 1)


class ReactiveBackstopTests(EngineTestBase):
    """The 400 backstop: recover once, retry once, then propagate."""

    def test_second_context_400_propagates(self):
        # Both calls 400: the backstop recovers and retries once; the
        # second failure escapes the iteration to the engine's outer
        # handler, which fails the run with the error in its message —
        # a legible failure, never a silent swallow.
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _context_400(),
            _context_400(),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=4, progress_steps=1,
                                        max_iterations=1),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("maximum context", result.error)
        # The error event carries it to the log.
        errors = _events_of(sink, "error")
        self.assertEqual(len(errors), 1)
        self.assertIn("maximum context", errors[0]["payload"]["error"])
        # Exactly three model calls: the first 400, the one retry (also
        # 400), and nothing else — the second failure escapes without
        # another attempt.
        self.assertEqual(len(chat.calls), 3)

    def test_under_estimate_400_forces_collapse_and_retries_smaller_list(self):
        # The incident replay: the estimate sits just UNDER the cliff
        # at the step-4 call (anchor 800 from call 3's observation +
        # ~124 tokens of appended content = ~924 < the 980 cliff), so
        # the predictive check passes and the request is sent — and
        # the provider rejects it anyway (call 4 raises the context
        # 400: the true prompt crossed the line the estimate missed).
        #
        # The old backstop re-consulted the SAME estimate on the
        # reactive path, saw "fits", and did nothing — the retry
        # re-sent the byte-identical list and drew the identical 400.
        # The forced path must collapse unconditionally: the retry
        # carries the collapsed list with the oldest tool result
        # replaced by the placeholder, and the run completes.
        _write_big_goal(self)
        sink = MemorySink()
        # Script shape: three read turns (the third anchored under
        # the nudge line but near the cliff), the 400 at step 4, then
        # a read turn for the retry and the completion. The cool 300s
        # keep the estimate low at steps 1-3; NEAR_CLIFF_USAGE pins
        # the step-4 estimate under the cliff without any pre-flight
        # collapse and without the advisory nudge firing (see its
        # constant's note).
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _read_turn("c2", 2, usage=COOL_USAGE),
            _read_turn("c3", 3, usage=NEAR_CLIFF_USAGE),
            _context_400(),
            _read_turn("c5", 5, usage=COOL_USAGE),
            dict(DONE),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=6, progress_steps=1),
                          chat=chat)
        # (c) the run does not propagate the 400.
        self.assertEqual(result.status, "complete")
        # (a) the collapse happened on the reactive path.
        collapses = _events_of(sink, "context_collapse_forced")
        # Exactly one forced collapse: the reactive one at step 4.
        # (A predictive collapse means the post-collapse estimate
        # drifted back over the cliff — the script is wrong, not the
        # fix.)
        self.assertEqual(len(collapses), 1)
        self.assertGreater(collapses[0]["payload"]["collapsed"], 0)
        # (b) the retried request is smaller than the failed one:
        # every tool result's content shrank (oldest replaced by the
        # placeholder), with no turn dropped (no rewind was needed).
        failed = chat.conversation_snapshots[3]
        retried = chat.conversation_snapshots[4]
        self.assertEqual(len(failed), len(retried))
        failed_chars = sum(len(m.get("content") or "") for m in failed)
        retried_chars = sum(len(m.get("content") or "") for m in retried)
        self.assertLess(retried_chars, failed_chars)
        tool_contents = [m["content"] for m in retried
                         if m.get("role") == "tool"]
        self.assertIn("Earlier tool result dropped", tool_contents[0])
        for recent in tool_contents[1:]:
            self.assertNotIn("Earlier tool result dropped", recent)
        # And the retry stayed turn-aligned.
        self.assertTrue(_no_orphaned_tool_calls(retried))

    def test_non_context_error_propagates_untouched(self):
        # A non-context 400 (bad auth) is not relabelled: it escapes
        # the iteration with its own message, no recovery events fire,
        # and no retry is attempted.
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _auth_400(),
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=4, progress_steps=1,
                                        max_iterations=1),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("invalid api key", result.error)
        self.assertEqual(_events_of(sink, "context_collapse_forced"), [])
        self.assertEqual(_events_of(sink, "context_rewind"), [])
        # No retry happened: every call raised the same auth error
        # (the fake repeats its last script entry), and each escape
        # ended the iteration — two attempts total, no recovery.
        self.assertEqual(len(chat.calls), 2)


if __name__ == "__main__":
    unittest.main()
