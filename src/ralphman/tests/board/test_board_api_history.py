#!/usr/bin/env python3
"""Board history endpoint tests for the board API (``board_api/features.py``
``board_history`` route body plus per-card history reads): card history
ordering, history survival after deletion, board-wide history paging,
and scheduler-driven history rows.

Split out of the former ``test_board_api.py`` (goal: split by route
group, mirroring the ``ralphman/board_api/`` package layout). The shared
HTTP harness lives in ``board_api_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_api_history -v
"""

import queue
import time
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from board_api_helpers import (  # noqa: F401
    BoardApiTestCase,
    _FakeResult,
    _request,
)

# ``board_api_helpers`` puts the ralphman package on sys.path; import
# the runtime modules after it so the plain-name imports resolve.
import ralphman.events as event_bus_module  # noqa: E402
events = event_bus_module  # noqa: F811  # noqa: E402
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.scheduler as scheduler_module  # noqa: E402
scheduler = ralphman.scheduler  # noqa: F811


class BoardApiHistoryTest(BoardApiTestCase):

    # -- history endpoints --------------------------------------------------

    def test_card_history_oldest_first(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        self._move(card["id"], column="done")
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual(len(history), 3)
        self.assertEqual([h["to_column"] for h in history],
                         ["backlog", "todo", "done"])
        self.assertEqual([h["reason"] for h in history],
                         ["create", "agent", "agent"])
        ids = [h["id"] for h in history]
        self.assertEqual(ids, sorted(ids))  # oldest first

    def test_card_history_survives_deletion(self):
        card = self._create_card()
        self._move(card["id"], column="todo")
        status, _ = _request(self.base + "/api/board/cards/%s" % card["id"],
                             "DELETE")
        self.assertEqual(status, 200)
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 2)

    def test_board_history_newest_first_with_paging(self):
        a = self._create_card("A")
        b = self._create_card("B")
        self._move(a["id"], column="todo")
        self._move(b["id"], column="todo")
        self._move(a["id"], column="done")
        # Rows: a-feature-create, b-feature-create, a-create, b-create,
        # a->todo, b->todo, a->done (7 total — every card is
        # feature-scoped, and each feature's ``create`` history row
        # precedes its card's rows).
        status, body = _request(self.base + "/api/board/history")
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual(len(history), 7)
        ids = [h["id"] for h in history]
        self.assertEqual(ids, sorted(ids, reverse=True))  # newest first
        self.assertEqual(history[0]["to_column"], "done")
        # Paging: limit + offset.
        status, body = _request(self.base + "/api/board/history?limit=2&offset=1")
        self.assertEqual(status, 200)
        self.assertEqual(len(body["history"]), 2)
        self.assertEqual(body["history"][0]["id"], ids[1])
        self.assertEqual(body["history"][1]["id"], ids[2])

    def test_board_history_bad_params_are_400(self):
        status, _ = _request(self.base + "/api/board/history?limit=abc")
        self.assertEqual(status, 400)
        status, _ = _request(self.base + "/api/board/history?offset=x")
        self.assertEqual(status, 400)

    def test_history_rows_after_loop_outcomes(self):
        """Scheduler-driven moves record history with scheduler reasons."""
        card = self._create_card()
        self._move(card["id"], column="todo")

        def fake_runner(card_arg, cancel_event, force_progress_event=None):
            return _FakeResult("complete")

        # The lifecycle move to ``done`` publishes ``card_moved`` on
        # the board channel *after* the move (and its history rows)
        # are committed, so blocking on that event replaces the
        # sleep-poll over the card's column: by the time it arrives,
        # the history rows are already durable.
        queue_ = event_bus_module.bus.subscribe(events_log.BOARD_CHANNEL)
        self.addCleanup(event_bus_module.bus.unsubscribe,
                        events_log.BOARD_CHANNEL, queue_)
        paths.scheduler = scheduler_module.Scheduler(
            paths.get_board_store(), fake_runner, poll_interval=0.05)
        paths.scheduler.start()
        deadline = time.monotonic() + 5.0
        seen_done = False
        while time.monotonic() < deadline and not seen_done:
            try:
                event = queue_.get(timeout=max(
                    0.0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if (event["type"] == "card_moved"
                    and event["payload"]["card"]["id"] == card["id"]
                    and event["payload"]["card"]["column"] == "done"):
                seen_done = True
        paths.scheduler.stop()
        paths.scheduler = None
        status, body = _request(
            self.base + "/api/board/cards/%s/history" % card["id"])
        self.assertEqual(status, 200)
        history = body["history"]
        self.assertEqual([h["to_column"] for h in history],
                         ["backlog", "todo", "wip", "done"])
        self.assertEqual([h["reason"] for h in history],
                         ["create", "agent", "scheduler", "scheduler"])
        self.assertEqual(history[-1]["exit_status"], "complete")


if __name__ == "__main__":
    unittest.main()
