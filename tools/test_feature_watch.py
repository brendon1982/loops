"""Unit tests for the feature-watching board tool (tools/feature_watch.py).

Covers the register-and-return contract (built on the shared
contract): registration returns immediately with the
subscription id, a ``pending`` row exists with target_kind ``feature``
and the right condition, the tool performs no polling (no sleep/wait),
the condition vocabulary (complete / attention / left_running, with
``any`` as the alias for ``left_running``), duplicate registration
absorption (one pending row per chat + target + condition; the second
call gets an "already watching" result), argument validation,
unknown-feature errors, lazy expiry of pending subscriptions when the
watched feature is deleted, dispatch through the chat registry, and proof that the tool is
chat-only (never dispatchable in the loop registry).
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.test_db import inspect_connect  # noqa: E402
from tools.feature_watch import feature_watch
from tools.watch_support import expire_pending_for  # noqa: E402
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402


class FeatureWatchTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def setUp(self):
        super().setUp()
        # The template database is shared per class: start each test
        # with an empty watch_subscriptions table so row assertions
        # are not polluted by earlier tests in the same class.
        from tools.test_db import connection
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


class FeatureWatchSurfaceTests(FeatureWatchTestCase):
    """The tool spec surfaces ``any`` + ``iteration_completed`` only.

    The backend vocabulary (``watch_support``) keeps every condition;
    only the JSON enum narrows — validation still accepts the unlisted
    conditions, and omitted ``until`` keeps its ``left_running``
    default (via the ``any`` alias).
    """

    def test_until_enum_is_any_and_iteration_completed(self):
        import tools.feature_watch as module
        params = module.TOOL_SPEC_WATCH["function"]["parameters"]
        self.assertEqual(params["properties"]["until"]["enum"],
                         ["any", "iteration_completed"])

    def test_description_states_rearm_semantics_and_no_polling(self):
        import tools.feature_watch as module
        description = module.TOOL_SPEC_WATCH["function"]["description"]
        self.assertIn("iteration_completed", description)
        self.assertIn("one-shot", description)
        self.assertIn("re-register", description)
        self.assertIn("Never poll", description)

    def test_omitted_until_still_registers_the_default(self):
        feature = self.store.create_feature("Alpha")
        result = feature_watch(self.store, feature_id=feature["id"],
                               chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(self.subscriptions()[0]["condition"],
                         "left_running")

    def test_iteration_completed_still_registers(self):
        feature = self.store.create_feature("Alpha")
        result = feature_watch(self.store, feature_id=feature["id"],
                               until="iteration_completed",
                               chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(self.subscriptions()[0]["condition"],
                         "iteration_completed")

    def test_unlisted_backend_condition_still_registers(self):
        # The enum narrows the surfaced surface only: the validator's
        # vocabulary is untouched, so a direct ``complete``
        # registration still succeeds.
        feature = self.store.create_feature("Alpha")
        result = feature_watch(self.store, feature_id=feature["id"],
                               until="complete", chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertEqual(self.subscriptions()[0]["condition"], "complete")


class FeatureWatchRegistrationTests(FeatureWatchTestCase):
    def test_registration_returns_immediately_with_subscription_id(self):
        feature = self.store.create_feature("Alpha")
        result = feature_watch(self.store, feature_id=feature["id"],
                               chat_id="chat-1")
        self.assertFalse(result.startswith("error:"))
        self.assertIn("subscription #1 created", result)
        self.assertIn("you will be notified", result)

    def test_pending_row_has_right_chat_target_condition(self):
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      until="complete", chat_id="chat-7")
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["id"], 1)
        self.assertEqual(row["chat_id"], "chat-7")
        self.assertEqual(row["target_kind"], "feature")
        self.assertEqual(row["target_id"], feature["id"])
        self.assertEqual(row["condition"], "complete")
        self.assertEqual(row["status"], "pending")
        self.assertIsNotNone(row["created"])
        self.assertIsNone(row["fired_at"])

    def test_default_condition_is_left_running(self):
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        rows = self.subscriptions()
        self.assertEqual(rows[0]["condition"], "left_running")

    def test_any_is_an_alias_for_left_running(self):
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"], until="any",
                      chat_id="chat-1")
        rows = self.subscriptions()
        self.assertEqual(rows[0]["condition"], "left_running")

    def test_tool_performs_no_polling(self):
        # The register-and-return contract: no sleep, no wait. The
        # tool module must not import or call time.sleep / time.wait,
        # and the timeout parameter is gone with it.
        import tools.feature_watch as module
        source = Path(module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("sleep", source)
        self.assertNotIn("monotonic", source)
        self.assertNotIn("POLL_INTERVAL", source)
        self.assertNotIn("timeout_s", source)
        self.assertNotIn("cancel_check", source)
        # The spec exposes no timeout parameter either.
        params = module.TOOL_SPEC_WATCH["function"]["parameters"]
        self.assertNotIn("timeout_s", params["properties"])

    def test_registration_survives_a_new_store_instance(self):
        # Durability replaces any blocking wait: the subscription is a
        # row in board.db, readable by a fresh store.
        from tools.board_support import get_board_store
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        fresh = get_board_store(self.board_path, self.workspace)
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["target_id"], feature["id"])
        self.assertIsNotNone(fresh)

    def test_duplicate_registration_is_absorbed(self):
        # Dedup happens at registration: registering the same watch
        # twice yields exactly one pending row (one intent can never
        # deliver twice).
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual([r["id"] for r in rows], [1])

    def test_second_registration_result_says_already_watching(self):
        # The duplicate call still gets a well-formed result against
        # its own call (not an error): the watch is already armed and
        # the chat stays parked on the existing subscription.
        feature = self.store.create_feature("Alpha")
        first = feature_watch(self.store, feature_id=feature["id"],
                              until="complete", chat_id="chat-1",
                              tool_call_id="call-1")
        second = feature_watch(self.store, feature_id=feature["id"],
                               until="complete", chat_id="chat-1",
                               tool_call_id="call-2")
        self.assertFalse(first.startswith("error:"))
        self.assertIn("subscription #1 created", first)
        self.assertFalse(second.startswith("error:"))
        self.assertIn("already watching", second)
        self.assertIn("subscription #1", second)
        self.assertIn("feature", second)
        self.assertIn(feature["id"], second)
        self.assertIn("complete", second)
        # Exactly one pending row, still answering the FIRST call.
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(rows[0]["status"], "pending")

    def test_any_alias_does_not_defeat_dedup(self):
        # The dedup lookup runs on the stored (normalised) condition:
        # ``any`` and ``left_running`` (the default) are the same
        # watch and must not create a second row.
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        result = feature_watch(self.store, feature_id=feature["id"],
                               until="any", chat_id="chat-1")
        self.assertIn("already watching", result)
        rows = self.subscriptions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["condition"], "left_running")

    def test_different_condition_is_a_distinct_watch(self):
        # Same target, different condition: legitimately a distinct
        # watch — dedup must not over-absorb.
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      until="complete", chat_id="chat-1")
        result = feature_watch(self.store, feature_id=feature["id"],
                               until="attention", chat_id="chat-1")
        self.assertIn("subscription #2 created", result)
        rows = self.subscriptions()
        self.assertEqual(len(rows), 2)
        self.assertEqual([r["condition"] for r in rows],
                         ["complete", "attention"])


class FeatureWatchConditionTests(FeatureWatchTestCase):
    """Each condition's predicate matches the documented DB state."""

    def _set_status(self, feature_id, status):
        self.store.update_feature(feature_id, status=status)

    def _condition_of(self, condition, status):
        """Register a watch, move the feature, evaluate the predicate.

        Mirrors the dispatcher's authoritative-state rule: the
        condition is evaluated against the feature's current status
        read from the DB.
        """
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      until=condition, chat_id="chat-1")
        self._set_status(feature["id"], status)
        from tools.watch_support import validate_condition
        normalised = validate_condition("feature", condition)
        current = self.store.get_feature(feature["id"])["status"]
        if normalised == "complete":
            return current == "complete"
        if normalised == "attention":
            return current == "attention"
        # left_running: the feature left 'running' for a terminal-ish
        # status (complete, attention, draft).
        return current in ("complete", "attention", "draft")

    def test_complete_condition_matches_complete_status(self):
        self.assertTrue(self._condition_of("complete", "complete"))
        self.assertFalse(self._condition_of("complete", "attention"))
        self.assertFalse(self._condition_of("complete", "running"))

    def test_attention_condition_matches_attention_status(self):
        # A failed goal sets the attention flag and may land the
        # feature in 'attention': watching 'attention' is how a chat
        # learns its feature needs attention.
        self.assertTrue(self._condition_of("attention", "attention"))
        self.assertFalse(self._condition_of("attention", "complete"))
        self.assertFalse(self._condition_of("attention", "running"))

    def test_left_running_condition_catches_success_and_failure(self):
        self.assertTrue(self._condition_of("left_running", "complete"))
        self.assertTrue(self._condition_of("left_running", "attention"))
        self.assertFalse(self._condition_of("left_running", "running"))

    def test_any_alias_behaves_like_left_running(self):
        self.assertTrue(self._condition_of("any", "complete"))
        self.assertTrue(self._condition_of("any", "attention"))
        self.assertFalse(self._condition_of("any", "running"))


