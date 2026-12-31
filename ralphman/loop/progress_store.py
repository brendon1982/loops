"""The loop's progress record, stored in the card's goal database.

Goal C replaces the ``PROGRESS.md`` file with a single-row ``progress``
table in the goal DB (schema migration 5,
``ralphman/migrations/goal_migrations.py``). The model updates the
record through the ``progress_update`` tool (:mod:`tools.feature_board.progress_update`);
diagnostic notes can be appended through
:func:`ProgressStore.append_note`.

Design
------

* The database is migrated to the current ``goal`` schema on
  construction — the same pattern as
  :class:`ralphman.loop.sinks.SqliteEventSink` — so a store can be pointed at a
  fresh path in tests as well as at a card's real goal DB.
* Every write is a read-modify-write inside one ``BEGIN IMMEDIATE``
  transaction via ``tools/support/sqlite_conn`` (per-write connect, WAL — the
  same discipline as the event sink), so concurrent readers (the server,
  the log exporter) never see a half-written record and two writers
  serialise on the write lock.
* Durability caveat: the connection factory runs
  ``synchronous=NORMAL`` (the repo-wide WAL convention — a COMMIT in
  the default journal mode costs ~8ms per write on this platform). On
  power loss the last committed transactions can be lost; the record
  is never *half*-written (that is what the transaction guarantees),
  but it can be *stale*. Accepted trade-off — the record is a
  progress log, not a ledger.
* :func:`read_for_prompt` caps the text at a configurable limit
  (default :data:`PROMPT_LIMIT`, 20 000 characters) with reactive
  condensation: an over-limit record is replaced in the prompt by an
  instruction telling the model to condense it itself (``progress_update``
  mode ``read`` + ``replace`` with a condensed version under the limit)
  before continuing work. The stored record is never truncated — only
  the prompt copy changes behaviour. An empty record yields a placeholder.
"""

from __future__ import annotations

import sqlite3

try:
    from ralphman import migrations as _migrations
    from ralphman.migrations import board_migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations
    board_migrations = migrations.board_migrations
    _migrations = migrations

from shared.clock import RealClock

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

#: The default prompt cap (characters). The engine overrides it with
#: the configured ``progressPromptLimit`` setting.
PROMPT_LIMIT = 20000

def condensation_notice(length: int, limit: int) -> str:
    """The reactive condensation instruction for an over-limit record.

    Replaces the record in the prompt copy: the stored record is never
    truncated, so the model is told the record exceeds the prompt limit
    and how to recover — read the full record with ``progress_update``
    mode ``read``, assess it, then mode ``replace`` with a condensed
    version under the limit before continuing work.
    """
    return (
        "[The progress record exceeds the prompt limit (%d characters "
        "stored, limit %d). The stored record is intact — it is not "
        "shown here in full. Recovery: use progress_update mode \"read\" "
        "to fetch the full record, assess it, then mode \"replace\" "
        "with a condensed version under the limit before continuing "
        "work.]" % (length, limit)
    )

#: The placeholder shown when the record is empty.
EMPTY_PLACEHOLDER = "(progress record is empty)"

#: The single-row id of the progress record.
ROW_ID = 1


class ProgressStore:
    """The loop's progress record in a goal database.

    ``read()`` returns the current text (``""`` when unset);
    ``read_for_prompt()`` returns the prompt-ready text (a condensation
    notice when over the limit, a placeholder when empty);
    ``append(section)`` appends a blank-line-
    joined section (mirroring
    ``ralph/progress_notes.append_progress_section``); ``replace(text)``
    rewrites the record wholesale; ``append_note(section)`` is the
    engine's diagnostic-note entry point (same append semantics).
    """

    def __init__(self, db_path: str, journal_mode: str = None,
                 clock=None) -> None:
        self.db_path = db_path
        # The timing seam (see ``_mutate``): ``clock.now()`` stamps
        # the ``updated`` column, ``clock.monotonic()`` /
        # ``clock.sleep()`` drive the busy-retry deadline loop. Tests
        # inject a fake clock; ``RealClock`` keeps production behaviour
        # byte-identical.
        self.clock = clock if clock is not None else RealClock()
        # ``journal_mode`` is the test-only seam (see
        # ``tools/support/sqlite_conn.py`` and ``ralphman/migrations/helpers.py``):
        # ``None`` — the production default — keeps WAL; an explicit
        # value (e.g. ``"OFF"``) is for throwaway test databases only.
        # Production call sites never pass the keyword.
        conn = _migrations.connect(db_path, journal_mode=journal_mode)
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

    def read_for_prompt(self, limit: int | None = None) -> str:
        """The prompt-ready text: condensation notice when over the limit.

        ``limit`` (optional) is the character cap; ``None`` keeps
        :data:`PROMPT_LIMIT`. Text over the limit is replaced by
        :func:`condensation_notice` — the prompt instructs the model to
        condense the record itself (``progress_update`` mode ``read`` +
        ``replace``) rather than showing a lossy head+tail cut. The
        stored record is never truncated. An empty record yields
        :data:`EMPTY_PLACEHOLDER`.
        """
        if limit is None:
            limit = PROMPT_LIMIT
        text = self.read()
        if not text.strip():
            return EMPTY_PLACEHOLDER
        if len(text) <= limit:
            return text
        return condensation_notice(len(text), limit)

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
        """Append an engine diagnostic note.

        Same append semantics as :func:`append`; a separate method so
        the engine's write path is explicit at the call site.
        """
        self.append(section)

    def _mutate(self, transform) -> None:
        """Read-modify-write of the record in one ``BEGIN IMMEDIATE``.

        The connection is opened per write (WAL + synchronous=NORMAL,
        set by the ``tools/support/sqlite_conn`` factory) and closed after the
        commit, matching the event sink's discipline. ``transform``
        receives the record's current text and returns the new text.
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
        deadline = self.clock.monotonic() + 60.0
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
                    "SELECT text FROM progress WHERE id = ?",
                    (ROW_ID,),
                ).fetchone()
                current = str(row[0]) if row and row[0] is not None else ""
                new_text = transform(current)
                if row is None:
                    conn.execute(
                        "INSERT INTO progress (id, text, updated) "
                        "VALUES (?, ?, ?)",
                        (ROW_ID, new_text, self.clock.now()),
                    )
                else:
                    conn.execute(
                        "UPDATE progress SET text = ?, updated = ? "
                        "WHERE id = ?",
                        (new_text, self.clock.now(), ROW_ID),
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
                        or self.clock.monotonic() >= deadline:
                    raise
                self.clock.sleep(0.01)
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
