#!/usr/bin/env python3
"""Step-up tests for the stale ``loop_config`` prompt refresh migration
(the last board migration) — extracted from
``test_board_migrations_upgrade_late.py`` when that module grew past
the repo's 500-line limit.

Run with:  python run_tests_parallel.py -k test_board_migrations_loop_config
"""

import os
import sys
import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from board_migrations_helpers import (  # noqa: F401
    BoardMigrationsTestCase,
    migrations,
    board_migrations,
    _user_version,
)

_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
for _root in (os.path.join(_TESTS_DIR, "..", ".."),
              os.path.join(_TESTS_DIR, "..")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

try:
    from ralphman.settings import settings as _loop_settings  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path
    import settings as _loop_settings  # noqa: F401


class LoopConfigPromptRefreshTests(BoardMigrationsTestCase):
    """The stale ``loop_config`` prompt refresh (the last migration).

    A row still holding a shipped default verbatim is refreshed to the
    current default; a customised row is never touched; the refresh is
    idempotent (a fresh database's seeded row is current, so a second
    pass is a no-op).
    """

    def _migrate_to(self, conn, version):
        """Apply only the schema's migrations up to ``version``."""
        schema = board_migrations.BOARD_SCHEMA
        subset = [m for m in schema.migrations if m.version <= version]
        migrations.Schema("board", subset).migrate(conn)

    def _prompt(self, conn):
        row = conn.execute(
            "SELECT prompt FROM loop_config WHERE id = 1").fetchone()
        return str(row[0]) if row else None

    def test_stale_twelve_tool_row_is_refreshed(self):
        # A database at the pre-refresh version whose row holds the
        # verbatim stale twelve-tool default steps up: the refresh
        # migration replaces the row with the current default.
        try:
            from ralphman.settings.stale_loop_prompts_generated import (
                LOOP_PROMPT_TWELVE_TOOLS_V1,
            )
        except ImportError:
            from settings.stale_loop_prompts_generated import (
                LOOP_PROMPT_TWELVE_TOOLS_V1,
            )
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            # Land at v19 with the stale text in the row (migration 8
            # creates the table empty; the seed normally fills it).
            self._migrate_to(conn, 19)
            conn.execute(
                "INSERT INTO loop_config (id, prompt, updated) "
                "VALUES (1, ?, 1.0)", (LOOP_PROMPT_TWELVE_TOOLS_V1,))
            self.assertEqual(_user_version(conn), 19)
            self.assertIn("You have twelve tools", self._prompt(conn))

            schema.migrate(conn)
            self.assertEqual(_user_version(conn), schema.latest_version)
            prompt = self._prompt(conn)
            self.assertNotIn("You have twelve tools", prompt)
            # The refreshed text is the current default, verbatim.
            current = str(_loop_settings.default_settings()
                          ["loopPrompt"]).strip()
            self.assertEqual(prompt, current)
        finally:
            conn.close()

    def test_customised_row_is_never_refreshed(self):
        # A row that is not a verbatim known-stale default is user
        # prose: the refresh migration leaves it untouched.
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            self._migrate_to(conn, 19)
            conn.execute(
                "INSERT INTO loop_config (id, prompt, updated) "
                "VALUES (1, 'My own prompt.', 1.0)")
            schema.migrate(conn)
            self.assertEqual(self._prompt(conn), "My own prompt.")
        finally:
            conn.close()

    def test_refresh_is_idempotent_on_a_fresh_database(self):
        # A fresh database lands at the latest version with the current
        # default seeded by the store; running the refresh again is a
        # no-op (the row is current, not stale).
        schema = board_migrations.BOARD_SCHEMA
        conn = self._connect()
        try:
            schema.migrate(conn)
            before = self._prompt(conn)
            # Rewind only as far as the refresh migration itself
            # (not the versions before it): the refresh is the one
            # migration re-run against an already-migrated schema.
            refresh_version = 20
            self.assertIn(refresh_version,
                          [m.version for m in schema.migrations])
            conn.execute("PRAGMA user_version = %d"
                         % (refresh_version - 1))
            schema.migrate(conn)
            self.assertEqual(self._prompt(conn), before)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
