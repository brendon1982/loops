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
* :func:`read_for_prompt` caps the text at a configurable limit
  (default :data:`PROMPT_LIMIT`, 20 000 characters) with a head+tail
  cut: the first ~40% and the last ~60% of the limit survive, joined
  by an actionable marker that tells the model how to recover the
  omitted middle (``progress_update`` mode ``read`` + ``replace`` with
  a condensed version). An empty record yields a placeholder.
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

#: The default prompt cap (characters). The engine overrides it with
#: the configured ``progressPromptLimit`` setting.
PROMPT_LIMIT = 20000

#: Fraction of the limit kept from the head of the record (the rest,
#: minus the marker, is kept from the tail).
HEAD_FRACTION = 0.4

#: How far back from a cut point the head cut may snap to a ``## ``
#: heading so a section is never sliced in half (characters).
SECTION_SNAP_WINDOW = 2000


def truncation_marker(omitted: int) -> str:
    """The actionable middle marker for a head+tail cut.

    Names the omitted character count and tells the model how to
    recover: read the full record with ``progress_update`` mode
    ``read``, then condense it with mode ``replace``.
    """
    return (
        "\n\n... [%d characters omitted — the progress record exceeds "
        "the prompt limit. Recovery: use progress_update mode \"read\" "
        "to fetch the full record, assess it, then mode \"replace\" "
        "with a condensed version before continuing work.] ...\n\n"
        % omitted
    )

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

    def __init__(self, db_path: str, journal_mode: str = None) -> None:
        self.db_path = db_path
        # ``journal_mode`` is the test-only seam (see
        # ``tools/sqlite_conn.py`` and ``ralphman/migrations/registry.py``):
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
        """The prompt-ready text: capped head+tail, placeholder when empty.

        ``limit`` (optional) is the character cap; ``None`` keeps
        :data:`PROMPT_LIMIT`. Text over the limit is cut to roughly the
        first :data:`HEAD_FRACTION` and the last ``1 - HEAD_FRACTION``
        of the limit (minus the marker), preferring a ``## `` section
        boundary for the head cut so headings are not sliced; the two
        halves are joined by :func:`truncation_marker`, which names the
        omitted character count and the recovery path. An empty record
        yields :data:`EMPTY_PLACEHOLDER`.
        """
        if limit is None:
            limit = PROMPT_LIMIT
        text = self.read()
        if not text.strip():
            return EMPTY_PLACEHOLDER
        if len(text) <= limit:
            return text
        marker = truncation_marker(len(text) - _kept_length(text, limit))
        head_budget = int(limit * HEAD_FRACTION)
        tail_budget = limit - len(marker) - head_budget
        head_end = _head_cut(text, head_budget)
        tail_start = max(head_end, len(text) - tail_budget)
        return text[:head_end] + marker + text[tail_start:]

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


def _kept_length(text: str, limit: int) -> int:
    """The character count the head+tail cut keeps (marker excluded).

    Mirrors :func:`ProgressStore.read_for_prompt`'s budget split so the
    marker can name the exact omitted count. The marker's own length is
    computed from the omitted count itself (a fixed-point iteration,
    which converges in one or two passes because the marker length
    changes only in its digits).
    """
    head_budget = int(limit * HEAD_FRACTION)
    omitted = len(text) - head_budget
    for _ in range(4):
        marker = truncation_marker(omitted)
        tail_budget = limit - len(marker) - head_budget
        head_end = _head_cut(text, head_budget)
        tail_start = max(head_end, len(text) - tail_budget)
        new_omitted = len(text) - head_end - (len(text) - tail_start)
        if new_omitted == omitted:
            break
        omitted = new_omitted
    return head_end + (len(text) - tail_start)


def _head_cut(text: str, budget: int) -> int:
    """The head cut point for ``budget`` characters, snapped to a heading.

    When the cut falls mid-section, back up to the nearest preceding
    ``## `` heading (within :data:`SECTION_SNAP_WINDOW` characters) so a
    heading is never sliced in half; when none is nearby, cut at the
    budget point.
    """
    if budget <= 0:
        return 0
    cut = min(budget, len(text))
    window_start = max(0, cut - SECTION_SNAP_WINDOW)
    heading = text.rfind("\n## ", window_start, cut)
    if heading != -1:
        return heading + 1
    return cut


def _join_sections(existing: str, section: str) -> str:
    """Blank-line-joined append, mirroring ``append_progress_section``."""
    body = existing.rstrip()
    if body:
        body += "\n\n"
    return body + section.strip() + "\n"
