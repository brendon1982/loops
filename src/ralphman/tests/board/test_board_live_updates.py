#!/usr/bin/env python3
"""End-to-end verification: board updates go live during a card run.

This module is the integration proof for the two prior goals:

* the scheduler publishes ``card_moved`` on the board channel at every
  lifecycle move (``scheduler.publish_card_moved``), and
* ``card-<id>`` SSE connections multiplex the board base layer into the
  same stream (``sse.serve_sse``).

Each test attaches a real SSE handler (``RalphManHandler._serve_sse``
via the ``FakeHandler`` recorder pattern from ``test_board_sse.py``) to
the board channel, runs a card through the real ``Scheduler`` with a
fake loop runner, and asserts the client observes the lifecycle moves
as ``card_moved`` frames — with no manual refresh in between.

Manual smoke check (goal item 3; requires a browser, so it is
documented here rather than automated):

1. Start the server (``python server.py``), open the board
   view, and create a hello-world card.
2. Move the card to *todo* and start the scheduler. With the board view
   open (no dialog), the card must visibly move backlog -> todo -> wip
   -> done (or failed) on its own — no page reload, no manual refresh.
3. Repeat with the goal dialog open on the card: the dialog subscribes
   to ``card-<id>``, and the columns behind it must still update live
   (the board base layer is multiplexed onto the card channel).

Run with:  python -m unittest ralphman.tests.board.test_board_live_updates -v
"""

import json
import os
import sys
import threading
import time
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.join(sys_path_hack, "migrations"))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.board_api  # noqa: E402
board_api = ralphman.board_api  # noqa: F811
import ralphman.events as event_bus_module  # noqa: E402
events = ralphman.events  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.events_log as events_log_pkg  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.scheduler as scheduler_module  # noqa: E402
scheduler = ralphman.scheduler  # noqa: F811
import ralphman.sse  # noqa: E402
sse = ralphman.sse  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from board_api_helpers import BoardApiTestCase, _FakeResult  # noqa: E402
from event_wait_helpers import (  # noqa: E402
    collect_events_until,
    subscribe_with_queue,
    wait_for_frames,
)
from sse_handler_helpers import FakeHandler, FakeWFile  # noqa: E402


def _parse_frames(raw):
    """Parse SSE bytes into a list of ``(event_type, payload_dict)``.

    Heartbeat comments (``: ping``) are skipped. The stream is parsed
    incrementally so a still-open connection's partial trailing block
    does not break the parse.
    """
    frames = []
    text = raw.decode("utf-8")
    # Split on complete blocks only; a trailing partial block (no blank
    # line yet) is left unparsed until more data arrives.
    blocks = text.split("\n\n")
    for block in blocks[:-1]:
        event_type = None
        data_lines = []
        for line in block.split("\n"):
            if line.startswith("event: "):
                event_type = line[len("event: "):]
            elif line.startswith("data: "):
                data_lines.append(line[len("data: "):])
        if event_type is not None and data_lines:
            frames.append((event_type, json.loads("\n".join(data_lines))))
    return frames


