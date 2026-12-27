"""Unit tests for the insight board tools (tools/board_insight.py).

Covers per-goal vs board-wide history, deleted-goal history readability,
event filtering (iteration/kind/after/limit), stats correctness against
a seeded fixture board (including the empty-board case), and read-only
enforcement (no writes occur).
"""

import json
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_insight import (  # noqa: E402
    board_history,
    board_stats,
    goal_events,
)
from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402
from tools.support.test_db import inspect_connect  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



def insert_event(goal_db, iteration, kind, step, payload, created):
    """Seed one row into a goal database's events table."""
    conn = inspect_connect(goal_db)
    try:
        conn.execute(
            "INSERT INTO events (iteration, kind, step, payload, created) "
            "VALUES (?, ?, ?, ?, ?)",
            (iteration, kind, step, payload, created))
        conn.commit()
    finally:
        conn.close()


def insert_iteration(goal_db, number, status="done"):
    """Seed one row into a goal database's iterations table."""
    conn = inspect_connect(goal_db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO iterations (number, status) "
            "VALUES (?, ?)", (number, status))
        conn.commit()
    finally:
        conn.close()


class InsightToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/support/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def dispatch(self, name, arguments, execute=None):
        return (execute or execute_tool)(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
        )

    def snapshot(self, path):
        """A byte-level snapshot of a database file (for read-only checks)."""
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()


