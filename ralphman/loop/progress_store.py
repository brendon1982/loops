"""The loop's progress record, stored in the card's goal database.

Goal C replaces the ``PROGRESS.md`` file with a single-row ``progress``
table in the goal DB (schema migration 5,
``ralphman/migrations/board_migrations.py``). The model updates the
record through the ``progress_update`` tool (:mod:`tools.progress_update`);
the engine writes its diagnostic notes (stuck/blocked) through
:func:`ProgressStore.append_note`.

Design
------

* The database is migrated to the current ``goal`` schema on
  construction — the same pattern as
  :class:`ralphman.loop.sinks.SqliteEventSink` — so a store can be pointed at a
  fresh path in tests as well as at a card's real goal DB.
* Every write is a read-modify-write inside one ``BEGIN IMMEDIATE``
  transaction via ``tools/sqlite_conn`` (per-write connect, WAL — the
  same discipline as the event sink), so concurrent readers (the server,
  the log exporter) never see a half-written record and two writers
  serialise on the write lock.
* :func:`read_for_prompt` mirrors the old ``ralph/context.read_text``
  behaviour: the text is capped at 20 000 characters with a truncation
  marker, and an empty record yields a placeholder.
"""

from __future__ import annotations

import sqlite3
import time

try:
    from ralphman import migrations as _migrations
    from ralphman.migrations import board_migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations
    board_migrations = migrations.board_migrations
    _migrations = migrations

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

#: The prompt cap, mirroring ``ralph/context.read_text``'s default.
PROMPT_LIMIT = 20000

#: The truncation marker, mirroring ``ralph/context.read_text``.
TRUNCATION_MARKER = "\n\n... [truncated by the loop]"

#: The placeholder shown when the record is empty.
EMPTY_PLACEHOLDER = "(progress record is empty)"

#: The single-row id of the progress record.
ROW_ID = 1


class ProgressStore:
    """The loop's progress record in a goal database.

    ``read()`` returns the current text (``""`` when unset);
    ``read_for_prompt()`` returns the prompt-ready text (capped, with a
    placeholder when empty); ``append(section)`` appends a blank-line-
    joined section (mirroring
    ``ralph/progress_notes.append_progress_section``); ``replace(text)``
    rewrites the record wholesale; ``append_note(section)`` is the
    engine's diagnostic-note entry point (same append semantics).
    """

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        conn = _migrations.connect(db_path)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()

    # -- reads ---------------------------------------------------------------

    def read(self) -> str:
        """The current progress text (``""`` when unset)."""
        conn = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            row = conn.execute(
                "SELECT text FROM progress WHERE id = ?", (ROW_ID,)
            ).fetchone()
        finally:
            conn.close()
        return str(row[0]) if row and row[0] is not None else ""

    def read_for_prompt(self) -> str:
        """The prompt-ready text: capped, with a placeholder when empty.

        Mirrors the old ``ralph/context.read_text`` behaviour: text over
        :data:`PROMPT_LIMIT` characters is cut with a truncation marker;
        an empty record yields :data:`EMPTY_PLACEHOLDER`.
        """
        text = self.read()
        if not text.strip():
            return EMPTY_PLACEHOLDER
        if len(text) > PROMPT_LIMIT:
            text = text[:PROMPT_LIMIT] + TRUNCATION_MARKER
        return text

    # -- writes ----------------------------------------------------------------

    def append(self, section: str) -> None:
        """Append ``section``, blank-line-joined with the existing text.

        Mirrors ``ralph/progress_notes.append_progress_section``: the
        existing text is right-stripped, a blank line separates it from
        the new section, and the section is right-stripped plus a
        trailing newline.
        """
        section = section.strip()
        if not section:
            return
        self._mutate(lambda text: _join_sections(text, section))

    def replace(self, text: str) -> None:
        """Rewrite the record wholesale with ``text``."""
        self._mutate(lambda _current: text)

    def append_note(self, section: str) -> None:
        """Append an engine diagnostic note (stuck/blocked).

        Same append semantics as :func:`append`; a separate method so
        the engine's write path is explicit at the call site.
        """
        self.append(section)

    def _mutate(self, transform) -> None:
        """Read-modify-write in one ``BEGIN IMMEDIATE`` transaction.

        The connection is opened per write (WAL + synchronous=NORMAL,
        set by the ``tools/sqlite_conn`` factory) and closed after the
        commit, matching the event sink's discipline. ``transform``
        receives the current text and returns the new text.
        """
        # A generous busy timeout: under contention the writers serialise
        # on the write lock and must wait it out rather than fail with
        # "database is locked" (the default 30s is for interactive use;
        # a burst of loop writes should never surface as an error).
        # The retry loop covers the residual race: SQLite's busy handler
        # does not always fire on lock upgrades inside a transaction
        # (notably the deferred table/btree read of the first SELECT),
        # so a locked BEGIN IMMEDIATE or statement is retried on a fresh
        # connection instead of escaping to the caller.
        deadline = time.monotonic() + 60.0
        while True:
            conn = None
            try:
                # The connect itself is inside the try: the factory runs
                # ``PRAGMA journal_mode=WAL``, which can fail with
                # "database is locked" while another writer holds the
                # write lock, and that error must be retried too.
                conn = sqlite_conn.connect(self.db_path, timeout=60)
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT text FROM progress WHERE id = ?", (ROW_ID,)
                ).fetchone()
                current = str(row[0]) if row and row[0] is not None else ""
                new_text = transform(current)
                if row is None:
                    conn.execute(
                        "INSERT INTO progress (id, text, updated) "
                        "VALUES (?, ?, ?)",
                        (ROW_ID, new_text, time.time()),
                    )
                else:
                    conn.execute(
                        "UPDATE progress SET text = ?, updated = ? "
                        "WHERE id = ?",
                        (new_text, time.time(), ROW_ID),
                    )
                conn.execute("COMMIT")
                break
            except sqlite3.OperationalError as exc:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:  # noqa: BLE001 - rollback is best-effort
                        pass
                if "locked" not in str(exc).lower() \
                        or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
            except BaseException:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:  # noqa: BLE001 - rollback is best-effort
                        pass
                raise
            finally:
                # Close outside the except block: a failed ROLLBACK
                # (e.g. "database is locked" on a deferred transaction)
                # must not replace the original exception.
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:  # noqa: BLE001 - close is best-effort
                        pass


def _join_sections(existing: str, section: str) -> str:
    """Blank-line-joined append, mirroring ``append_progress_section``."""
    body = existing.rstrip()
    if body:
        body += "\n\n"
    return body + section.strip() + "\n"
