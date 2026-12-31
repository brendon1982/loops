"""Failure-path tests for the loop engine: terminal iteration rows,
error-event attribution, and the never-raise contract.

Covers the engine's error-handling paths end to end through
``run_loop``:

* an error mid-iteration still finishes the iteration row with a
  terminal status (never a NULL-status row left behind);
* the ``context_exhausted`` early return likewise finishes the row;
* a sink whose write raises never lets ``run_loop`` raise — the
  failed ``LoopResult`` is still returned;
* the terminal error event is attributed to the iteration the failure
  happened in (not a fixed 0).

The fakes are injected at every external boundary (no real model
calls, no real data dir); the network guard is installed per module
(repo convention).

Run with:  python -m unittest ralphman.loop.tests.test_engine_failure_paths -v
"""

from __future__ import annotations

import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402


class _FailingSink:
    """A sink whose write method raises on demand.

    ``fail_emit_kind`` names the event kind whose ``emit`` raises (the
    engine still runs its normal flow for every other event); a
    non-``None`` ``fail_finish`` makes every ``iteration_finish`` raise.
    """

    def __init__(self, fail_emit_kind: str | None = None,
                 fail_finish: bool = False) -> None:
        self.fail_emit_kind = fail_emit_kind
        self.fail_finish = fail_finish
        self.finishes: list[tuple] = []

    def emit(self, run_id, iteration, kind, step, payload, created):
        if kind == self.fail_emit_kind:
            raise OSError("sink emit exploded")

    def iteration_start(self, run_id, number, created):
        pass

    def iteration_finish(self, run_id, number, status, created,
                         steps=None, tokens=None):
        if self.fail_finish:
            raise OSError("sink finish exploded")
        self.finishes.append((number, status))


class TestErrorPathIterationRow(EngineTestBase):
    def test_chat_failure_finishes_iteration_row_failed(self):
        # A chat() failure mid-iteration must not leave the row behind
        # with a NULL status: the error path finishes it with "failed",
        # the status the LoopResult carries.
        sink = MemorySink()

        def boom(messages):
            raise RuntimeError("model exploded")

        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=boom)
        self.assertEqual(result.status, "failed")
        self.assertEqual(len(sink.iterations), 1)
        row = sink.iterations[0]
        self.assertEqual(row["number"], 1)
        self.assertEqual(row["status"], "failed")
        self.assertIsNotNone(row["finished"])

    def test_context_exhausted_early_return_finishes_iteration_row(self):
        # The context_exhausted early return is an error path too: the
        # iteration row must end with a terminal status. (The engine
        # finishes the row before the status branch dispatches, so the
        # row carries the iteration's own status, not "failed".)
        sink = MemorySink()

        class ExhaustedChat:
            """Raises a context-exceeded error for the first call."""

            def __init__(self) -> None:
                self.calls = 0

            def __call__(self, messages):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError(
                        "HTTP 400: context_length_exceeded")
                # The forced recovery ladder rewinds past every
                # checkpoint: the ladder fails and the iteration
                # returns context_exhausted.
                return {"content": "ignored", "tool_calls": []}

        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=1),
                          chat=ExhaustedChat())
        self.assertEqual(result.status, "failed")
        self.assertEqual(len(sink.iterations), 1)
        row = sink.iterations[0]
        self.assertIsNotNone(row["status"],
                         "the row must not be left with a NULL status")
        self.assertIsNotNone(row["finished"])


class TestRunLoopNeverRaises(EngineTestBase):
    def test_failing_sink_does_not_make_run_loop_raise(self):
        # The engine's contract: run_loop never raises. When the sink
        # write is the failing operation, the error handler's own emit
        # must not escape — the failed LoopResult is still returned.
        # The error handler's own emit is the broken write: the run
        # fails normally, and the reporting of the failure must not
        # escape on top of it.
        sink = _FailingSink(fail_emit_kind="error")

        def boom(messages):
            raise RuntimeError("model exploded")

        try:
            result = run_loop(GOAL, self.workspace, sink, self.settings(),
                              chat=boom)
        except Exception as exc:  # pragma: no cover - contract breach
            self.fail(f"run_loop raised {exc!r} through a failing sink")
        self.assertEqual(result.status, "failed")
        self.assertIn("model exploded", result.error)
        # The failed iteration's row is still finished "failed" (the
        # finish write is not the broken one here).
        self.assertEqual(sink.finishes, [(1, "failed")])

    def test_failing_iteration_finish_does_not_make_run_loop_raise(self):
        # Same contract on the other sink write in the error handler:
        # a broken iteration_finish must not replace the real failure.
        sink = _FailingSink(fail_finish=True)

        def boom(messages):
            raise RuntimeError("model exploded")

        try:
            result = run_loop(GOAL, self.workspace, sink, self.settings(),
                              chat=boom)
        except Exception as exc:  # pragma: no cover - contract breach
            self.fail(f"run_loop raised {exc!r} through a failing finish")
        self.assertEqual(result.status, "failed")
        self.assertIn("model exploded", result.error)


class TestErrorEventAttribution(EngineTestBase):
    def test_error_event_carries_failing_iteration_number(self):
        # The terminal error event must name the iteration the failure
        # happened in — the goal-detail UI groups events per iteration,
        # and a fixed 0 misattributes the failure.
        sink = MemorySink()
        state = {"n": 0}

        def fail_second(messages):
            state["n"] += 1
            if state["n"] == 2:
                raise RuntimeError("model exploded")
            return {"content": "working", "tool_calls": []}

        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_iterations=3), chat=fail_second)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.iterations, 2)
        error_event = sink.find("error")
        self.assertIsNotNone(error_event)
        self.assertEqual(error_event["iteration"], 2)
        # Every iteration row the run opened ends terminal: iteration 1
        # completed normally, iteration 2 is finished "failed" by the
        # error path.
        statuses = {row["number"]: row["status"] for row in sink.iterations}
        self.assertEqual(statuses, {1: "no_action", 2: "failed"})


if __name__ == "__main__":
    unittest.main()
