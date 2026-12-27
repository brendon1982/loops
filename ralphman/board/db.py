#!/usr/bin/env python3
"""Connection, migration, position, and history helpers for BoardStore.

The shared plumbing every other board mixin relies on: the board
connection factory, the migration entry points, the midpoint position
scheme, and the ``card_history`` append helpers.
"""

from __future__ import annotations

import os
import sqlite3
import time

from shared.clock import Clock, RealClock

try:
    from ralphman.migrations import board_migrations
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # ``board_migrations`` lives in the migrations package, not directly on
    # sys.path, so import the package (which aliases the schema modules
    # under their bare names) and pull the module out of it.
    import migrations
    board_migrations = migrations.board_migrations

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

from ._common import COLUMNS, FEATURE_STATUSES


class DbMixin:
    """Connection, migration, position, and history helpers."""

    def _board(self):
        """Context manager yielding a board connection, always closed.

        Delegates to :func:`tools.sqlite_conn.connection`, the shared
        factory: WAL + synchronous=NORMAL (the scheduler writes on every
        card lifecycle event and the API reads on every request, so both
        paths benefit), commit on success, rollback on exception, always
        close (otherwise the handle stays open until garbage collection
        and triggers ``ResourceWarning: unclosed database``).

        ``self.journal_mode`` is the test-only override (default None =
        WAL, unchanged); see :meth:`BoardStore.__init__`.
        """
        return sqlite_conn.connection(self.board_path,
                                      journal_mode=self.journal_mode)

    def _migrate_board(self) -> None:
        """Bring the board database up to date via migrations."""
        conn = board_migrations.migrations.connect(
            self.board_path, journal_mode=self.journal_mode)
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def _migrate_goal_db(self, path: str) -> None:
        """Bring a goal database up to date via migrations."""
        conn = board_migrations.migrations.connect(
            path, journal_mode=self.journal_mode)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()

    @staticmethod
    def _validate_column(column: str) -> str:
        if column not in COLUMNS:
            raise ValueError(
                "Invalid column: %r (allowed: %s)"
                % (column, ", ".join(COLUMNS)))
        return column

    @staticmethod
    def _validate_feature_status(status: str) -> str:
        if status in FEATURE_STATUSES:
            return status
        # Legacy statuses (see LEGACY_FEATURE_STATUSES) are never a
        # valid write target: the startup stranded-status remap is the
        # only sanctioned path, and it writes the replacement status
        # directly (see BoardStore._rewrite_feature_status).
        raise ValueError(
            "Invalid feature status: %r (allowed: %s)"
            % (status, ", ".join(FEATURE_STATUSES)))

    def _next_position(self, column: str) -> float:
        """Return a position after the last card in ``column``."""
        with self._board() as conn:
            row = conn.execute(
                "SELECT MAX(position) FROM cards WHERE column = ?",
                (column,),
            ).fetchone()
        return (row[0] or 0.0) + 1.0

    def _position_at(self, column, position: float) -> float:
        """Return the position for inserting at ``position``.

        When ``column`` is given, the position is the midpoint between
        the card currently at that position and its predecessor (or the
        column's last position when the slot is past the end). When
        ``column`` is None (reorder within the current column), the
        position is used as-is.
        """
        position = float(position)
        if column is None:
            return position
        with self._board() as conn:
            row = conn.execute(
                "SELECT position FROM cards WHERE column = ? AND position >= ? "
                "ORDER BY position ASC LIMIT 1",
                (column, position),
            ).fetchone()
        if row is None:
            return self._next_position(column)
        at = row[0]
        if at <= position:
            # No card sits exactly at the requested slot; append after it.
            return at + 1.0
        with self._board() as conn:
            prev = conn.execute(
                "SELECT position FROM cards WHERE column = ? AND position < ? "
                "ORDER BY position DESC LIMIT 1",
                (column, position),
            ).fetchone()
        if prev is None:
            return position / 2.0
        return (prev[0] + at) / 2.0

    def _record_history(self, conn: sqlite3.Connection, card_id: str,
                        from_column, to_column: str, reason: str,
                        exit_status=None, error=None, when: float = None):
        """Append one card_history row inside the caller's transaction."""
        conn.execute(
            "INSERT INTO card_history (card_id, from_column, to_column, "
            "reason, exit_status, error, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (card_id, from_column, to_column, reason, exit_status, error,
             when if when is not None else time.time()),
        )

    def _record_feature_history(self, conn: sqlite3.Connection,
                                feature_id: str, from_status, to_status: str,
                                reason: str, when: float = None,
                                detail: str = None):
        """Append one feature history row to card_history.

        Feature rows reuse the card-keyed ``card_history`` table with
        the feature id as ``card_id``: ``from_column``/``to_column``
        hold the feature status, ``reason`` names the event (see
        ``FEATURE_REASONS``). ``detail`` is an optional JSON object for
        per-row extras (the ``worktree_created`` rows carry the branch
        and worktree path); other row kinds pass nothing (NULL).
        The table is append-only and survives deletion by design.
        """
        conn.execute(
            "INSERT INTO card_history (card_id, from_column, to_column, "
            "reason, exit_status, error, created, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (feature_id, from_status, to_status, reason, None, None,
             when if when is not None else time.time(), detail),
        )

    def cancel_pending_for_chat(self, chat_id: str) -> int:
        """Mark every pending watch subscription for ``chat_id`` cancelled.

        The eager cleanup path of chat deletion: the chat is
        about to be deleted, so its pending subscriptions must never
        fire (an orphaned pending subscription would be re-evaluated on
        every sweep and dropped at fire time). Returns the number of
        rows cancelled. Best-effort: a broken write returns 0.
        """
        try:
            from tools.feature_board import watch_support
        except ImportError:  # running with ralphman/ itself on sys.path
            import sys as _sys
            _sys.path.insert(0, os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))))
            from tools.feature_board import watch_support
        return watch_support.cancel_pending_for_chat(self, chat_id)

    #: Default clock for the file-removal retry backoff. ``BoardStore``
    #: may override ``self._clock`` (test seam); the class attribute
    #: keeps the mixin usable standalone.
    _clock: Clock = RealClock()

    def _remove_file(self, path: str, attempts: int = 20,
                     delay: float = 0.05) -> None:
        """Remove a file, retrying briefly while it is still locked.

        On Windows the OS may take a moment to release a file handle, so
        a single ``os.remove`` can fail with a spurious "used by another
        process" error. Retrying for a short while makes deletion robust
        without changing behaviour on other platforms. The backoff goes
        through ``self._clock``.
        """
        last_error: OSError = None
        for _attempt in range(attempts):
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except OSError as exc:
                last_error = exc
                self._clock.sleep(delay)
        raise last_error
