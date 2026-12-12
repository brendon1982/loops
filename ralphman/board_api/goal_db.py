"""Goal-DB text/event readers for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith: the ``goal``
table writer/reader, the ``iterations`` and ``progress`` readers, and
the paged ``events`` reader over each card's goal database.
"""

from __future__ import annotations

import json
import os
import sqlite3

import paths

from ._common import sqlite_conn


def _connect_goal_db(path: str) -> sqlite3.Connection:
    # WAL + synchronous=NORMAL (set by the factory): journal_mode is
    # persistent per database file, so this is a cheap no-op once the
    # goal DB has been switched to WAL.
    return sqlite_conn.connect(path)


def _write_goal_text(goal_db: str, title: str, body: str,
                     card_id: str = None) -> None:
    """Write the goal row: ``title`` -> title, ``body`` -> body.

    The body is stored verbatim (goal 50): the goal text is one field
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
            "INSERT OR REPLACE INTO goal (id, title, body, prompt) "
            "VALUES (1, ?, ?, '')",
            (title, body))
        conn.commit()
    finally:
        conn.close()
    if card_id:
        paths.get_board_store().refresh_card_search(card_id)


def _read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body, prompt} (empty when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": "", "prompt": ""}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body, prompt FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row is None:
        return {"title": "", "body": "", "prompt": ""}
    return {"title": row["title"], "body": row["body"],
            "prompt": row["prompt"]}


def _read_goal_iterations(goal_db: str) -> list[dict]:
    """Return the goal DB's ``iterations`` rows, oldest first.

    Empty when the goal DB (or the table) is absent. ``tokens`` is the
    iteration's summed token usage (prompt + completion across every
    model call), recorded by the loop engine; it is NULL when no model
    call in the iteration reported usage.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        rows = conn.execute(
            "SELECT number, status, started, finished, steps, tokens "
            "FROM iterations ORDER BY number").fetchall()
    finally:
        conn.close()
    return [{"number": row["number"], "status": row["status"],
             "started": row["started"], "finished": row["finished"],
             "steps": row["steps"], "tokens": row["tokens"]}
            for row in rows]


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
    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq",
                (after_seq,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq LIMIT ?",
                (after_seq, limit)).fetchall()
    finally:
        conn.close()
    events = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except ValueError:
            payload = {"raw": row["payload"]}
        events.append({
            "seq": row["seq"],
            "iteration": row["iteration"],
            "kind": row["kind"],
            "step": row["step"],
            "payload": payload,
            "created": row["created"],
        })
    return events