class BoardHistoryTests(InsightToolTestCase):
    def test_per_goal_history_oldest_first(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="user")
        self.store.move_card(goal["id"], "wip", reason="scheduler")
        result = board_history(self.store, goal_id=goal["id"])
        self.assertIn("oldest first", result)
        self.assertIn("Alpha", result)
        # create -> todo -> wip, in order.
        self.assertLess(result.index("(new) -> backlog"),
                        result.index("backlog -> todo"))
        self.assertLess(result.index("backlog -> todo"),
                        result.index("todo -> wip"))
        self.assertIn("reason=create", result)
        self.assertIn("reason=user", result)
        self.assertIn("reason=scheduler", result)

    def test_per_goal_unknown_goal_has_no_history(self):
        result = board_history(self.store, goal_id="deadbeef")
        self.assertIn("(no history)", result)

    def test_board_wide_history_newest_first(self):
        first = self.store.create_card("First", feature_id=_fid(self.store))
        self.store.create_card("Second", feature_id=_fid(self.store))
        self.store.move_card(first["id"], "todo", reason="user")
        result = board_history(self.store)
        self.assertIn("newest first", result)
        # The newest row is the move of "First"; the create of "Second"
        # is older.
        self.assertLess(result.index("First"), result.index("Second"))
        self.assertIn("First", result)

    def test_board_wide_paging(self):
        # 4 rows total: the goal's feature ``create`` row (features
        # reuse the card_history table) plus the goal's create and two
        # moves.
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="user")
        self.store.move_card(goal["id"], "wip", reason="user")
        page1 = board_history(self.store, limit=2, offset=0)
        page2 = board_history(self.store, limit=2, offset=2)
        self.assertIn("4 row(s)", page1)
        self.assertIn("2 more row(s) not shown", page1)
        self.assertIn("(new) -> backlog", page2)  # the goal's create row.
        self.assertIn("(goal deleted)", page2)  # the feature's create row.

    def test_deleted_goal_history_still_readable(self):
        goal = self.store.create_card("Doomed", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="user")
        self.store.delete_card(goal["id"])
        result = board_history(self.store, goal_id=goal["id"])
        self.assertIn(goal["id"], result)
        self.assertIn("(goal deleted)", result)
        self.assertIn("backlog -> todo", result)
        # Board-wide mode also shows the deleted goal's rows.
        result = board_history(self.store)
        self.assertIn("(goal deleted)", result)

    def test_bad_limit_and_offset_are_errors(self):
        self.assertTrue(board_history(self.store, limit=-1).startswith("error:"))
        self.assertTrue(board_history(self.store, offset="x").startswith("error:"))

    def test_limit_is_bounded(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        for _ in range(5):
            self.store.move_card(goal["id"], "todo", reason="user")
        result = board_history(self.store, goal_id=goal["id"], limit=9999)
        # Clamped to MAX_HISTORY_LIMIT (200); all 6 rows fit anyway.
        self.assertIn("6 row(s)", result)


class GoalEventsTests(InsightToolTestCase):
    def setUp(self):
        super().setUp()
        self.goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        now = time.time()
        insert_event(self.goal["goal_db"], 1, "iteration_start", None,
                     json.dumps({"n": 1}), now)
        insert_event(self.goal["goal_db"], 1, "tool_call", 2,
                     json.dumps({"tool": "run_command"}), now + 1)
        insert_event(self.goal["goal_db"], 2, "iteration_start", None,
                     "not json {", now + 2)
        insert_event(self.goal["goal_db"], 2, "iteration_finish", None,
                     json.dumps({"status": "done"}), now + 3)

    def test_all_events_in_seq_order(self):
        result = goal_events(self.store, goal_id=self.goal["id"])
        self.assertIn("4 matching", result)
        self.assertLess(result.index("seq=1"), result.index("seq=2"))
        self.assertLess(result.index("seq=3"), result.index("seq=4"))
        self.assertIn("kind=iteration_start", result)
        self.assertIn("kind=tool_call", result)

    def test_payload_json_parsed_and_raw_fallback(self):
        result = goal_events(self.store, goal_id=self.goal["id"])
        # Valid JSON payloads are re-rendered compactly.
        self.assertIn('"tool":"run_command"', result)
        # Invalid JSON payloads fall back to raw text.
        self.assertIn("not json {", result)

    def test_iteration_filter(self):
        result = goal_events(self.store, goal_id=self.goal["id"],
                             iteration=2)
        self.assertIn("2 matching", result)
        self.assertNotIn("seq=1", result)
        self.assertIn("seq=4", result)

    def test_kind_filter(self):
        result = goal_events(self.store, goal_id=self.goal["id"],
                             kind="iteration_start")
        self.assertIn("2 matching", result)
        self.assertNotIn("tool_call", result)

    def test_after_filter(self):
        result = goal_events(self.store, goal_id=self.goal["id"], after=2)
        self.assertIn("2 matching", result)
        self.assertNotIn("seq=1", result)
        self.assertNotIn("seq=2", result)
        self.assertIn("seq=3", result)

    def test_limit_truncates_with_marker(self):
        result = goal_events(self.store, goal_id=self.goal["id"], limit=2)
        self.assertIn("showing 2", result)
        self.assertIn("2 more event(s) not shown", result)

    def test_combined_filters(self):
        result = goal_events(self.store, goal_id=self.goal["id"],
                             iteration=1, kind="tool_call")
        self.assertIn("1 matching", result)
        self.assertIn("seq=2", result)

    def test_missing_goal_id_is_error(self):
        self.assertTrue(goal_events(self.store, goal_id="").startswith("error:"))

    def test_unknown_goal_is_error(self):
        result = goal_events(self.store, goal_id="deadbeef")
        self.assertTrue(result.startswith("error:"))

    def test_missing_goal_db_is_error(self):
        os.remove(self.goal["goal_db"])
        result = goal_events(self.store, goal_id=self.goal["id"])
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no goal database", result)

    def test_empty_event_stream(self):
        result = goal_events(self.store, goal_id=self.goal["id"],
                             kind="nothing")
        self.assertIn("(no events)", result)

    def test_tail_returns_newest_events(self):
        result = goal_events(self.store, goal_id=self.goal["id"],
                             tail=True, limit=2)
        # Newest two events (seq=3, seq=4), rendered oldest-first.
        self.assertIn("4 matching", result)
        self.assertIn("seq=3", result)
        self.assertIn("seq=4", result)
        self.assertNotIn("seq=1", result)
        self.assertNotIn("seq=2", result)
        self.assertLess(result.index("seq=3"), result.index("seq=4"))
        # Trailer points at the older events that were cut off.
        self.assertIn("2 older event(s) not shown", result)

    def test_tail_combines_with_kind_filter(self):
        # The fixture has iteration_start at seq 1 and 3; tail picks
        # the newest match (seq=3).
        result = goal_events(self.store, goal_id=self.goal["id"],
                             tail=True, kind="iteration_start", limit=1)
        self.assertIn("2 matching", result)
        self.assertIn("seq=3", result)
        self.assertNotIn("seq=1", result)

    def test_tail_with_after_is_error(self):
        result = goal_events(self.store, goal_id=self.goal["id"],
                             tail=True, after=2)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("tail", result)
        self.assertIn("after", result)

    def test_default_ordering_unchanged(self):
        # Without tail, limit still selects the OLDEST events.
        result = goal_events(self.store, goal_id=self.goal["id"], limit=2)
        self.assertIn("showing 2", result)
        self.assertIn("seq=1", result)
        self.assertIn("seq=2", result)
        self.assertNotIn("seq=3", result)
        self.assertNotIn("seq=4", result)


class BoardStatsTests(InsightToolTestCase):
    def test_empty_board(self):
        result = board_stats(self.store)
        self.assertIn("board stats (0 goal(s))", result)
        for column in ("backlog", "todo", "wip", "done", "failed"):
            self.assertIn("%s: 0" % column, result)
        self.assertIn("finished goals: 0", result)
        self.assertIn("iterations per done goal: n/a", result)
        self.assertIn("oldest backlog item: n/a", result)

    def test_seeded_fixture_board(self):
        now = time.time()
        # backlog: one old goal.
        old = self.store.create_card("Old backlog", feature_id=_fid(self.store))
        conn = inspect_connect(self.board_path)
        conn.execute("UPDATE cards SET created = ? WHERE id = ?",
                     (now - 10 * 86400.0, old["id"]))
        conn.commit()
        conn.close()
        # done: two goals with 2 and 4 iterations.
        done1 = self.store.create_card("Done one", column="done", feature_id=_fid(self.store))
        done2 = self.store.create_card("Done two", column="done", feature_id=_fid(self.store))
        insert_iteration(done1["goal_db"], 1)
        insert_iteration(done1["goal_db"], 2)
        insert_iteration(done2["goal_db"], 1)
        insert_iteration(done2["goal_db"], 2)
        insert_iteration(done2["goal_db"], 3)
        insert_iteration(done2["goal_db"], 4)
        # failed: one goal.
        failed = self.store.create_card("Failed one", column="failed", feature_id=_fid(self.store))
        # wip: one started goal.
        wip = self.store.create_card("Wip one", column="wip", feature_id=_fid(self.store))
        conn = inspect_connect(self.board_path)
        conn.execute("UPDATE cards SET started_at = ? WHERE id = ?",
                     (now - 3600.0, wip["id"]))
        conn.execute("UPDATE cards SET finished_at = ? WHERE id = ?",
                     (now - 1800.0, failed["id"]))
        conn.commit()
        conn.close()

        result = board_stats(self.store)
        self.assertIn("board stats (5 goal(s))", result)
        self.assertIn("backlog: 1", result)
        self.assertIn("wip: 1", result)
        self.assertIn("done: 2", result)
        self.assertIn("failed: 1", result)
        # 2 done / 3 finished = 66.7%; 1 failed / 3 = 33.3%.
        self.assertIn("completion rate: 66.7%", result)
        self.assertIn("failure rate: 33.3%", result)
        # Iterations per done goal: [2, 4] -> median 3.0, mean 3.0.
        self.assertIn("median=3.0 mean=3.0 (n=2)", result)
        # Oldest backlog item is ~10 days old.
        self.assertIn("Old backlog", result)
        self.assertIn("age=10.0 days", result)
        # All-time started/finished counts.
        self.assertIn("goals started (all time): 1", result)
        self.assertIn("goals finished (all time): 1", result)

    def test_since_days_window(self):
        now = time.time()
        wip = self.store.create_card("Wip one", column="wip", feature_id=_fid(self.store))
        failed = self.store.create_card("Failed one", column="failed", feature_id=_fid(self.store))
        conn = inspect_connect(self.board_path)
        conn.execute("UPDATE cards SET started_at = ? WHERE id = ?",
                     (now - 3600.0, wip["id"]))  # 1 hour ago: in window.
        conn.execute("UPDATE cards SET started_at = ? WHERE id = ?",
                     (now - 10 * 86400.0, failed["id"]))  # 10 days: out.
        conn.execute("UPDATE cards SET finished_at = ? WHERE id = ?",
                     (now - 1800.0, failed["id"]))  # 30 min ago: in window.
        conn.commit()
        conn.close()

        result = board_stats(self.store, since_days=7)
        self.assertIn("goals started in last 7 day(s): 1", result)
        self.assertIn("goals finished in last 7 day(s): 1", result)

    def test_bad_since_days_is_error(self):
        self.assertTrue(board_stats(self.store, since_days=0).startswith("error:"))
        self.assertTrue(board_stats(self.store, since_days="x").startswith("error:"))


class ReadOnlyEnforcementTests(InsightToolTestCase):
    """The insight tools must never mutate any database."""

    def test_no_writes_to_board_or_goal_databases(self):
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.move_card(goal["id"], "todo", reason="user")
        insert_event(goal["goal_db"], 1, "iteration_start", None, "{}",
                     time.time())
        insert_iteration(goal["goal_db"], 1)

        before_board = self.snapshot(self.board_path)
        before_goal = self.snapshot(goal["goal_db"])

        board_history(self.store)
        board_history(self.store, goal_id=goal["id"])
        goal_events(self.store, goal_id=goal["id"])
        board_stats(self.store)
        board_stats(self.store, since_days=7)

        self.assertEqual(before_board, self.snapshot(self.board_path))
        self.assertEqual(before_goal, self.snapshot(goal["goal_db"]))

    def test_wal_sidecars_untouched(self):
        """No -wal/-shm churn either: the connections are read-only."""
        goal = self.store.create_card("Alpha", feature_id=_fid(self.store))
        board_history(self.store, goal_id=goal["id"])
        goal_events(self.store, goal_id=goal["id"])
        board_stats(self.store)
        for suffix in ("-wal", "-shm"):
            self.assertFalse(
                os.path.isfile(self.board_path + suffix),
                "board db %s sidecar was created" % suffix)


class RegistryDispatchTests(InsightToolTestCase):
    """The three tools are dispatchable through execute_tool()."""

    def test_all_three_dispatch_through_chat_registry(self):
        goal = self.store.create_card("Dispatched", feature_id=_fid(self.store))
        for name, arguments in (
            ("board_history", {}),
            ("board_history", {"goal_id": goal["id"]}),
            ("goal_events", {"goal_id": goal["id"]}),
            ("board_stats", {}),
        ):
            outcome = self.dispatch(name, arguments)
            self.assertFalse(outcome.result.startswith("error:"), name)
            self.assertEqual(outcome.metadata["tool"], name)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        for name, arguments in (
            ("board_history", {}),
            ("goal_events", {"goal_id": "x"}),
            ("board_stats", {}),
        ):
            outcome = execute_tool(
                name, arguments,
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                board_path=bad_path,
            )
            self.assertTrue(outcome.result.startswith("error:"), name)
            self.assertIn("cannot open board database", outcome.result)

    def test_insight_tools_not_dispatchable_in_loop_registry(self):
        for name in ("board_history", "goal_events", "board_stats"):
            outcome = self.dispatch(name, {}, execute=loop_execute_tool)
            self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
