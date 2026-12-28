"""Unit tests for the goal-watching board tool (tools/feature_board/goal_watch.py).

Covers the register-and-return contract: registration
returns immediately with the subscription id, a ``pending`` row exists
with the right chat/target/condition, the tool performs no polling (no
sleep/wait), argument validation, unknown-goal errors, lazy expiry of
pending subscriptions when the watched goal is deleted, the shared
contract's reusability for the feature kind, dispatch
through the chat registry, and proof that the tool is chat-only (never
dispatchable in the loop registry).

Duplicate registrations are rejected at registration time (one pending
row per chat + target + condition; the second call gets an ``error:``
result naming the existing subscription, answered in the same turn so
the call never dangles), while a different condition on the same target
remains a legitimately distinct watch.

The old blocking-mode tests (polling loop, timeout, cancellation) are
replaced, not extended: the blocking mode is gone.
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.support.test_db import inspect_connect  # noqa: E402
from tools.feature_board.goal_watch import goal_watch  # noqa: E402
from tools.feature_board.watch_support import (  # noqa: E402
    DUPLICATE,
    expire_pending_for,
    register_subscription,
)
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class WatchToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/support/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def setUp(self):
        super().setUp()
        # The template database is shared per class: start each test
        # with an empty watch_subscriptions table so row assertions
        # are not polluted by earlier tests in the same class.
        from tools.support.test_db import connection
        with connection(self.board_path) as conn:
            conn.execute("DELETE FROM watch_subscriptions")

    def dispatch(self, name, arguments, execute=None, **kwargs):
        return (execute or execute_tool)(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
            chat_id="chat-1",
            **kwargs,
        )

    def subscriptions(self):
        """All watch_subscriptions rows, as dicts."""
        conn = inspect_connect(self.board_path)
        try:
            rows = conn.execute(
                "SELECT id, chat_id, target_kind, target_id, condition, "
                "status, created, fired_at FROM watch_subscriptions "
                "ORDER BY id").fetchall()
            return [dict(row) for row in rows]
        finally:
            conn.close()


class GoalWatchSurfaceTests(WatchToolTestCase):
    """The tool spec surfaces ``any`` + ``iteration_completed`` only.

    The backend vocabulary (``watch_support``) keeps every condition;
    only the JSON enum narrows — validation still accepts the unlisted
    conditions, and omitted ``until`` keeps its ``any`` default.
    """

    def test_until_enum_is_any_and_iteration_completed(self):
        import tools.feature_board.goal_watch as module
        params = module.TOOL_SPEC_WATCH["function"]["parameters"]
        self.assertEqual(params["properties"]["until"]["enum"],
                         ["any", "iteration_completed"])

    def test_description_states_rearm_semantics_and_no_polling(self):
        import tools.feature_board.goal_watch as module
        description = module.TOOL_SPEC_WATCH["function"]["description"]
        self.assertIn("iteration_completed", description)
        self.assertIn("one-shot", description)
        self.assertIn("re-register", description)
        self.assertIn("Never poll", description)

    def test_omitted_until_still_registers_the_any_default(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_watch(self.store, goal_id=goal["id"],
                            chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(self.subscriptions()[0]["condition"], "any")

    def test_iteration_completed_still_registers(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_watch(self.store, goal_id=goal["id"],
                            until="iteration_completed", chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(self.subscriptions()[0]["condition"],
                         "iteration_completed")

    def test_unlisted_backend_condition_still_registers(self):
        # The enum narrows the surfaced surface only: the validator's
        # vocabulary is untouched, so a direct ``done`` registration
        # still succeeds.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_watch(self.store, goal_id=goal["id"], until="done",
                            chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(self.subscriptions()[0]["condition"], "done")


class GoalWatchRegistrationTests(WatchToolTestCase):
    def test_registration_returns_immediately_with_subscription_id(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_watch(self.store, goal_id=goal["id"],
                            chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertIn("subscription #1 created", result)
        self.assertIn("you will be notified", result)

    def test_pending_row_has_right_chat_target_condition(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], until="done",
                   chat_id="chat-7")
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["id"], 1)
        self.assertEqual(row["chat_id"], "chat-7")
        self.assertEqual(row["target_kind"], "goal")
        self.assertEqual(row["target_id"], goal["id"])
        self.assertEqual(row["condition"], "done")
        self.assertEqual(row["status"], "pending")
        self.assertIsNotNone(row["created"])
        self.assertIsNone(row["fired_at"])

    def test_default_condition_is_any(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        rows = self.subscriptions()
        self.assertEqual(rows[0]["condition"], "any")

    def test_tool_performs_no_polling(self):
        # The register-and-return contract: no sleep, no wait. The
        # tool module must not import or call time.sleep / time.wait
        # (the old polling loop is gone), and the timeout parameter is
        # gone with it.
        import tools.feature_board.goal_watch as module
        source = Path(module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("sleep", source)
        self.assertNotIn("monotonic", source)
        self.assertNotIn("POLL_INTERVAL", source)
        self.assertNotIn("timeout_s", source)
        self.assertNotIn("cancel_check", source)
        # The spec exposes no timeout parameter either.
        params = module.TOOL_SPEC_WATCH["function"]["parameters"]
        self.assertNotIn("timeout_s", params["properties"])

    def test_duplicate_registration_is_absorbed(self):
        # Dedup happens at registration: registering the same watch
        # twice yields exactly one pending row (one intent can never
        # deliver twice).
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual([r["id"] for r in rows], [1])

    def test_second_registration_result_is_an_error_naming_the_subscription(self):
        # The duplicate call is answered with an ``error:`` result in
        # the same turn (an error result never parks, so the call can
        # never dangle): the watch is already armed against the first
        # call and the chat stays parked on the existing subscription.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        first = goal_watch(self.store, goal_id=goal["id"],
                           until="done", chat_id="chat-1",
                           tool_call_id="call-1")
        second = goal_watch(self.store, goal_id=goal["id"],
                            until="done", chat_id="chat-1",
                            tool_call_id="call-2")
        self.assertFalse(first.startswith("error:"))
        self.assertIn("subscription #1 created", first)
        self.assertTrue(second.startswith("error:"))
        self.assertIn("subscription #1", second)
        self.assertIn("already", second)
        self.assertIn("do not register another one", second)
        self.assertIn("goal", second)
        self.assertIn(goal["id"], second)
        self.assertIn("done", second)
        # Exactly one pending row, still answering the FIRST call.
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(rows[0]["status"], "pending")

    def test_duplicate_alias_matches_the_normalised_condition(self):
        # The dedup lookup runs on the stored (normalised) condition:
        # ``any`` is the goal default, so an explicit ``any`` and a
        # bare registration are the same watch.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        result = goal_watch(self.store, goal_id=goal["id"], until="any",
                            chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(len(self.subscriptions()), 1)

    def test_different_condition_is_a_distinct_watch(self):
        # Same target, different condition: legitimately a distinct
        # watch — dedup must not over-absorb.
        feature = self.store.create_feature("Feature A")
        card = self.store.create_card("Alpha", feature_id=feature["id"])
        goal_watch(self.store, goal_id=card["id"], until="done",
                   chat_id="chat-1")
        goal_watch(self.store, goal_id=card["id"], until="failed",
                   chat_id="chat-1")
        rows = self.subscriptions()
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["condition"] for r in rows], ["done", "failed"])

    def test_registration_survives_a_new_store_instance(self):
        # Durability replaces the old blocking wait: the subscription
        # is a row in board.db, readable by a fresh store.
        from tools.feature_board.board_support import get_board_store
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        fresh = get_board_store(self.board_path, self.workspace)
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["target_id"], goal["id"])
        self.assertIsNotNone(fresh)


class GoalWatchErrorTests(WatchToolTestCase):
    def test_missing_goal_id_is_error(self):
        result = goal_watch(self.store, goal_id="", chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(self.subscriptions(), [])

    def test_missing_chat_id_is_error(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_watch(self.store, goal_id=goal["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("chat_id", result)
        self.assertEqual(self.subscriptions(), [])

    def test_unknown_goal_is_error(self):
        result = goal_watch(self.store, goal_id="nope", chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(self.subscriptions(), [])

    def test_invalid_until_is_error(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = goal_watch(self.store, goal_id=goal["id"], until="wip",
                            chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid condition", result)
        self.assertEqual(self.subscriptions(), [])


class GoalWatchExpiryTests(WatchToolTestCase):
    def test_deleting_the_goal_expires_pending_subscriptions(self):
        # Lazy evaluation: deletion needs no hook —
        # the fire-time helper marks the pending subscription expired.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        self.store.delete_card(goal["id"])
        expired = expire_pending_for(self.store, "goal", goal["id"])
        self.assertEqual(expired, 1)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["status"], "expired")
        self.assertIsNone(rows[0]["fired_at"])

    def test_expiry_is_idempotent_and_never_fires(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        self.store.delete_card(goal["id"])
        self.assertEqual(expire_pending_for(self.store, "goal",
                                            goal["id"]), 1)
        # A second pass finds nothing pending to expire.
        self.assertEqual(expire_pending_for(self.store, "goal",
                                            goal["id"]), 0)

    def test_existing_goal_is_not_expired(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        goal_watch(self.store, goal_id=goal["id"], chat_id="chat-1")
        self.assertEqual(expire_pending_for(self.store, "goal",
                                            goal["id"]), 0)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["status"], "pending")


class SharedContractTests(WatchToolTestCase):
    """The shared registration helper is reusable by a second tool
    (the feature kind) without changes."""

    def test_register_subscription_works_for_feature_kind(self):
        feature = self.store.create_feature("Feature A")
        sub_id, error = register_subscription(
            self.store, "chat-2", "feature", feature["id"], "complete")
        self.assertIsNone(error)
        self.assertEqual(sub_id, 1)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["target_kind"], "feature")
        self.assertEqual(rows[0]["target_id"], feature["id"])
        self.assertEqual(rows[0]["condition"], "complete")
        self.assertEqual(rows[0]["status"], "pending")

    def test_feature_default_condition_is_left_running(self):
        feature = self.store.create_feature("Feature A")
        sub_id, error = register_subscription(
            self.store, "chat-2", "feature", feature["id"])
        self.assertIsNone(error)
        self.assertEqual(self.subscriptions()[0]["condition"],
                         "left_running")

    def test_feature_condition_vocabulary_is_enforced(self):
        feature = self.store.create_feature("Feature A")
        _, error = register_subscription(
            self.store, "chat-2", "feature", feature["id"], "done")
        self.assertIsNotNone(error)
        self.assertIn("invalid condition", error)

    def test_goal_condition_vocabulary_rejects_feature_conditions(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        _, error = register_subscription(
            self.store, "chat-1", "goal", goal["id"], "complete")
        self.assertIsNotNone(error)
        self.assertIn("invalid condition", error)

    def test_unknown_target_kind_is_error(self):
        _, error = register_subscription(
            self.store, "chat-1", "card", "x", "any")
        self.assertIsNotNone(error)
        self.assertIn("unknown target kind", error)

    def test_feature_expiry_uses_the_same_helper(self):
        feature = self.store.create_feature("Feature A")
        register_subscription(self.store, "chat-2", "feature",
                              feature["id"], "complete")
        self.store.delete_feature(feature["id"])
        self.assertEqual(expire_pending_for(self.store, "feature",
                                            feature["id"]), 1)
        self.assertEqual(self.subscriptions()[0]["status"], "expired")

    def test_duplicate_registration_returns_existing_id_with_signal(self):
        # The contract's return shape for a duplicate: the existing
        # subscription id alongside the DUPLICATE marker (the tools
        # turn it into an "already watching" result).
        feature = self.store.create_feature("Feature A")
        sub_id, error = register_subscription(
            self.store, "chat-2", "feature", feature["id"], "complete",
            call_id="call-1")
        self.assertIsNone(error)
        self.assertEqual(sub_id, 1)
        dup_id, dup_error = register_subscription(
            self.store, "chat-2", "feature", feature["id"], "complete",
            call_id="call-2")
        self.assertEqual(dup_error, DUPLICATE)
        self.assertEqual(dup_id, sub_id)
        self.assertEqual(len(self.subscriptions()), 1)

    def test_duplicate_lookup_ignores_call_id(self):
        # The dedup key is chat + target + condition, not the call:
        # two different calls with the same watch intent are one
        # subscription.
        feature = self.store.create_feature("Feature A")
        register_subscription(self.store, "chat-2", "feature",
                              feature["id"], "complete", call_id="call-1")
        dup_id, dup_error = register_subscription(
            self.store, "chat-2", "feature", feature["id"], "complete",
            call_id=None)
        self.assertEqual(dup_error, DUPLICATE)
        self.assertEqual(dup_id, 1)
        self.assertEqual(len(self.subscriptions()), 1)

    def test_duplicate_is_per_chat(self):
        # A different chat watching the same target is a different
        # subscription: the dedup key includes the chat.
        feature = self.store.create_feature("Feature A")
        register_subscription(self.store, "chat-2", "feature",
                              feature["id"], "complete")
        sub_id, error = register_subscription(
            self.store, "chat-3", "feature", feature["id"], "complete")
        self.assertIsNone(error)
        self.assertEqual(sub_id, 2)
        self.assertEqual(len(self.subscriptions()), 2)

    def test_only_pending_rows_absorb_duplicates(self):
        # A fired (or otherwise non-pending) subscription does not
        # absorb a re-registration: the chat may legitimately re-arm.
        from tools.support.test_db import connection
        feature = self.store.create_feature("Feature A")
        register_subscription(self.store, "chat-2", "feature",
                              feature["id"], "complete", call_id="call-1")
        with connection(self.board_path) as conn:
            conn.execute(
                "UPDATE watch_subscriptions SET status = 'fired' "
                "WHERE id = 1")
        sub_id, error = register_subscription(
            self.store, "chat-2", "feature", feature["id"], "complete")
        self.assertIsNone(error)
        self.assertEqual(sub_id, 2)
        self.assertEqual(len(self.subscriptions()), 2)


class GoalWatchDispatchTests(WatchToolTestCase):
    def test_dispatch_through_chat_registry(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_watch", {"goal_id": goal["id"]})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("subscription #1 created", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "goal_watch")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["chat_id"], "chat-1")
        self.assertEqual(rows[0]["target_id"], goal["id"])

    def test_dispatch_forwards_until(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("goal_watch", {
            "goal_id": goal["id"], "until": "failed"})
        self.assertIn("subscription #1 created", outcome.result)
        self.assertEqual(self.subscriptions()[0]["condition"], "failed")

    def test_dispatch_without_chat_id_is_error(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        kwargs = dict(workspace=self.workspace, shell=self.shell,
                      shell_kind=self.kind, timeout=30, max_output=8000,
                      board_path=self.board_path)
        outcome = execute_tool("goal_watch", {"goal_id": goal["id"]},
                               **kwargs)
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("chat_id", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "goal_watch", {"goal_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path, chat_id="chat-1",
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_goal_watch_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("goal_watch", {"goal_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
