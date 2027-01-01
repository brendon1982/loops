#!/usr/bin/env python3
"""Duplicate-watch rejection in the batch executor (run_batch).

A duplicate watch registration (same chat + target + condition as a
pending subscription, or an identical call earlier in the same batch)
rejects the WHOLE batch before execution: no call in the batch runs,
every call gets an ``error:`` tool result, and the turn continues so
the model can retry. Silent absorption is not an option — the
duplicate call's id would never be stored anywhere and would dangle
in the persisted history forever when the subscription fires.

Covered here:

* a batch containing one duplicate watch call: nothing executes (the
  non-watch sibling's real effect never happens), every call gets the
  rejection error result;
* a batch with two watch calls for the SAME target/condition
  (intra-batch duplicate, no pre-existing subscription): rejected
  pre-execution;
* the single-call path: a watch call that hits the contract's
  duplicate branch is answered with an ``error:`` result in the same
  turn (never parked, never dangling) and no second row is inserted;
* regression: a non-duplicate watch batch still parks, and a batch
  without watch calls never triggers the scan.

Run with:  python -m unittest ralphman.tests.chat_engine.test_duplicate_watch_rejection -v
"""

import json
import os
import pathlib
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

import ralphman.chat_engine.tool_batch as tool_batch  # noqa: E402
from db_template import BoardTemplateMixin  # noqa: E402
from tools.feature_board import watch_support  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


def _announce(call_id, name, arguments="{}"):
    """One assistant tool-call announcement."""
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": arguments}}


