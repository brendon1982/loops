"""Unit tests for the read-only SQL query board tool (tools/feature_board/board_query.py).

Covers working SELECTs on the board db and on a goal db, rejection of
write/DDL statements (INSERT/UPDATE/DELETE/DROP/ATTACH), rejection of
multiple statements, rejection of a nonexistent goal card, the row-cap
truncation marker, and proof that the connection itself is read-only
(a write attempt fails at the connection level, not just the parser).
"""

import json
import os
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.feature_board.board_query import (  # noqa: E402
    DEFAULT_QUERY_LIMIT,
    MAX_QUERY_LIMIT,
    board_query,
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



class QueryToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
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


class BoardQuerySelectTests(QueryToolTestCase):
    def test_select_on_board_db(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        self.store.create_card("Beta", feature_id=_fid(self.store))
        result = board_query(self.store, db="board",
                             sql="SELECT title FROM cards ORDER BY title")
        self.assertIn("2 row(s)", result)
        lines = result.splitlines()
        self.assertEqual(json.loads(lines[1])["title"], "Alpha")
        self.assertEqual(json.loads(lines[2])["title"], "Beta")

    def test_select_with_cte(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = board_query(
            self.store, db="board",
            sql="WITH c AS (SELECT id, title FROM cards) "
                "SELECT title FROM c")
        self.assertIn("1 row(s)", result)
        self.assertIn("Alpha", result)

    def test_select_on_goal_db(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        # Seed the goal row the way goal_create does (a fresh goal's
        # goal table is empty until the goal text is written).
        conn = inspect_connect(card["goal_db"])
        conn.execute("INSERT OR REPLACE INTO goal (id, title, body) "
                     "VALUES (1, 'Alpha', '')")
        conn.commit()
        conn.close()
        result = board_query(self.store, db="goal:%s" % card["id"],
                             sql="SELECT title FROM goal WHERE id = 1")
        self.assertIn("1 row(s)", result)
        self.assertIn("Alpha", result)

    def test_trailing_semicolon_is_fine(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = board_query(self.store, db="board",
                             sql="SELECT title FROM cards;")
        self.assertIn("1 row(s)", result)

    def test_comments_are_stripped_before_check(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = board_query(
            self.store, db="board",
            sql="-- list the cards\nSELECT title FROM cards /* ok */")
        self.assertIn("1 row(s)", result)

    def test_empty_result(self):
        result = board_query(self.store, db="board",
                             sql="SELECT id FROM cards")
        self.assertIn("0 row(s)", result)
        self.assertIn("(no rows)", result)

    def test_sql_error_is_error_string(self):
        result = board_query(self.store, db="board",
                             sql="SELECT * FROM nonexistent_table")
        self.assertTrue(result.startswith("error:"))

    def test_missing_sql_is_error(self):
        self.assertTrue(board_query(self.store, db="board",
                                    sql="").startswith("error:"))

    def test_invalid_db_is_error(self):
        self.assertTrue(board_query(self.store, db="other",
                                    sql="SELECT 1").startswith("error:"))
        self.assertTrue(board_query(self.store, db="",
                                    sql="SELECT 1").startswith("error:"))
        self.assertTrue(board_query(self.store, db="goal:",
                                    sql="SELECT 1").startswith("error:"))


class BoardQueryRejectionTests(QueryToolTestCase):
    def test_write_statements_are_rejected(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        for sql in (
            "INSERT INTO cards (id) VALUES ('x')",
            "UPDATE cards SET title = 'x'",
            "DELETE FROM cards",
            "DROP TABLE cards",
            "ATTACH DATABASE ':memory:' AS other",
            "CREATE TABLE t (x)",
            "PRAGMA journal_mode = WAL",
        ):
            with self.subTest(sql=sql):
                result = board_query(self.store, db="board", sql=sql)
                self.assertTrue(result.startswith("error:"), sql)
                self.assertIn("SELECT or WITH", result)

    def test_write_with_leading_comment_is_rejected(self):
        result = board_query(self.store, db="board",
                             sql="-- harmless comment\nDELETE FROM cards")
        self.assertTrue(result.startswith("error:"))

    def test_multiple_statements_are_rejected(self):
        for sql in (
            "SELECT 1; SELECT 2",
            "SELECT 1; DROP TABLE cards",
            "SELECT 1; SELECT 2;",
        ):
            with self.subTest(sql=sql):
                result = board_query(self.store, db="board", sql=sql)
                self.assertTrue(result.startswith("error:"), sql)
                self.assertIn("exactly one statement", result)

    def test_semicolon_inside_string_literal_does_not_split(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        result = board_query(self.store, db="board",
                             sql="SELECT 'a;b' AS s")
        self.assertIn("1 row(s)", result)
        self.assertIn("a;b", result)

    def test_nonexistent_goal_is_error(self):
        result = board_query(self.store, db="goal:deadbeef",
                             sql="SELECT 1")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no goal", result)

    def test_missing_goal_db_is_error(self):
        card = self.store.create_card("Alpha", feature_id=_fid(self.store))
        os.remove(card["goal_db"])
        result = board_query(self.store, db="goal:%s" % card["id"],
                             sql="SELECT 1")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no goal database", result)

    def test_bad_limit_is_error(self):
        self.assertTrue(board_query(self.store, db="board", sql="SELECT 1",
                                    limit=-1).startswith("error:"))
        self.assertTrue(board_query(self.store, db="board", sql="SELECT 1",
                                    limit="x").startswith("error:"))


class BoardQueryLimitTests(QueryToolTestCase):
    def _seed_cards(self, count):
        for i in range(count):
            self.store.create_card("Card %03d" % i, feature_id=_fid(self.store))

    def test_default_limit_truncates_with_marker(self):
        # Change-detector: the shipped default constant is what
        # production uses (behaviour is tested via the injected limit).
        self.assertEqual(DEFAULT_QUERY_LIMIT, 100)
        # Seed just over an injected default of 5 instead of the real
        # 100-row default (seeding 100+ cards would create 100+ goal
        # databases and take ~20s).
        self._seed_cards(6)
        outcome = execute_tool(
            "board_query", {"db": "board", "sql": "SELECT id FROM cards"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, query_limit=5,
        )
        self.assertIn("5 row(s), truncated", outcome.result)
        self.assertIn("... truncated: more rows exist (limit=5)",
                      outcome.result)
        # Exactly 5 JSON row lines between header and marker.
        self.assertEqual(len(outcome.result.splitlines()), 7)

    def test_explicit_limit_truncates_with_marker(self):
        self._seed_cards(5)
        result = board_query(self.store, db="board",
                             sql="SELECT id FROM cards", limit=2)
        self.assertIn("2 row(s), truncated", result)
        self.assertIn("... truncated: more rows exist (limit=2)", result)

    def test_limit_is_capped_at_maximum(self):
        self._seed_cards(5)
        result = board_query(self.store, db="board",
                             sql="SELECT id FROM cards", limit=99999)
        # Clamped to MAX_QUERY_LIMIT; all 5 rows fit, no truncation.
        self.assertIn("5 row(s)", result)
        self.assertNotIn("truncated", result)

    def test_no_truncation_marker_when_under_limit(self):
        self._seed_cards(3)
        result = board_query(self.store, db="board",
                             sql="SELECT id FROM cards")
        self.assertIn("3 row(s)", result)
        self.assertNotIn("truncated", result)


class BoardQueryReadOnlyTests(QueryToolTestCase):
    def test_connection_is_read_only_at_connection_level(self):
        """A write attempt fails at the connection, not just the parser.

        The statement check would reject these anyway; this test proves
        the second layer: even a statement that passes a naive parser
        cannot mutate the database because the connection is opened
        ``mode=ro``.
        """
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        before = self.snapshot(self.board_path)
        for sql in ("INSERT INTO cards (id) VALUES ('x')",
                    "UPDATE cards SET title = 'x'",
                    "DELETE FROM cards",
                    "DROP TABLE cards"):
            with self.subTest(sql=sql):
                # Bypass the tool's statement check: connect read-only
                # directly and attempt the write.
                uri = "file:%s?mode=ro" % self.board_path.replace("\\", "/")
                # Deliberately raw read-only connect: the test proves the
                # RO URI refuses writes, which only a raw connection can
                # demonstrate.
                conn = sqlite3.connect(uri, uri=True)  # nosemgrep: no-raw-sqlite-connect
                try:
                    with self.assertRaises(sqlite3.OperationalError):
                        conn.execute(sql)
                finally:
                    conn.close()
        self.assertEqual(self.snapshot(self.board_path), before)

    def test_readonly_connection_refuses_to_create_missing_database(self):
        """mode=ro without SQLITE_OPEN_CREATE never creates a database."""
        missing = os.path.join(str(self.workspace), "nope", "gone.db")
        uri = "file:%s?mode=ro" % missing.replace("\\", "/")
        with self.assertRaises(sqlite3.OperationalError):
            # Deliberately raw: the test proves mode=ro never creates a
            # missing database.
            conn = sqlite3.connect(uri, uri=True)  # nosemgrep: no-raw-sqlite-connect
            conn.close()
        self.assertFalse(os.path.exists(missing))

    def test_query_does_not_mutate_the_board_database(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        before = self.snapshot(self.board_path)
        result = board_query(self.store, db="board",
                             sql="SELECT id, title FROM cards")
        self.assertIn("1 row(s)", result)
        self.assertEqual(self.snapshot(self.board_path), before)


class BoardQueryDispatchTests(QueryToolTestCase):
    def test_dispatchable_through_chat_registry(self):
        self.store.create_card("Alpha", feature_id=_fid(self.store))
        outcome = self.dispatch("board_query", {
            "db": "board", "sql": "SELECT title FROM cards"})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("Alpha", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "board_query")

    def test_dispatch_rejects_write(self):
        outcome = self.dispatch("board_query", {
            "db": "board", "sql": "DELETE FROM cards"})
        self.assertTrue(outcome.result.startswith("error:"))

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "board_query", {"db": "board", "sql": "SELECT 1"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("board_query", {}, execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


class BoardQueryInjectedLimitTests(QueryToolTestCase):
    """The ``query_limit`` knob injected through ``make_execute_tool``."""

    def _seed_cards(self, count):
        for i in range(count):
            self.store.create_card("Card %03d" % i, feature_id=_fid(self.store))

    def test_injected_query_limit_truncates(self):
        self._seed_cards(5)
        outcome = execute_tool(
            "board_query", {"db": "board", "sql": "SELECT id FROM cards"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, query_limit=2,
        )
        self.assertIn("2 row(s), truncated", outcome.result)
        self.assertIn("... truncated: more rows exist (limit=2)",
                      outcome.result)

    def test_without_injection_the_default_is_used(self):
        self._seed_cards(5)
        outcome = execute_tool(
            "board_query", {"db": "board", "sql": "SELECT id FROM cards"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path,
        )
        self.assertIn("5 row(s)", outcome.result)
        self.assertNotIn("truncated", outcome.result)

    def test_injected_default_above_maximum_is_clamped(self):
        # The clamp is observable in the header's effective limit even
        # with a handful of rows; seeding MAX_QUERY_LIMIT+10 cards
        # would create 500+ goal databases and take ~20s.
        self._seed_cards(6)
        outcome = execute_tool(
            "board_query", {"db": "board", "sql": "SELECT id FROM cards"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, query_limit=99999,
        )
        self.assertIn("6 row(s)", outcome.result)
        self.assertIn("limit=%d)" % MAX_QUERY_LIMIT, outcome.result)
        self.assertNotIn("truncated", outcome.result)

    def test_explicit_limit_still_overrides_injected_default(self):
        self._seed_cards(5)
        outcome = execute_tool(
            "board_query",
            {"db": "board", "sql": "SELECT id FROM cards", "limit": 3},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=self.board_path, query_limit=2,
        )
        self.assertIn("3 row(s), truncated", outcome.result)

    def test_default_limit_keyword_on_the_tool_function(self):
        self._seed_cards(5)
        result = board_query(self.store, db="board",
                             sql="SELECT id FROM cards", default_limit=2)
        self.assertIn("2 row(s), truncated", result)
        self.assertIn("... truncated: more rows exist (limit=2)", result)


if __name__ == "__main__":
    unittest.main()
