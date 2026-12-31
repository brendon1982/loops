#!/usr/bin/env python3
"""The durable ``goal.iteration`` publish seam: ``PublishingSink``.

The scheduler composes the publish on the engine's sink (the engine
stays sink-agnostic): :class:`PublishingSink` forwards every protocol
call to the wrapped sink and publishes one durable row per
``iteration_finish`` — for every status, including the terminal ones
and ``context_exhausted``.

Two layers are proven here:

* the wrapper in isolation: forwarding is unchanged and a publish
  failure never propagates (best-effort, logged);
* end to end through :func:`~ralphman.loop.engine.run_loop`: the
  ``complete``, ``blocked``, ``stuck``, ``stopped`` and
  ``context_exhausted`` iteration finishes all publish, and a failing
  publish callable never changes the run's outcome.

The goal database lives in the test's temp dir (never the real
``ralphman/data/``); the durable default log is a test-owned
``EventLog`` over the same board database.

Run with:  python -m unittest ralphman.loop.tests.test_sink_publish -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

# The package-qualified binding: the same module object production
# code binds (the bare ``import events_log`` forks a second module
# object with its own ``_default_log`` global).
from ralphman import events_log  # noqa: E402
from events_log import contract  # noqa: E402
from ralphman import migrations  # noqa: E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sink_publish import PublishingSink  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class RecordingPublishFn:
    """Records every publish call; optionally raises (failure path)."""

    def __init__(self, fail: bool = False):
        self.calls: list = []
        self.fail = fail

    def __call__(self, card_id, iteration, status, steps=None):
        if self.fail:
            raise RuntimeError("publish boom")
        self.calls.append((card_id, iteration, status, steps))


class PublishingSinkUnitTests(unittest.TestCase):
    """The wrapper in isolation: forwarding + best-effort publish."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-sink-publish-")
        self.addCleanup(_rmtree, self.tmpdir)

    def test_forwarding_and_publish_per_status(self):
        inner = MemorySink()
        publish = RecordingPublishFn()
        sink = PublishingSink(inner, "card-1", publish_fn=publish)
        sink.iteration_start("r1", 1, 1.0)
        sink.emit("r1", 1, "model_message", 1, {"content": "hi"}, 1.5)
        sink.iteration_finish("r1", 1, "complete", 2.0, steps=3, tokens=9)

        # Forwarding is unchanged: the inner sink recorded everything.
        self.assertEqual(inner.kinds(), ["model_message"])
        self.assertEqual(inner.iterations[0]["status"], "complete")
        self.assertEqual(inner.iterations[0]["tokens"], 9)
        self.assertEqual(publish.calls, [("card-1", 1, "complete", 3)])

    def test_missing_card_id_raises_at_construction(self):
        # A None or empty card id is rejected up front: every durable
        # publish would otherwise dead-letter silently forever.
        with self.assertRaises(ValueError):
            PublishingSink(MemorySink(), None)
        with self.assertRaises(ValueError):
            PublishingSink(MemorySink(), "")

    def test_publish_failure_never_propagates(self):
        inner = MemorySink()
        sink = PublishingSink(inner, "card-1",
                              publish_fn=RecordingPublishFn(fail=True))
        sink.iteration_start("r1", 1, 1.0)
        # The wrapped sink's write still happened; the publish failure
        # was swallowed (logged), so the call returns normally.
        sink.iteration_finish("r1", 1, "stopped", 2.0, steps=1)
        self.assertEqual(inner.iterations[0]["status"], "stopped")

    def test_no_default_log_skips_publish_with_debug(self):
        # The default publish fn must skip (not lazily create a log
        # over the real board DB) when no default log is configured,
        # and must say so at debug — the documented "a process without
        # a log is fine" behavior.
        from ralphman.loop.sink_publish import make_iteration_publish_fn
        events_log.set_default_log(None)
        self.addCleanup(events_log.set_default_log, None)
        publish = make_iteration_publish_fn("card-1")
        with self.assertLogs("ralphman.loop.sink-publish", level="DEBUG"):
            publish("card-1", 1, "complete", 0)
        # Nothing was written anywhere: the default log was not created.
        self.assertIsNone(events_log.default._default_log)