class DuplicateWatchRejectionTest(BoardTemplateMixin, unittest.TestCase):
    """The pre-execution duplicate-watch scan through run_batch."""

    def setUp(self):
        super().setUp()
        # A real chat store alongside the template-backed board store
        # (same throwaway per-test dir; the template migration already
        # ran, so this opens cheaply).
        from ralphman.chats import ChatStore
        self.chat_store = ChatStore(os.path.join(self.tmpdir, "chats.db"),
                                    journal_mode="OFF")
        self.chat = self.chat_store.create_chat("Dedup")

    def tearDown(self):
        self.chat_store.close()
        super().tearDown()

    # -- helpers ----------------------------------------------------------

    def subscribe(self, kind, target_id, condition=None, call_id="call-1"):
        sub_id, error = watch_support.register_subscription(
            self.store, self.chat["id"], kind, target_id, condition,
            call_id=call_id)
        self.assertIsNone(error)
        return sub_id

    def subscription_rows(self):
        with self.store._board() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT id, chat_id, target_kind, target_id, condition, "
                "status FROM watch_subscriptions ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def tool_results(self):
        return [m for m in self.chat_store.list_messages(self.chat["id"])
                if m["role"] == "tool"]

    def _run_batch(self, tool_calls):
        """Build a batch executor with real dispatch against this board."""
        board_path = self.board_path
        chat_id = self.chat["id"]
        messages = [{"role": "user", "content": "watch these"}]

        def add_message(role, content, **kwargs):
            return self.chat_store.add_message(chat_id, role, content,
                                               **kwargs)

        def tool_kwargs_fn(call_id):
            # Mirrors the production per-call kwargs the scan and the
            # dispatch resolve the board through.
            return {"board_path": board_path, "chat_id": chat_id,
                    "tool_call_id": call_id}

        run_batch = tool_batch.make_batch_executor(
            store=self.chat_store, chat_id=chat_id,
            settings={}, messages=messages,
            workspace=pathlib.Path(self.tmpdir),
            shell=["cmd", "/c"], shell_kind="cmd",
            command_timeout=30, max_output=102400,
            add_message=add_message,
            emit=lambda event_type, payload: None,
            tool_kwargs_fn=tool_kwargs_fn,
            tool_result_images=False,
            should_cancel=lambda: False,
            refresh_history=lambda: None,
            rebuild_messages=lambda history: list(history),
            state_box={"compactions": []})
        return run_batch, messages

    # -- the batch rejection -----------------------------------------------

    def test_batch_with_duplicate_watch_call_is_rejected_wholesale(self):
        # One duplicate watch call + a non-watch sibling that would
        # really run: the WHOLE batch is rejected pre-execution — the
        # sibling's error result proves it never ran, and the watch
        # call gets its rejection error too. No parking, no new rows.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.subscribe("goal", goal["id"], "done")
        note = os.path.join(self.tmpdir, "note.txt")
        tool_calls = [
            _announce("call_watch", "goal_watch",
                      json.dumps({"goal_id": goal["id"],
                                  "until": "done"})),
            _announce("call_sibling", "write_file",
                      json.dumps({"path": note, "content": "side effect"})),
        ]
        run_batch, messages = self._run_batch(tool_calls)
        outcome = run_batch(tool_calls)

        # The batch completed (nothing parked); every call got an
        # error result.
        self.assertFalse(outcome.get("parked"))
        results = self.tool_results()
        self.assertEqual([m["tool_call_id"] for m in results],
                         ["call_watch", "call_sibling"])
        for result in results:
            self.assertTrue(result["content"].startswith("error:"),
                            result["content"])
        self.assertIn("rejected before execution",
                      results[0]["content"])
        self.assertIn("subscription #1", results[0]["content"])
        # The sibling never executed: no side effect on disk.
        self.assertFalse(os.path.exists(note))
        # No new subscription row; the existing one still answers
        # the original call.
        rows = self.subscription_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "pending")

    def test_intra_batch_duplicate_is_rejected_pre_execution(self):
        # Two watch calls for the SAME target/condition in one batch,
        # with no pre-existing subscription: rejected before
        # execution — neither call registers, neither parks, and a
        # sibling call in the batch never runs.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        note = os.path.join(self.tmpdir, "note.txt")
        args = json.dumps({"goal_id": goal["id"], "until": "done"})
        tool_calls = [
            _announce("call_a", "goal_watch", args),
            _announce("call_b", "goal_watch", args),
            _announce("call_sibling", "write_file",
                      json.dumps({"path": note, "content": "side effect"})),
        ]
        run_batch, messages = self._run_batch(tool_calls)
        outcome = run_batch(tool_calls)

        self.assertFalse(outcome.get("parked"))
        results = self.tool_results()
        self.assertEqual([m["tool_call_id"] for m in results],
                         ["call_a", "call_b", "call_sibling"])
        for result in results:
            self.assertTrue(result["content"].startswith("error:"),
                            result["content"])
        self.assertIn("already appears earlier in this batch",
                      results[1]["content"])
        # Neither call inserted a row; the sibling never ran.
        self.assertEqual(self.subscription_rows(), [])
        self.assertFalse(os.path.exists(note))

    def test_non_duplicate_watch_batch_still_registers_and_parks(self):
        # Regression: a batch of watch calls with no duplicate still
        # registers and parks exactly as before (the scan is a no-op).
        feature = self.store.create_feature("Alpha")
        card = self.store.create_card("Beta", feature_id=feature["id"])
        tool_calls = [
            _announce("call_w1", "goal_watch",
                      json.dumps({"goal_id": card["id"],
                                  "until": "done"})),
            _announce("call_w2", "feature_watch",
                      json.dumps({"feature_id": feature["id"],
                                  "until": "complete"})),
        ]
        run_batch, messages = self._run_batch(tool_calls)
        outcome = run_batch(tool_calls)

        self.assertTrue(outcome.get("parked"))
        # Both subscriptions registered as pending; no tool results
        # persisted (parked calls are answered by the delivery).
        rows = self.subscription_rows()
        self.assertEqual([(r["target_kind"], r["condition"]) for r in rows],
                         [("goal", "done"), ("feature", "complete")])
        self.assertEqual(self.tool_results(), [])

    def test_batch_without_watch_calls_never_scans(self):
        # The scan keys on the watch family only: an ordinary batch
        # executes normally even with a pending subscription present.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.subscribe("goal", goal["id"], "done")
        note = os.path.join(self.tmpdir, "note.txt")
        tool_calls = [
            _announce("call_sibling", "write_file",
                      json.dumps({"path": note, "content": "ok"})),
        ]
        run_batch, messages = self._run_batch(tool_calls)
        outcome = run_batch(tool_calls)

        self.assertFalse(outcome.get("parked"))
        results = self.tool_results()
        self.assertEqual(len(results), 1)
        self.assertFalse(results[0]["content"].startswith("error:"))
        self.assertTrue(os.path.exists(note))

    def test_subagent_calls_are_never_deduplicated(self):
        # Scope boundary: dedup is watch-family only. A subagent call
        # is never checked by the scan (no duplicate concept applies
        # to spawns), so it executes and parks as usual.
        tool_calls = [
            _announce("call_sub", "subagent", '{"brief": "a"}'),
        ]
        run_batch, messages = self._run_batch(tool_calls)
        executed = []

        def fake_execute_tool(name, arguments, **kwargs):
            executed.append(name)

            class _Outcome:
                result = "spawned"
                images = None
            return _Outcome()

        original = tool_batch._execute_tool
        tool_batch._execute_tool = fake_execute_tool
        try:
            outcome = run_batch(tool_calls)
        finally:
            tool_batch._execute_tool = original
        self.assertTrue(outcome.get("parked"))
        self.assertEqual(executed, ["subagent"])


class SingleCallDuplicateAnswerTest(BoardTemplateMixin, unittest.TestCase):
    """The single-call path: a duplicate is answered in the same turn.

    The batch scan is the primary defence; the registration-time
    duplicate branch is the backstop for calls that reach execution
    anyway (a watch registered through another path). The duplicate
    must be answered with an ``error:`` result — an error result never
    parks, so the call can never dangle — and no second row may be
    inserted.
    """

    def test_duplicate_registration_is_an_error_result_in_the_same_turn(self):
        from tools.feature_board.goal_watch import goal_watch
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))

        first = goal_watch(self.store, goal_id=goal["id"], until="done",
                           chat_id="chat-1", tool_call_id="call-1")
        second = goal_watch(self.store, goal_id=goal["id"], until="done",
                            chat_id="chat-1", tool_call_id="call-2")
        self.assertFalse(first.startswith("error:"))
        self.assertIn("subscription #1 created", first)
        self.assertTrue(second.startswith("error:"))
        self.assertIn("already pending", second)
        self.assertIn("subscription #1", second)
        self.assertIn("do not register another one", second)
        # Exactly one pending row: the duplicate inserted nothing.
        with self.store._board() as conn:  # noqa: SLF001
            count = conn.execute(
                "SELECT COUNT(*) FROM watch_subscriptions"
            ).fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
