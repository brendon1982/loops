"""The read-only SQL query board tool: ``board_query``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``board_query`` runs exactly one read-only SQL statement against either
the board catalogue database (``db="board"``) or a card's goal database
(``db="goal:<card_id>"``).

Read-only contract
------------------

Three independent layers enforce read-only access:

1. **Statement check** — the statement must be a single statement (no
   semicolon-separated batches) whose first keyword is ``SELECT`` or
   ``WITH`` after stripping whitespace and comments.
2. **Read-only connection** — the database is opened through
   ``tools.sqlite_conn.connect(path, mode="readonly")``, which builds the
   ``file:...?mode=ro`` URI and opens with ``uri=True`` so a write
   attempt fails at the connection level even if the statement check
   were bypassed.
3. **No database creation** — the URI is opened without
   ``SQLITE_OPEN_CREATE`` (the default for URI connections), so
   querying a missing file is an error, never a new empty database.

Output format
-------------

Rows are rendered as JSON lines (one compact JSON object per row, keys
are the column names), preceded by a header naming the row count and
the effective limit. When the row cap truncates the result, an explicit
``... truncated: more rows exist (limit=N)`` marker is appended.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import json
import os
import sqlite3

from tools import sqlite_conn

#: Default and maximum number of rows returned per call.
DEFAULT_QUERY_LIMIT = 100
MAX_QUERY_LIMIT = 500

#: Keywords that must never appear as the statement's first keyword.
#: (The allow-list check below is what actually enforces this; the set
#: documents the intent and keeps the error message precise.)
_FORBIDDEN_LEADS = ("INSERT", "UPDATE", "DELETE", "DROP", "ATTACH",
                    "CREATE", "ALTER", "REPLACE", "PRAGMA", "VACUUM",
                    "REINDEX", "ANALYZE", "BEGIN", "COMMIT", "ROLLBACK",
                    "SAVEPOINT", "RELEASE", "EXPLAIN")


TOOL_SPEC_QUERY = {
    "type": "function",
    "function": {
        "name": "board_query",
        "description": (
            "Run one read-only SQL statement (SELECT or WITH only) "
            "against a board database. db is 'board' (the catalogue "
            "database: cards, card_history) or 'goal:<card_id>' (that "
            "card's goal database: goal, iterations, events). Exactly "
            "one statement; no semicolon-separated batches. Rows are "
            "returned as JSON lines (one compact JSON object per row, "
            "keys are column names), capped at limit rows (default 100, "
            "max 500) with an explicit truncation marker when the cap "
            "is hit. The connection is read-only; writes are impossible. "
            "The board database also holds the features table (feature "
            "titles/descriptions are searchable via board_search)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "db": {
                    "type": "string",
                    "description": (
                        "'board' for the catalogue database, or "
                        "'goal:<card_id>' for a card's goal database."
                    ),
                },
                "sql": {
                    "type": "string",
                    "description": (
                        "The single SELECT/WITH statement to run."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum rows to return (default 100, max 500)."
                    ),
                },
            },
            "required": ["db", "sql"],
            "additionalProperties": False,
        },
    },
}

#: The query board tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other board tool modules).
BOARD_QUERY_TOOL_SPECS = [TOOL_SPEC_QUERY]


# -- statement validation -------------------------------------------------------

def _strip_sql_comments(text: str) -> str:
    """Remove ``--`` line comments and ``/* ... */`` block comments.

    String literals are respected: a comment marker inside quotes is
    left alone (the statement check only needs the leading keyword and
    the semicolon structure, and skipping literals keeps quoted
    semicolons from splitting statements).
    """
    out = []
    i = 0
    n = len(text)
    quote = None  # the active quote character (' or ") while inside a literal
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == quote:
                # Doubled quote ('' or "") is an escaped quote, not a close.
                if i + 1 < n and text[i + 1] == quote:
                    out.append(text[i + 1])
                    i += 1
                else:
                    quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "-" and text.startswith("--", i):
            end = text.find("\n", i)
            i = n if end < 0 else end  # drop through (and incl.) the newline
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _validate_statement(sql: str):
    """Validate the statement; returns (cleaned_sql, error).

    ``cleaned_sql`` is the comment-stripped statement (semicolons inside
    string literals preserved). The checks, in order:

    * non-empty after stripping whitespace and comments;
    * exactly one statement (no semicolon-separated batches — a
      semicolon outside string literals must be the final character);
    * the first keyword is ``SELECT`` or ``WITH``.
    """
    cleaned = _strip_sql_comments(str(sql or "")).strip()
    if not cleaned:
        return None, "error: sql must not be empty"

    # Exactly one statement: every semicolon outside a string literal
    # must be the trailing character.
    in_quote = None
    for index, ch in enumerate(cleaned):
        if in_quote:
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            in_quote = ch
        elif ch == ";":
            if index != len(cleaned) - 1:
                return None, ("error: exactly one statement is required "
                              "(no semicolon-separated batches)")
            cleaned = cleaned[:index]  # drop the trailing semicolon
            break

    first = cleaned.lstrip().split(None, 1)[0].upper() if cleaned.strip() else ""
    if first not in ("SELECT", "WITH"):
        return None, ("error: only read-only statements are allowed "
                      "(statement must begin with SELECT or WITH)")
    return cleaned, None


# -- connection helpers ----------------------------------------------------------

def _connect_readonly(path: str) -> sqlite3.Connection:
    """Open ``path`` strictly read-only (writes fail at the connection).

    The factory builds the ``file:...?mode=ro`` URI (correct Windows
    path escaping) and opens with ``uri=True``; the URI form without
    ``SQLITE_OPEN_CREATE`` also guarantees a missing file is an error
    rather than a newly created database.
    """
    return sqlite_conn.connect(path, mode="readonly")


def _resolve_db_path(store, db: str):
    """Resolve the ``db`` argument to a database path; (path, error).

    ``board`` selects the catalogue database; ``goal:<card_id>`` selects
    that card's goal database (the card must exist and its goal
    database must be present — a missing database is an error, never
    created).
    """
    db = str(db or "").strip()
    if not db:
        return None, "error: db is required ('board' or 'goal:<card_id>')"
    if db == "board":
        return store.board_path, None
    prefix = "goal:"
    if not db.startswith(prefix):
        return None, ("error: invalid db %r (expected 'board' or "
                      "'goal:<card_id>')" % db)
    card_id = db[len(prefix):].strip()
    if not card_id:
        return None, "error: db 'goal:' requires a card id"
    try:
        card = store.get_card(card_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return None, "error: no card %s: %s: %s" % (
            card_id, type(exc).__name__, exc)
    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        return None, "error: no goal database for card %s (%s)" % (
            card_id, goal_db or "(missing goal_db)")
    return goal_db, None


def _bounded_int(value, name: str, default: int, maximum: int):
    """Validate an optional limit argument; (value, error)."""
    if value is None:
        return default, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 0:
        return None, f"error: {name} must not be negative"
    return min(number, maximum), None


def _render_row(row: sqlite3.Row) -> str:
    """One result row as a compact JSON object (column names as keys)."""
    values = {}
    for key in row.keys():
        value = row[key]
        if isinstance(value, (bytes, bytearray)):
            value = value.decode("utf-8", "replace")
        values[key] = value
    return json.dumps(values, ensure_ascii=False, default=str)


# -- the tool --------------------------------------------------------------------

def board_query(store, db: str, sql: str, limit: int = None,
                default_limit: int = None) -> str:
    """Run one read-only SQL statement against a board database.

    ``default_limit`` (optional) replaces :data:`DEFAULT_QUERY_LIMIT`
    as the row cap used when the caller does not pass ``limit``; the
    ``MAX_QUERY_LIMIT`` clamp still applies to both. ``None`` (the
    default) keeps the shipped default.
    """
    cleaned, error = _validate_statement(sql)
    if error:
        return error
    effective_default = (DEFAULT_QUERY_LIMIT if default_limit is None
                         else default_limit)
    limit, error = _bounded_int(limit, "limit", effective_default,
                                MAX_QUERY_LIMIT)
    if error:
        return error

    path, error = _resolve_db_path(store, db)
    if error:
        return error

    try:
        conn = _connect_readonly(path)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    try:
        cursor = conn.execute(cleaned)
        columns = [d[0] for d in cursor.description] if \
            cursor.description else []
        rows = cursor.fetchmany(limit + 1)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    finally:
        conn.close()

    truncated = len(rows) > limit
    rows = rows[:limit]
    lines = ["query ok (%d row(s)%s, limit=%d):"
             % (len(rows), ", truncated" if truncated else "", limit)]
    if not rows:
        lines.append("  (no rows)")
        return "\n".join(lines)
    lines.extend(_render_row(row) for row in rows)
    if truncated:
        lines.append("... truncated: more rows exist (limit=%d)" % limit)
    return "\n".join(lines)