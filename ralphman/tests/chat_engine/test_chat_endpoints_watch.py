#!/usr/bin/env python3
"""Unit tests for the watch endpoints: cancel-watch, the
chat-level stop flag, and the eager subscription cleanup on deletion.

Covers ``POST /api/chats/<id>/cancel-watch``, ``POST /api/chats/<id>/stop``
(chat-level stop), ``POST /api/chats/<id>/messages`` (flag clearing),
``DELETE /api/chats/<id>`` (eager subscription cancel) and the
``stopFlagged`` field on ``GET /api/chats/<id>``.

The board store is a real ``BoardStore`` in the test's temp dir (the
chat endpoints resolve it through ``paths.get_board_store()``); the
chat store is the per-test catalogue from ``ChatEndpointsTest``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_endpoints_watch -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Importing the helper first sets up sys.path for the ralphman modules.
# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_endpoints_helpers import ChatEndpointsTest, _request  # noqa: F401
import board_migrations  # noqa: E402,F401  (registers the board schema)
import chat_migrations  # noqa: E402,F401  (registers the chats schema)
import chat_api  # noqa: E402,F401
import paths  # noqa: E402,F401
from board import BoardStore  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402

try:
    from ralphman.subagent.cancellation import (
        cancellation as production_cancellation)
except ImportError:  # ralphman/ itself on sys.path (server layout)
    from subagent.cancellation import (  # type: ignore
        cancellation as production_cancellation)


def _subagent_call(call_id, brief="Do the thing."):
    """One parked ``subagent`` tool call (the engine's parking shape)."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "subagent",
                     "arguments": json.dumps({"brief": brief})},
    }


def _park_subagent_call(store, chat_id, call_id, brief="Do the thing."):
    """Persist a dangling subagent call AND its running run record."""
    run = store.create_subagent_run(chat_id, brief, tool_call_id=call_id)
    store.add_message(chat_id, "assistant", "",
                      tool_calls=[_subagent_call(call_id, brief)])
    return run


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



def _watch_call(call_id, name="goal_watch", arguments=None):
    """One parked watch tool call (the engine's parking shape)."""
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(arguments or
                                   {"goal_id": "g1", "until": "done"}),
        },
    }


