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
* The record is round-scoped: the ``progress`` table carries
  a ``round`` column (migration 7) and each round's text lives in its
  own row. Every API method takes an optional ``round``; ``round=None``
  means "the concatenated view of all rounds, under ``## Round N``
  headers" — the compatibility contract that keeps every existing
  (no-round) caller, including the loop engine, seeing exactly the
  text it saw before the round dimension existed. The loop's record
  simply lives in round 1.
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

#: The round a no-round write lands in (the loop's record lives here).
DEFAULT_ROUND = 1


def _round_header(round_number: int) -> str:
    """The ``## Round N`` header for a round's section in the view."""
    return "## Round %d" % round_number


def _strip_round_header(text: str, round_number: int) -> str:
    """Strip a leading ``## Round N`` header (for this round) from text.

    The concatenated view renders each round under its ``## Round N``
    header; when a round's stored text already begins with that exact
    header (the coordinator appends one before the round's steps run),
    the view would otherwise show it twice. Stripping the duplicate
    keeps the view byte-identical to the pre-round-dimension blob.
    """
    header = _round_header(round_number)
    if text.startswith(header):
        return text[len(header):].lstrip("\n")
    return text


def _is_bare_round1(text: str) -> bool:
    """Whether a round-1 row renders bare in the concatenated view.

    The compatibility contract: a record that only ever used the
    no-round API (the loop's record — plain sections, no ``## Round N``
    headers of its own) must read back byte-identically, so a lone
    round-1 row with no header of its own renders without the
    ``## Round 1`` header. Once a second round exists, the view is
    explicitly multi-round and every round renders under its header.
    """
    return not text.strip().startswith(_round_header(DEFAULT_ROUND))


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
        # ``tools/sqlite_conn.py`` and ``ralphman/migrations/helpers.py``):
        # ``None`` — the production default — keeps WAL; an explicit
        # value (e.g. ``"OFF"``) is for throwaway test databases only.
        # Production call sites never pass the keyword.
        conn = _migrations.connect(db_path, journal_mode=journal_mode)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()

    # -- reads ---------------------------------------------------------------

    def read(self, round: int | None = None) -> str:
        """The current progress text (``""`` when unset).

        ``round`` (optional) scopes the read to one round's row;
        ``None`` returns the concatenated view of all rounds, each
        under a ``## Round N`` header (the compatibility contract:
        the no-round caller sees exactly the text it saw before the
        round dimension existed).
        """
        conn = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            if round is None:
                rows = conn.execute(
                    "SELECT round, text FROM progress "
                    "WHERE id = ? ORDER BY round", (ROW_ID,)
                ).fetchall()
                return _concat_rounds(rows)
            row = conn.execute(
                "SELECT text FROM progress "
                "WHERE id = ? AND round = ?", (ROW_ID, round)
            ).fetchone()
        finally:
            conn.close()
        return str(row[0]) if row and row[0] is not None else ""

    def read_for_prompt(self, limit: int | None = None,
                        round: int | None = None) -> str:
        """The prompt-ready text: capped head+tail, placeholder when empty.

        ``limit`` (optional) is the character cap; ``None`` keeps
        :data:`PROMPT_LIMIT`; ``round`` scopes the read like
        :func:`read`. Text over the limit is cut to roughly the
        first :data:`HEAD_FRACTION` and the last ``1 - HEAD_FRACTION``
        of the limit (minus the marker), preferring a ``## `` section
        boundary for the head cut so headings are not sliced; the two
        halves are joined by :func:`truncation_marker`, which names the
        omitted character count and the recovery path. An empty record
        yields :data:`EMPTY_PLACEHOLDER`.
        """
        if limit is None:
            limit = PROMPT_LIMIT
        text = self.read(round=round)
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

    def append(self, section: str, round: int | None = None) -> None:
        """Append ``section``, blank-line-joined with the existing text.

        Mirrors ``ralph/progress_notes.append_progress_section``: the
        existing text is right-stripped, a blank line separates it from
        the new section, and the section is right-stripped plus a
        trailing newline. ``round`` (optional) scopes the append to one
        round's row; ``None`` appends to the default round
        (:data:`DEFAULT_ROUND`).
        """
        section = section.strip()
        if not section:
            return
        self._mutate(lambda text: _join_sections(text, section),
                     round=round)

    def replace(self, text: str, round: int | None = None) -> None:
        """Rewrite the record wholesale with ``text``.

        ``round`` (optional) scopes the rewrite to one round's row;
        ``None`` rewrites the default round (:data:`DEFAULT_ROUND`).
        """
        self._mutate(lambda _current: text, round=round)

    def list_rounds(self) -> list:
        """The rounds that have a row, ascending ``[(round, length)]``.

        ``length`` is the stored text's character count (0 for an
        empty row) — the coordinator's condensation uses it
        to bound the stored record without materializing every
        round's full text.
        """
        conn = sqlite_conn.connect(self.db_path, mode="reader")
        try:
            rows = conn.execute(
                "SELECT round, text FROM progress "
                "WHERE id = ? ORDER BY round", (ROW_ID,)
            ).fetchall()
        finally:
            conn.close()
        return [(int(r), len(str(t or ""))) for r, t in rows]

    def delete_round(self, round_number: int) -> None:
        """Delete one round's row outright.

        The progress record is a working ledger, not an audit log —
        the pipeline runs table (``pipeline_runs`` / ``pipeline_steps``)
        is the audit trail — so the coordinator's condensation
        condensation may delete old round rows to bound the stored
        record. Deleting a round that has no row is a no-op.
        """
        self._mutate(lambda _current: None, round=round_number,
                     delete=True)

    def append_note(self, section: str) -> None:
        """Append an engine diagnostic note (stuck/blocked).

        Same append semantics as :func:`append`; a separate method so
        the engine's write path is explicit at the call site. Notes go
        to the default round (the loop's record lives in round 1).
        """
        self.append(section)

    def _mutate(self, transform, round: int | None = None,
                delete: bool = False) -> None:
        """Round-scoped read-modify-write in one ``BEGIN IMMEDIATE``.

        The connection is opened per write (WAL + synchronous=NORMAL,
        set by the ``tools/sqlite_conn`` factory) and closed after the
        commit, matching the event sink's discipline. ``transform``
        receives the target round's current text and returns the new
        text; ``round`` (optional) selects the target row, ``None``
        meaning the default round (:data:`DEFAULT_ROUND`). ``delete``
        flag removes the target row instead of writing it — the
        transform's return value is ignored and a missing row is a
        no-op (see :func:`ProgressStore.delete_round`).
        """
        target_round = DEFAULT_ROUND if round is None else round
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
                    "SELECT text FROM progress WHERE id = ? AND round = ?",
                    (ROW_ID, target_round),
                ).fetchone()
                current = str(row[0]) if row and row[0] is not None else ""
                if delete:
                    if row is not None:
                        conn.execute(
                            "DELETE FROM progress "
                            "WHERE id = ? AND round = ?",
                            (ROW_ID, target_round),
                        )
                    conn.execute("COMMIT")
                    break
                new_text = transform(current)
                if row is None:
                    conn.execute(
                        "INSERT INTO progress (id, round, text, updated) "
                        "VALUES (?, ?, ?, ?)",
                        (ROW_ID, target_round, new_text, time.time()),
                    )
                else:
                    conn.execute(
                        "UPDATE progress SET text = ?, updated = ? "
                        "WHERE id = ? AND round = ?",
                        (new_text, time.time(), ROW_ID, target_round),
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


def _concat_rounds(rows) -> str:
    """The concatenated view of ``(round, text)`` rows.

    Each round's text is rendered under a ``## Round N`` header,
    blank-line-joined in round order. A round whose stored text
    already begins with its own ``## Round N`` header has the
    duplicate stripped (see :func:`_strip_round_header`), so the view
    stays byte-identical to the pre-round-dimension blob. A single
    round-1 row with no header of its own renders bare — the exact
    text the no-round caller saw before the round dimension existed.
    """
    parts = []
    for round_number, text in rows:
        body = _strip_round_header(str(text or ""), int(round_number))
        if not body.strip():
            continue
        if len(rows) == 1 and int(round_number) == DEFAULT_ROUND \
                and _is_bare_round1(str(text or "")):
            # The lone default-round row renders bare (compatibility):
            # the stored text passes through byte-identically.
            return text
        parts.append(_round_header(int(round_number)) + "\n\n" + body)
    if not parts:
        return ""
    return "\n\n".join(parts) + "\n"


def _join_sections(existing: str, section: str) -> str:
    """Blank-line-joined append, mirroring ``append_progress_section``."""
    body = existing.rstrip()
    if body:
        body += "\n\n"
    return body + section.strip() + "\n"