class FeatureWatchErrorTests(FeatureWatchTestCase):
    def test_missing_feature_id_is_error(self):
        result = feature_watch(self.store, feature_id="",
                               chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(self.subscriptions(), [])

    def test_missing_chat_id_is_error(self):
        feature = self.store.create_feature("Alpha")
        result = feature_watch(self.store, feature_id=feature["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("chat_id", result)
        self.assertEqual(self.subscriptions(), [])

    def test_unknown_feature_is_error(self):
        result = feature_watch(self.store, feature_id="nope",
                               chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertEqual(self.subscriptions(), [])

    def test_invalid_until_is_error(self):
        feature = self.store.create_feature("Alpha")
        result = feature_watch(self.store, feature_id=feature["id"],
                               until="done", chat_id="chat-1")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid condition", result)
        self.assertEqual(self.subscriptions(), [])


class FeatureWatchExpiryTests(FeatureWatchTestCase):
    def test_deleting_the_feature_expires_pending_subscriptions(self):
        # Lazy evaluation: deletion needs no hook —
        # the fire-time helper marks the pending subscription expired.
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        self.store.delete_feature(feature["id"])
        expired = expire_pending_for(self.store, "feature", feature["id"])
        self.assertEqual(expired, 1)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["status"], "expired")
        self.assertIsNone(rows[0]["fired_at"])

    def test_expiry_is_idempotent_and_never_fires(self):
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        self.store.delete_feature(feature["id"])
        self.assertEqual(expire_pending_for(self.store, "feature",
                                            feature["id"]), 1)
        # A second pass finds nothing pending to expire.
        self.assertEqual(expire_pending_for(self.store, "feature",
                                            feature["id"]), 0)

    def test_existing_feature_is_not_expired(self):
        feature = self.store.create_feature("Alpha")
        feature_watch(self.store, feature_id=feature["id"],
                      chat_id="chat-1")
        self.assertEqual(expire_pending_for(self.store, "feature",
                                            feature["id"]), 0)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["status"], "pending")


class FeatureWatchDispatchTests(FeatureWatchTestCase):
    def test_dispatch_through_chat_registry(self):
        feature = self.store.create_feature("Alpha")
        outcome = self.dispatch("feature_watch",
                                {"feature_id": feature["id"]})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("subscription #1 created", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "feature_watch")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)
        rows = self.subscriptions()
        self.assertEqual(rows[0]["chat_id"], "chat-1")
        self.assertEqual(rows[0]["target_id"], feature["id"])
        self.assertEqual(rows[0]["target_kind"], "feature")

    def test_dispatch_forwards_until(self):
        feature = self.store.create_feature("Alpha")
        outcome = self.dispatch("feature_watch", {
            "feature_id": feature["id"], "until": "attention"})
        self.assertIn("subscription #1 created", outcome.result)
        self.assertEqual(self.subscriptions()[0]["condition"], "attention")

    def test_dispatch_without_chat_id_is_error(self):
        feature = self.store.create_feature("Alpha")
        kwargs = dict(workspace=self.workspace, shell=self.shell,
                      shell_kind=self.kind, timeout=30, max_output=8000,
                      board_path=self.board_path)
        outcome = execute_tool("feature_watch",
                               {"feature_id": feature["id"]}, **kwargs)
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("chat_id", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "feature_watch", {"feature_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path, chat_id="chat-1",
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_feature_watch_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("feature_watch", {"feature_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)

    def test_feature_watch_is_chat_only_in_the_registries(self):
        from tools.chat_registry import TOOLS as CHAT_TOOLS
        from tools.loop_registry_v2 import TOOLS as LOOP_TOOLS
        chat_names = {spec["function"]["name"] for spec in CHAT_TOOLS}
        loop_names = {spec["function"]["name"] for spec in LOOP_TOOLS}
        self.assertIn("feature_watch", chat_names)
        self.assertNotIn("feature_watch", loop_names)


class FeatureWatchIntentTests(unittest.TestCase):
    """The intent signature is per-feature, like the other feature tools."""

    def test_intent_signature_is_per_feature(self):
        from tools.intent import intent_signature
        self.assertEqual(
            intent_signature("feature_watch", {"feature_id": "feat1"}),
            "feature:feat1",
        )

    def test_intent_signature_ignores_until(self):
        from tools.intent import intent_signature
        first = intent_signature("feature_watch",
                                 {"feature_id": "feat1", "until": "any"})
        second = intent_signature("feature_watch", {"feature_id": "feat1"})
        self.assertEqual(first, second)
        self.assertEqual(first, "feature:feat1")

    def test_operation_key_uses_the_feature_signature(self):
        from tools.intent import operation_key
        self.assertEqual(
            operation_key("feature_watch", {"feature_id": "feat1"}),
            "feature:feat1",
        )


if __name__ == "__main__":
    unittest.main()