class ChatWatchEndpointsTest(ChatEndpointsTest):

    def setUp(self):
        super().setUp()
        # ``paths.configure()`` already built a real board store in the
        # test's temp dir (the endpoints resolve it through
        # ``paths.get_board_store()``); the base's snapshot/restore
        # covers the ``paths.board_store`` global.
        self.board = paths.get_board_store()

    def tearDown(self):
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def _make_chat(self, title="T") -> str:
        _, created = _request(self.base + "/api/chats", "POST",
                              {"title": title})
        return created["id"]

    def _park_watch_call(self, chat_id, call_id="watch_00000001",
                        name="goal_watch", arguments=None):
        """Persist a dangling watch call the way the engine parks it.

        Returns the call id (``add_message`` returns the stored message,
        not the call, so the id is echoed back explicitly).
        """
        paths.get_chat_store().add_message(
            chat_id, "assistant", "",
            tool_calls=[_watch_call(call_id, name, arguments)])
        return call_id

    def _subscribe(self, chat_id, target_id=None, condition="done"):
        # The subscription requires the watched target to exist.
        card = self.board.create_card("Watched goal", feature_id=_fid(self.board))
        target_id = target_id or card["id"]
        sub_id, error = watch_support.register_subscription(
            self.board, chat_id, "goal", target_id, condition)
        self.assertIsNone(error)
        return sub_id

    def _subscription(self, sub_id) -> dict:
        with self.board._board() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE id = ?",
                (sub_id,)).fetchone()
        return dict(row)

    # -- cancel-watch ---------------------------------------------------------

    def test_cancel_watch_marks_cancelled_appends_result_clears_flag(self):
        chat_id = self._make_chat()
        sub_id = self._subscribe(chat_id)
        call_id = self._park_watch_call(chat_id)
        # The user stopped the chat while waiting; cancel-watch must
        # clear the flag too (the user has acted).
        turn_manager = chat_api.turn_manager_module.manager
        turn_manager.set_stop(chat_id)
        self.assertTrue(turn_manager.is_stop_set(chat_id))

        status, body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        # (the request must run before any store close in tearDown)
        self.assertEqual(status, 200)
        # The subscription row is cancelled.
        self.assertEqual(self._subscription(sub_id)["status"],
                         watch_support.STATUS_CANCELLED)
        # The synthetic tool result closes the history against the
        # ORIGINAL dangling call_id.
        messages = paths.get_chat_store().list_messages(chat_id)
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1]["role"], "tool")
        # ``_message_from_row`` omits the key when the column is null.
        self.assertEqual(messages[1].get("tool_call_id"), call_id)
        self.assertIn("cancelled", messages[1]["content"])
        # The stop flag is cleared and the chat is no longer parked.
        self.assertFalse(turn_manager.is_stop_set(chat_id))
        self.assertFalse(body["watchPending"])
        self.assertFalse(body["stopFlagged"])

    def test_cancel_watch_terminates_subagent_runs_and_appends_results(self):
        # The parked chat called two subagents; Stop must terminate
        # BOTH runs (per-run cancel event through the production
        # registry + terminal status), append one synthetic result per
        # dangling call, and clear the stop flag.
        chat_id = self._make_chat()
        store = paths.get_chat_store()
        run_a = _park_subagent_call(store, chat_id, "sub_a",
                                    brief="Audit the migrations.")
        run_b = _park_subagent_call(store, chat_id, "sub_b",
                                    brief="Patch the docs.")
        turn_manager = chat_api.turn_manager_module.manager
        turn_manager.set_stop(chat_id)
        # The production registry is what the worker consumes; the
        # endpoint must cancel through exactly this object.
        observed = []
        original_cancel = production_cancellation.cancel

        def spy_cancel(run_id):
            observed.append(run_id)
            return original_cancel(run_id)

        self.addCleanup(
            lambda: setattr(production_cancellation, "cancel",
                            original_cancel))
        production_cancellation.cancel = spy_cancel

        status, body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        # Both runs got the user-initiated termination signal.
        self.assertEqual(sorted(observed),
                         sorted([run_a["id"], run_b["id"]]))
        for run in (run_a, run_b):
            event = production_cancellation.register(run["id"])
            self.assertTrue(event.is_set())
        # Both run records are terminal.
        self.assertEqual(store.get_subagent_run(run_a["id"])["status"],
                         "cancelled")
        self.assertEqual(store.get_subagent_run(run_b["id"])["status"],
                         "cancelled")
        # One synthetic result per dangling call, phrased as the
        # user-initiated termination, against the ORIGINAL call ids.
        messages = store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(results), 2)
        for message in results:
            self.assertEqual(message["content"],
                             "Subagent terminated by the user. "
                             "You may continue.")
        self.assertEqual(sorted(m.get("tool_call_id") for m in results),
                         ["sub_a", "sub_b"])
        # The stop flag is cleared and the chat is no longer parked.
        self.assertFalse(turn_manager.is_stop_set(chat_id))
        self.assertFalse(body["watchPending"])
        self.assertFalse(body["stopFlagged"])

    def test_cancel_watch_leaves_terminal_subagent_runs_alone(self):
        # A run that already reached a terminal status needs no cancel
        # signal (its result arrives through the normal delivery); the
        # dangling call is still closed with a synthetic result.
        chat_id = self._make_chat()
        store = paths.get_chat_store()
        run = _park_subagent_call(store, chat_id, "sub_done")
        store.finish_subagent_run(run["id"], "complete",
                                  report={"summary": "done"})
        original_cancel = production_cancellation.cancel
        cancelled_ids = []

        def spy_cancel(run_id):
            cancelled_ids.append(run_id)
            return original_cancel(run_id)

        self.addCleanup(
            lambda: setattr(production_cancellation, "cancel",
                            original_cancel))
        production_cancellation.cancel = spy_cancel

        status, _body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(cancelled_ids, [])
        self.assertEqual(store.get_subagent_run(run["id"])["status"],
                         "complete")
        messages = store.list_messages(chat_id)
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertEqual(messages[-1].get("tool_call_id"), "sub_done")

    def test_cancel_watch_closes_the_whole_batch_and_resumes_once(self):
        # One assistant message with TWO dangling watch calls (one
        # batch): the cancel closes EVERY dangling call with a
        # synthetic result and feeds the batch settle check — the
        # batch is then fully answered, so exactly ONE resume turn
        # starts (the fake resume entry point records it).
        chat_id = self._make_chat()
        store = paths.get_chat_store()
        store.add_message(chat_id, "assistant", "",
                          tool_calls=[_watch_call("watch_b1"),
                                      _watch_call("watch_b2")])
        resumes = []
        original_resume = chat_api.resume_chat_turn
        self.addCleanup(lambda: setattr(chat_api,
                                        "resume_chat_turn", original_resume))
        import chat_api.watch as watch_module
        watch_module._resume_fn = lambda cid: resumes.append(cid)
        self.addCleanup(lambda: setattr(watch_module, "_resume_fn", None))

        status, body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        # Both calls of the batch are closed, one synthetic result each.
        results = [m for m in store.list_messages(chat_id)
                   if m["role"] == "tool"]
        self.assertEqual(sorted(m.get("tool_call_id") for m in results),
                         ["watch_b1", "watch_b2"])
        # The batch settled: exactly one resume was started.
        self.assertEqual(resumes, [chat_id])
        self.assertFalse(body["watchPending"])

    def test_cancel_watch_mixed_batch_closes_both_families(self):
        # One dangling watch call + one dangling subagent call: both
        # are closed (watch subscription cancelled, subagent run
        # terminal) with one synthetic result each.
        chat_id = self._make_chat()
        store = paths.get_chat_store()
        sub_id = self._subscribe(chat_id)
        self._park_watch_call(chat_id, call_id="watch_mix")
        run = _park_subagent_call(store, chat_id, "sub_mix")

        status, body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        self.assertEqual(self._subscription(sub_id)["status"],
                         watch_support.STATUS_CANCELLED)
        self.assertEqual(store.get_subagent_run(run["id"])["status"],
                         "cancelled")
        messages = store.list_messages(chat_id)
        results = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(sorted(m.get("tool_call_id") for m in results),
                         ["sub_mix", "watch_mix"])
        self.assertFalse(body["watchPending"])

    def test_cancel_watch_unknown_chat_is_404(self):
        status, body = _request(
            self.base + "/api/chats/nope/cancel-watch", "POST", {})
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_cancel_watch_without_pending_watch_is_409(self):
        chat_id = self._make_chat()
        status, body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        self.assertEqual(status, 409)
        self.assertIn("error", body)

    def test_cancel_watch_works_without_subscription_rows(self):
        # The escape hatch must work even for orphans whose
        # subscription rows were lost: the dangling call in the
        # history is the authoritative predicate.
        chat_id = self._make_chat()
        call_id = self._park_watch_call(chat_id)
        status, body = _request(
            self.base + "/api/chats/%s/cancel-watch" % chat_id, "POST", {})
        self.assertEqual(status, 200)
        messages = paths.get_chat_store().list_messages(chat_id)
        self.assertEqual(messages[-1]["role"], "tool")
        self.assertEqual(messages[-1].get("tool_call_id"), call_id)
        self.assertFalse(body["watchPending"])

    # -- chat-level stop -------------------------------------------------------

    def test_stop_sets_chat_level_flag_and_get_chat_exposes_it(self):
        # A chat with nothing to stop (no turn, no watch, no flag) is
        # NOT stoppable: 409, and no flag is set (a bare Stop must not
        # latch the flag on an idle chat).
        chat_id = self._make_chat()
        status, body = _request(self.base + "/api/chats/%s/stop" % chat_id,
                                "POST", {})
        self.assertEqual(status, 409)
        self.assertIn("error", body)
        self.assertFalse(
            chat_api.turn_manager_module.manager.is_stop_set(chat_id))
        # The chat is parked on a watch: stoppable in the gap between
        # resume turns — 200 and the flag is set.
        self._park_watch_call(chat_id)
        status, body = _request(self.base + "/api/chats/%s/stop" % chat_id,
                                "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["stopping"])
        status, body = _request(self.base + "/api/chats/" + chat_id)
        self.assertTrue(body["stopFlagged"])
        # A repeat stop is a no-op success, not a 409.
        status, _ = _request(self.base + "/api/chats/%s/stop" % chat_id,
                             "POST", {})
        self.assertEqual(status, 200)

    def test_stop_in_the_gap_between_resume_turns_is_200(self):
        # The chat is parked on a watch (no turn running): stop must
        # still succeed — the flag suppresses the next resume turn.
        chat_id = self._make_chat()
        self._park_watch_call(chat_id)
        status, body = _request(self.base + "/api/chats/%s/stop" % chat_id,
                                "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(body["stopping"])
        self.assertTrue(
            chat_api.turn_manager_module.manager.is_stop_set(chat_id))

    def test_user_message_clears_the_stop_flag(self):
        self._fake_turn("pong")
        chat_id = self._make_chat()
        turn_manager = chat_api.turn_manager_module.manager
        turn_manager.set_stop(chat_id)
        self.assertTrue(turn_manager.is_stop_set(chat_id))
        status, _ = _request(self.base + "/api/chats/%s/messages" % chat_id,
                             "POST", {"text": "ping"})
        self.assertEqual(status, 202)
        self.assertTrue(self._wait_turn(chat_id))
        # The user has spoken: the flag is cleared.
        self.assertFalse(turn_manager.is_stop_set(chat_id))

    def test_user_message_while_watch_pending_enqueues(self):
        # A parked chat accepts sends: the message takes the busy
        # path (enqueue, 202) — never wedged between the watch call
        # and its result — and the dispatcher defers the drain while
        # the call dangles.
        chat_id = self._make_chat()
        self._park_watch_call(chat_id)
        turn_manager = chat_api.turn_manager_module.manager
        turn_manager.set_stop(chat_id)
        status, body = _request(self.base + "/api/chats/%s/messages" % chat_id,
                                "POST", {"text": "ping"})
        # The enqueue path's status is 202 (same as a busy send).
        self.assertEqual(status, 202)
        self.assertFalse(
            turn_manager.is_running(chat_id))
        queued = paths.get_chat_store().list_queued(chat_id)
        self.assertEqual([item["text"] for item in queued], ["ping"])
        # A queued message is not an action on a running turn: the
        # stop flag survives the enqueue and clears at dispatch time.
        self.assertTrue(turn_manager.is_stop_set(chat_id))

    # -- eager subscription cleanup on deletion --------------------------------

    def test_delete_chat_cancels_pending_subscriptions(self):
        chat_id = self._make_chat()
        sub_id = self._subscribe(chat_id)
        status, _ = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 200)
        # The subscription was cancelled before the chat row went away.
        self.assertEqual(self._subscription(sub_id)["status"],
                         watch_support.STATUS_CANCELLED)

    def test_delete_chat_clears_the_stop_flag(self):
        chat_id = self._make_chat()
        turn_manager = chat_api.turn_manager_module.manager
        turn_manager.set_stop(chat_id)
        status, _ = _request(self.base + "/api/chats/" + chat_id, "DELETE")
        self.assertEqual(status, 200)
        # The flag row is gone with the chat (no orphan row).
        with paths.get_chat_store()._catalogue() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT * FROM chat_stop_flags WHERE chat_id = ?",
                (chat_id,)).fetchall()
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
