"""Goal-DB text/event readers for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith: the ``goal``
table writer/reader, the ``iterations`` and ``progress`` readers, and
the paged ``events`` reader over each card's goal database.
"""

from __future__ import annotations

import os
import sqlite3

import paths

from ._common import sqlite_conn

try:
    from ralphman.board import resolve_goal_db
    from ralphman.events.log_events import canonical_event_row
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from board import resolve_goal_db
    from events.log_events import canonical_event_row


def _connect_goal_db(path: str) -> sqlite3.Connection:
    # WAL + synchronous=NORMAL (set by the factory): journal_mode is
    # persistent per database file, so this is a cheap no-op once the
    # goal DB has been switched to WAL.
    return sqlite_conn.connect(path)


def _write_goal_text(goal_db: str, title: str, body: str,
                     card_id: str = None) -> None:
    """Write the goal row: ``title`` -> title, ``body`` -> body.

    The body is stored verbatim: the goal text is one field
    per DB column, so the caller passes the body alone and the title
    comes from the card's title. No first-line splitting happens here.

    When ``card_id`` is given, the card's ``card_search`` index rows are
    refreshed afterwards (the goal text is part of the full-text index;
    FTS5 triggers cannot reach across databases, so the refresh is an
    explicit call).
    """
    body = body or ""
    conn = _connect_goal_db(goal_db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO goal (id, title, body) "
            "VALUES (1, ?, ?)",
            (title, body))
        conn.commit()
    finally:
        conn.close()
    if card_id:
        paths.get_board_store().refresh_card_search(card_id)


def _read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body} (empty when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": ""}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row is None:
        return {"title": "", "body": ""}
    return {"title": row["title"], "body": row["body"]}


def _read_goal_iterations(goal_db: str) -> list[dict]:
    """Return the goal DB's ``iterations`` rows, grouped by run.

    Empty (no groups) when the goal DB (or the table) is absent.
    Each group is ``{run_id, first_event, iterations}``: the rows of
    one engine run (``run_id`` as stamped by the sink, NULL for
    pre-identity legacy history grouped under ``None``) plus
    ``first_event``, the run's earliest event ``created`` timestamp
    from the events table (a labeling aid; NULL when the events table
    carries no row for the run).

    Groups are ordered oldest first by ``first_event``, falling back
    to the group's earliest iteration ``started``; legacy rows
    (NULL run_id, which the events table cannot timestamp either)
    sort ahead of every identity-stamped run. Within a group the
    iteration rows are ordered by ``number``; ``tokens`` is the
    iteration's summed token usage (prompt + completion across every
    model call), NULL when no model call reported usage.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        iter_rows = conn.execute(
            "SELECT run_id, number, status, started, finished, steps, "
            "tokens FROM iterations ORDER BY number").fetchall()
        event_rows = conn.execute(
            "SELECT run_id, MIN(created) AS first_created FROM events "
            "WHERE run_id IS NOT NULL GROUP BY run_id").fetchall()
    finally:
        conn.close()
    first_created = {row["run_id"]: row["first_created"]
                     for row in event_rows if row["first_created"] is not None}
    groups: dict = {}
    order: list = []
    for row in iter_rows:
        run_id = row["run_id"]
        if run_id not in groups:
            groups[run_id] = []
            order.append(run_id)
        groups[run_id].append(
            {"number": row["number"], "status": row["status"],
             "started": row["started"], "finished": row["finished"],
             "steps": row["steps"], "tokens": row["tokens"]})

    def _group_order_key(run_id):
        # Legacy (NULL) first; then earliest event timestamp; then the
        # earliest iteration start as a fallback for runs with no
        # attributable events.
        started = min((it["started"] for it in groups[run_id]
                       if it["started"] is not None), default=None)
        return (run_id is not None,
                first_created.get(run_id) or 0,
                started or 0)

    order.sort(key=_group_order_key)
    return [{"run_id": run_id,
             "first_event": first_created.get(run_id),
             "iterations": groups[run_id]}
            for run_id in order]



def _read_goal_progress(goal_db: str) -> dict:
    """Return the goal DB's progress record as ``{text, updated}``.

    Empty text (and ``None`` timestamp) when no record exists or the
    goal DB is absent.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return {"text": "", "updated": None}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT text, updated FROM progress WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row is None:
        return {"text": "", "updated": None}
    return {"text": row["text"] or "", "updated": row["updated"]}


def _read_goal_events(card_id: str, after_seq: int = 0,
                      limit: int = 200) -> list[dict]:
    """Read event rows past ``after_seq`` from the card's goal DB."""
    store = paths.get_board_store()
    card = store.get_card(card_id)
    goal_db = resolve_goal_db(card.get("goal_db"), card_id)
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT seq, run_id, iteration, kind, step, payload, "
                "created FROM events WHERE seq > ? ORDER BY seq",
                (after_seq,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq, run_id, iteration, kind, step, payload, "
                "created FROM events WHERE seq > ? ORDER BY seq LIMIT ?",
                (after_seq, limit)).fetchall()
    finally:
        conn.close()
    return [canonical_event_row(dict(row)) for row in rows]