class BoardLiveUpdateTest(BoardApiTestCase):

    def setUp(self):
        super().setUp()
        # ``events.publish`` fans out to the top-level module object and
        # the package-qualified twin separately; point both at this
        # test's board db so no publish can reach the real ``data/``.
        events_log_pkg.set_default_log(events_log_pkg.EventLog(
            paths.BOARD_DB_FILE, journal_mode="OFF"))
        self._saved_heartbeat = sse.SSE_HEARTBEAT_SECONDS
        sse.SSE_HEARTBEAT_SECONDS = 0.05
        # A previous test's shutdown_all() may have set the shutdown
        # flag; clear it so new handlers actually stream.
        sse.sse_shutdown.clear()

    def tearDown(self):
        sse.sse_shutdown.set()  # unblock any handler still looping
        sse.SSE_HEARTBEAT_SECONDS = self._saved_heartbeat
        events_log_pkg.set_default_log(None)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def _attach_sse_client(self, channel):
        """Attach a recording SSE handler to ``channel``; return (wfile, thread)."""
        wfile = FakeWFile()
        handler = FakeHandler("/api/events?channel=%s" % channel, wfile)
        thread = threading.Thread(target=sse.serve_sse, args=(handler,),
                                  daemon=True)
        thread.start()
        return wfile, handler, thread

    def _wait_subscribed(self, channel, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if event_bus_module.bus.subscriber_count(channel) >= 1:
                return True
            time.sleep(0.01)
        return False

    def _wait_for(self, predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def _subscribe_queue(self, channel):
        """Bus subscription whose queue backs the event-correlated wait.

        Teardown unsubscribes twice (here and via cleanup);
        ``bus.unsubscribe`` is idempotent.
        """
        return subscribe_with_queue(channel, self.addCleanup)

    def _unsubscribe(self, channel, queue_):
        event_bus_module.bus.unsubscribe(channel, queue_)

    def _run_card(self, result_status, error=""):
        """Run one card through the scheduler with a fake runner.

        The card must already be in ``todo``. The fake runner returns
        ``result_status`` immediately; the scheduler applies the
        lifecycle move and publishes ``card_moved`` on the board
        channel.
        """

        def fake_runner(card_arg, cancel_event, force_progress_event=None):
            return _FakeResult(result_status, error=error)

        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()

    def _card_moved_columns(self, wfile, card_id):
        """Columns of every ``card_moved`` frame for ``card_id``, in order.

        Handles both frame shapes: the plain board-channel payload
        (``{"card": ...}``) and the multiplexed base-layer envelope
        (``{"channel": "board", "type": ..., "data": {"card": ...}}``).
        """
        columns = []
        for event, payload in _parse_frames(wfile.getvalue()):
            if event != "card_moved":
                continue
            card = payload.get("card")
            if card is None and isinstance(payload.get("data"), dict):
                card = payload["data"].get("card")
            if isinstance(card, dict) and card.get("id") == card_id:
                columns.append(card.get("column"))
        return columns

    # -- tests ---------------------------------------------------------------

    def test_board_client_observes_todo_wip_done_without_refresh(self):
        """Happy path: a board-channel client sees the full lifecycle live."""
        card = self._create_card("Live happy")
        self._move(card["id"], column="todo")
        wfile, handler, thread = self._attach_sse_client("board")
        queue_ = self._subscribe_queue("board")
        try:
            self.assertTrue(self._wait_subscribed("board"))
            self._run_card("complete")
            # The todo->wip->done lifecycle publishes exactly two
            # card_moved events (plus a scheduler_status push per
            # loop transition); block on the board queue for both
            # card_moved events instead of polling the wfile's
            # buffered bytes.
            events = collect_events_until(queue_, timeout=10.0, expected=4)
            self.assertEqual([e["type"] for e in events
                              if e["type"] == "card_moved"],
                             ["card_moved", "card_moved"])
            self.assertTrue(wait_for_frames(
                wfile, (b"event: card_moved", b"\"column\": \"wip\"",
                        b"\"column\": \"done\""), timeout=10.0))
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe("board", queue_)
        # The moves arrived as pushes on the open stream — the client
        # never had to poll or refresh to see them.
        self.assertEqual(
            self._card_moved_columns(wfile, card["id"]), ["wip", "done"])
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_board_client_observes_todo_wip_failed_without_refresh(self):
        """Failed variant: the client sees wip then failed, live."""
        card = self._create_card("Live failed")
        self._move(card["id"], column="todo")
        wfile, handler, thread = self._attach_sse_client("board")
        queue_ = self._subscribe_queue("board")
        try:
            self.assertTrue(self._wait_subscribed("board"))
            self._run_card("failed", error="boom")
            # The todo->wip->failed lifecycle publishes exactly two
            # card_moved events (plus a scheduler_status push per
            # loop transition); block on the board queue for both.
            events = collect_events_until(queue_, timeout=10.0, expected=4)
            self.assertEqual([e["type"] for e in events
                              if e["type"] == "card_moved"],
                             ["card_moved", "card_moved"])
            self.assertTrue(wait_for_frames(
                wfile, (b"event: card_moved", b"\"column\": \"wip\"",
                        b"\"column\": \"failed\""), timeout=10.0))
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe("board", queue_)
        self.assertEqual(
            self._card_moved_columns(wfile, card["id"]), ["wip", "failed"])
        # The failed frame carries the runner's error text.
        failed_frames = [frame[1] for frame in _parse_frames(wfile.getvalue())
                         if frame[0] == "card_moved"
                         and frame[1].get("card", {}).get("id") == card["id"]
                         and frame[1]["card"]["column"] == "failed"]
        self.assertEqual(failed_frames[0]["card"]["error"], "boom")
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)

    def test_card_channel_client_sees_board_base_layer_during_run(self):
        """Dialog-open case: the card-<id> multiplex carries board moves.

        With the goal dialog open the client subscribes to ``card-<id>``
        instead of ``board``; the board base layer is multiplexed into
        that stream, so the board handler still fires ``refresh()`` and
        the columns behind the dialog update live.
        """
        card = self._create_card("Live dialog")
        self._move(card["id"], column="todo")
        channel = "card-%s" % card["id"]
        wfile, handler, thread = self._attach_sse_client(channel)
        board_queue = self._subscribe_queue("board")
        try:
            self.assertTrue(self._wait_subscribed(channel))
            self.assertTrue(self._wait_subscribed("board"))
            self._run_card("complete")
            # The lifecycle publishes two board-channel card_moved
            # events (plus a scheduler_status push per loop
            # transition); block on the board queue (the base layer
            # the card stream multiplexes) for both.
            events = collect_events_until(board_queue, timeout=10.0,
                                          expected=4)
            self.assertEqual([e["type"] for e in events
                              if e["type"] == "card_moved"],
                             ["card_moved", "card_moved"])
            self.assertTrue(wait_for_frames(
                wfile, (b"event: card_moved", b"\"column\": \"wip\"",
                        b"\"column\": \"done\""), timeout=10.0))
        finally:
            sse.sse_shutdown.set()
            thread.join(timeout=5)
            self._unsubscribe("board", board_queue)
        frames = _parse_frames(wfile.getvalue())
        moved = [payload for event, payload in frames
                 if event == "card_moved"
                 and payload.get("data", {}).get("card", {}).get("id")
                 == card["id"]]
        self.assertEqual([p["data"]["card"]["column"] for p in moved],
                         ["wip", "done"])
        # Every base-layer frame is wrapped in the {channel, type, data}
        # envelope the client's board handler unwraps before refreshing.
        for payload in moved:
            self.assertEqual(payload["channel"], "board")
            self.assertEqual(payload["type"], "card_moved")
            self.assertIn("card", payload["data"])
        # Both subscriptions are cleaned up on exit.
        self.assertEqual(
            event_bus_module.bus.subscriber_count(channel), 0)
        self.assertEqual(
            event_bus_module.bus.subscriber_count("board"), 0)


if __name__ == "__main__":
    unittest.main()
