"""Unit tests for the full-text search board tool (tools/board_search.py).

Covers matching on card and goal text, FTS5 rank ordering, the column
filter, empty results, invalid MATCH syntax degrading to an error
string, limit truncation, dispatch through the chat registry, and
proof that the tool is chat-only (never dispatchable in the loop
registry).
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_search import (  # noqa: E402
    DEFAULT_SEARCH_LIMIT,
    MAX_SEARCH_LIMIT,
    board_search,
)
from tools.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.test_db import inspect_connect  # noqa: E402
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry_v2 import execute_tool as loop_execute_tool  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



class SearchToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/db_template.py): one pre-migrated template per class, one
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

    def write_goal(self, card, title, body):
        """Write the goal row the way board_api._write_goal_text does."""
        conn = inspect_connect(card["goal_db"])
        try:
            conn.execute(
                "INSERT OR REPLACE INTO goal (id, title, body) "
                "VALUES (1, ?, ?)", (title, body))
            conn.commit()
        finally:
            conn.close()
        self.store.refresh_card_search(card["id"])


class BoardSearchMatchTests(SearchToolTestCase):
    def test_matches_card_title(self):
        card = self.store.create_card("Alpha scheduler", feature_id=_fid(self.store))
        result = board_search(self.store, "scheduler")
        self.assertIn("1 goal(s)", result)
        self.assertIn(card["id"], result)
        self.assertIn("source=card", result)

    def test_matches_card_description(self):
        card = self.store.create_card("Alpha", description="wibbly wobble", feature_id=_fid(self.store))
        result = board_search(self.store, "wibbly")
        self.assertIn("1 goal(s)", result)
        self.assertIn(card["id"], result)

    def test_matches_goal_text(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.write_goal(card, "Alpha goal", "the deployment pipeline")
        result = board_search(self.store, "deployment")
        self.assertIn("1 goal(s)", result)
        self.assertIn("source=goal", result)

    def test_card_and_goal_match_lists_both_sources(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.write_goal(card, "Alpha", "alpha again")
        result = board_search(self.store, "alpha")
        self.assertIn("1 goal(s)", result)
        self.assertIn("source=card+goal", result)

    def test_snippet_shows_match_context(self):
        self.store.create_card(
            "Alpha", description="the quick brown fox jumps", feature_id=_fid(self.store))
        result = board_search(self.store, "fox")
        self.assertIn("[fox]", result)

    def test_phrase_query(self):
        self.store.create_card("Alpha", description="the quick brown fox", feature_id=_fid(self.store))
        self.store.create_card("Beta", description="the quick brown dog", feature_id=_fid(self.store))
        result = board_search(self.store, '"quick brown fox"')
        self.assertIn("1 goal(s)", result)
        self.assertIn("Alpha", result)

    def test_prefix_query(self):
        self.store.create_card("Alpha", description="scheduler internals", feature_id=_fid(self.store))
        result = board_search(self.store, "sched*")
        self.assertIn("1 goal(s)", result)

    def test_ranking_orders_best_match_first(self):
        # Beta mentions the term once; Alpha mentions it three times.
        self.store.create_card("Beta", description="zebra", feature_id=_fid(self.store))
        self.store.create_card(
            "Alpha", description="zebra zebra zebra", feature_id=_fid(self.store))
        result = board_search(self.store, "zebra")
        lines = [l for l in result.splitlines() if l.startswith("  - id=")]
        self.assertEqual(len(lines), 2)
        # Both cards match; the denser match ranks first.
        self.assertIn("Alpha", lines[0])
        self.assertIn("Beta", lines[1])

    def test_column_filter(self):
        a = self.store.create_card("Alpha", column="backlog", feature_id=_fid(self.store))
        b = self.store.create_card("Beta", column="todo", feature_id=_fid(self.store))
        result = board_search(self.store, "Alpha OR Beta")
        self.assertIn("2 goal(s)", result)
        result = board_search(self.store, "Alpha OR Beta", column="todo")
        self.assertIn("1 goal(s)", result)
        self.assertIn(b["id"], result)
        self.assertNotIn(a["id"], result)

    def test_empty_result(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = board_search(self.store, "nonexistentterm")
        self.assertIn("0 goal(s)", result)
        self.assertIn("(no matches)", result)

    # -- comment and pipeline sources ----------------------------------------

    def test_matches_comment_text(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "the review failed")
        result = board_search(self.store, "review")
        self.assertIn("1 goal(s)", result)
        self.assertIn(card["id"], result)
        self.assertIn("source=comment", result)
        self.assertIn("column=", result)  # comments belong to cards

    def test_comment_match_lists_source_alongside_card(self):
        card = self.store.create_card("Alpha", description="alpha card", feature_id=_fid(self.store))
        self.store.add_comment(card["id"], "user", "alpha note")
        result = board_search(self.store, "alpha")
        self.assertIn("1 goal(s)", result)
        self.assertIn("source=card+comment", result)

    def test_matches_pipeline_step_error(self):
        feature = self.store.create_feature("Flow")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        step_id = self.store.create_pipeline_step(run_id, "review", "p")
        self.store.finish_pipeline_step(run_id, step_id, "failed",
                                        error="the review exploded")
        self.store.refresh_feature_search(feature["id"])
        result = board_search(self.store, "exploded")
        self.assertIn("1 goal(s)", result)
        self.assertIn(feature["id"], result)
        self.assertIn("source=pipeline", result)
        self.assertNotIn("column=", result)  # feature-side: no column

    def test_matches_proposal_title(self):
        feature = self.store.create_feature("Flow")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        self.store.record_proposal(feature["id"], run_id,
                                   "Split the parser", "the parser grew")
        self.store.refresh_feature_search(feature["id"])
        result = board_search(self.store, "parser")
        self.assertIn("1 goal(s)", result)
        self.assertIn("source=pipeline", result)

    def test_pipeline_match_is_exempt_from_column_filter(self):
        feature = self.store.create_feature("Flow")
        run_id = self.store.create_pipeline_run(feature["id"], 1)
        step_id = self.store.create_pipeline_step(run_id, "review", "p")
        self.store.finish_pipeline_step(run_id, step_id, "failed",
                                        error="wibbly failure")
        self.store.refresh_feature_search(feature["id"])
        result = board_search(self.store, "wibbly", column="todo")
        self.assertIn("1 goal(s)", result)
        self.assertIn(feature["id"], result)

    def test_empty_query_is_error(self):
        self.assertTrue(board_search(self.store, "").startswith("error:"))
        self.assertTrue(board_search(self.store, "   ").startswith("error:"))

    def test_invalid_column_is_error(self):
        result = board_search(self.store, "alpha", column="nowhere")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid column", result)

    def test_invalid_match_syntax_is_error_string(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        # A dangling AND is invalid FTS5 syntax.
        result = board_search(self.store, "alpha AND")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid search query", result)

    def test_bad_limit_is_error(self):
        self.assertTrue(board_search(self.store, "alpha",
                                     limit=0).startswith("error:"))
        self.assertTrue(board_search(self.store, "alpha",
                                     limit="x").startswith("error:"))


class BoardSearchLimitTests(SearchToolTestCase):
    def _seed_cards(self, count):
        for i in range(count):
            self.store.create_card("Card %03d widget" % i, feature_id=_fid(self.store))

    def test_default_limit_constant_is_pinned(self):
        # Change-detector: the shipped default constant is what
        # production uses (behaviour is tested via injected limits).
        self.assertEqual(DEFAULT_SEARCH_LIMIT, 20)

    def test_explicit_limit_truncates_with_marker(self):
        self._seed_cards(5)
        result = board_search(self.store, "widget", limit=2)
        self.assertIn("2 goal(s), truncated", result)
        self.assertIn("... truncated: more matches exist (limit=2)", result)

    def test_limit_is_capped_at_maximum(self):
        self._seed_cards(5)
        result = board_search(self.store, "widget", limit=99999)
        self.assertIn("5 goal(s)", result)
        self.assertNotIn("truncated", result)

    def test_no_truncation_marker_when_under_limit(self):
        self._seed_cards(3)
        result = board_search(self.store, "widget")
        self.assertIn("3 goal(s)", result)
        self.assertNotIn("truncated", result)


class BoardSearchDispatchTests(SearchToolTestCase):
    def test_dispatchable_through_chat_registry(self):
        self.store.create_card("Alpha scheduler", feature_id=_fid(self.store))
        outcome = self.dispatch("board_search", {"query": "scheduler"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("Alpha", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "board_search")

    def test_dispatch_with_column_filter(self):
        self.store.create_card("Alpha", column="todo", feature_id=_fid(self.store))
        outcome = self.dispatch("board_search",
                                {"query": "alpha", "column": "todo"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("1 goal(s)", outcome.result)

    def test_dispatch_invalid_query_degrades_to_error(self):
        outcome = self.dispatch("board_search", {"query": "alpha AND"})
        self.assertTrue(outcome.result.startswith("error:"))

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "board_search", {"query": "alpha"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))

    def test_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("board_search", {"query": "alpha"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


class BoardSearchInjectedLimitTests(SearchToolTestCase):
    """The ``search_limit`` knob injected through ``make_execute_tool``."""

    def _seed_cards(self, count):
        for i in range(count):
            self.store.create_card("Card %03d widget" % i, feature_id=_fid(self.store))

    def test_injected_search_limit_truncates(self):
        self._seed_cards(5)
        outcome = execute_tool(
            "board_search", {"query": "widget"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, search_limit=2,
        )
        self.assertIn("2 goal(s), truncated", outcome.result)
        self.assertIn("... truncated: more matches exist (limit=2)",
                      outcome.result)

    def test_without_injection_the_default_is_used(self):
        self._seed_cards(5)
        outcome = execute_tool(
            "board_search", {"query": "widget"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path,
        )
        self.assertIn("5 goal(s)", outcome.result)
        self.assertNotIn("truncated", outcome.result)

    def test_injected_default_above_maximum_is_clamped(self):
        # The clamp is observable in the header's effective limit even
        # with a handful of rows; seeding MAX_SEARCH_LIMIT+10 cards
        # would create 100+ goal databases and take seconds.
        self._seed_cards(6)
        outcome = execute_tool(
            "board_search", {"query": "widget"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, search_limit=99999,
        )
        self.assertIn("6 goal(s)", outcome.result)
        self.assertIn("limit=%d)" % MAX_SEARCH_LIMIT, outcome.result)
        self.assertNotIn("truncated", outcome.result)

    def test_explicit_limit_still_overrides_injected_default(self):
        self._seed_cards(5)
        outcome = execute_tool(
            "board_search", {"query": "widget", "limit": 3},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, search_limit=2,
        )
        self.assertIn("3 goal(s), truncated", outcome.result)

    def test_default_limit_keyword_on_the_tool_function(self):
        self._seed_cards(5)
        result = board_search(self.store, "widget", default_limit=2)
        self.assertIn("2 goal(s), truncated", result)
        self.assertIn("... truncated: more matches exist (limit=2)",
                      result)


if __name__ == "__main__":
    unittest.main()