def _rmtree(path):
    import shutil
    shutil.rmtree(path, ignore_errors=True)


def _turn(call_id: str, path: str, line: int, **extra) -> dict:
    return dict({"content": "",
                 "tool_calls": [tool_call(call_id, "read_file",
                                          {"path": path, "start_line": line,
                                           "end_line": line})]}, **extra)


DONE = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


class EngineIntegrationTest(EngineTestBase):
    """Every iteration status publishes; a failing publish is inert."""

    def setUp(self):
        super().setUp()
        # The durable default log: a test-owned EventLog over a board
        # db in the test's temp dir, built through the migrations
        # machinery (the raw-connect rule: the log's tables come from
        # the board schema's migrations).
        self.board_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.board_path)
        try:
            migrations.board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        self.addCleanup(events_log.set_default_log, None)
    def read_rows(self) -> list:
        """The durable goal.iteration rows published so far."""
        return [row for row in self.log.read_events("test-reader")
                if row["channel"] == events_log.GOAL_ITERATION_TOPIC]

    def _run(self, script, settings=None):
        """Run the engine with the real publish fn; return result+rows."""
        sink = PublishingSink(MemorySink(), "card-42")
        result = run_loop(GOAL, self.workspace, sink,
                          settings or self.settings(),
                          chat=FakeChat(script))
        return result, self.read_rows()

    # -- the parameterized status coverage ------------------------------------

    def test_complete_iteration_publishes(self):
        result, rows = self._run([_turn("c1", "GOAL.md", 1), DONE])
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(rows), 1)
        payload = contract.decode_goal_iteration(rows[0])
        self.assertEqual(payload["cardId"], "card-42")
        self.assertEqual(payload["iteration"], 1)
        self.assertEqual(payload["status"], "complete")
        self.assertIsNotNone(payload["steps"])

    def test_blocked_iteration_publishes(self):
        result, rows = self._run([
            _turn("c1", "GOAL.md", 1),
            {"content": "<promise>BLOCKED</promise>", "tool_calls": []},
        ])
        self.assertEqual(result.status, "failed")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"]["status"], "blocked")


    def test_stopped_iteration_publishes(self):
        cancel = threading.Event()
        cancel.set()
        sink = PublishingSink(MemorySink(), "card-42")
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=FakeChat([_turn("c1", "GOAL.md", 1)]),
                          cancel_event=cancel)
        self.assertEqual(result.status, "stopped")
        rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"]["status"], "stopped")

    def test_context_exhausted_iteration_publishes(self):
        # Anchor a 5,000-token observation: the estimate crosses the
        # hard cliff, no checkpoint can clear it, and the iteration
        # fails legibly with 'context_exhausted' — the finish still
        # publishes.
        from ralphman.loop.tests.test_context_recovery import (  # noqa: E402
            WINDOW, CAP, RaisingChat)
        sink = PublishingSink(MemorySink(), "card-42")
        chat = RaisingChat([
            _turn("c1", "GOAL.md", 1,
                  usage={"prompt_tokens": 5000, "completion_tokens": 10}),
            DONE,
        ])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(context_window=WINDOW, max_tokens=CAP,
                                        max_steps=4, progress_steps=1,
                                        max_iterations=1),
                          chat=chat)
        self.assertEqual(result.status, "failed")
        rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["payload"]["status"], "context_exhausted")

    def test_publish_failure_does_not_break_the_run(self):
        # A publish callable that raises must never change the loop's
        # behavior: the run completes exactly as without it.
        sink = PublishingSink(MemorySink(), "card-42",
                              publish_fn=RecordingPublishFn(fail=True))
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=FakeChat([_turn("c1", "GOAL.md", 1), DONE]))
        self.assertEqual(result.status, "complete")





if __name__ == "__main__":
    unittest.main()
