"""The full-text search board tool: ``board_search``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``board_search`` runs an FTS5 ``MATCH`` query against the ``card_search``
virtual table in the board catalogue database. The index covers card
``title``/``description`` (source ``card``), the goal ``title``/``body``
of each card's goal database (source ``goal``), the card's comment
texts (source ``comment``), and feature ``title``/``description``
(source ``feature``); it is maintained by the store
(``BoardStore.rebuild_search_index`` and the per-card / per-feature
refresh hooks), not by the tool.

Query handling
--------------

The ``query`` argument is passed to FTS5 ``MATCH`` as-is (the model can
use FTS5 syntax: phrases, ``AND``/``OR``/``NOT``, ``col:term``, prefix
``term*``). Invalid MATCH syntax is reported as a clear ``error: ...``
string — an FTS5 query error never escapes as an exception.

Output format
-------------

One line per matching card, ordered by FTS5 rank (best match first),
showing the card id, title, column, the matched source(s), and the
matched snippet. The result is capped at ``limit`` cards (default 20,
max 100) with an explicit truncation marker when the cap is hit.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import sqlite3

from tools import sqlite_conn
from tools.feature_board.goal_tools import COLUMNS

#: Default and maximum number of cards returned per call.
DEFAULT_SEARCH_LIMIT = 20
MAX_SEARCH_LIMIT = 100

#: The FTS5 snippet length (tokens of context around each match).
SNIPPET_TOKENS = 12

#: The allowed ``column`` filter values (mirrors ralphman.board.COLUMNS).
_COLUMN_FILTERS = frozenset(COLUMNS)


TOOL_SPEC_SEARCH = {
    "type": "function",
    "function": {
        "name": "board_search",
        "description": (
            "Full-text search over goal titles, descriptions, "
            "goal text, goal comments, and feature "
            "titles/descriptions (FTS5). The query is an FTS5 MATCH "
            "expression; punctuation is syntax, so a bare '-' is the "
            "NOT operator and hyphenated words MUST be quoted "
            "(e.g. \"pre-existing\" — quoted phrases match tokens "
            "adjacently and ignore punctuation). Examples: "
            "'scheduler' (plain words, implicit AND), "
            "'\"pre-existing\"' (hyphenated/multi-word phrase in "
            "quotes), 'sched*' (prefix term), 'crash AND retry NOT "
            "flaky' (boolean operators). Optionally filter by board "
            "column (feature results are exempt). Returns matching "
            "goals and features ordered by relevance, each with its "
            "id, title, column (goals only), matched source (goal, "
            "comment, or feature), and a snippet of the matched "
            "text."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "The FTS5 MATCH query (required)."
                    ),
                },
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": (
                        "Only return goals in this column."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum number of goals to return "
                        "(default 20, max 100)."
                    ),
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}

#: The search board tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other board tool modules).
BOARD_SEARCH_TOOL_SPECS = [TOOL_SPEC_SEARCH]


# -- helpers -------------------------------------------------------------------

def _bounded_int(value, name: str, default: int, maximum: int):
    """Validate an optional limit argument; (value, error)."""
    if value is None:
        return default, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 1:
        return None, f"error: {name} must be at least 1"
    return min(number, maximum), None


def _connect_catalog_readonly(store) -> sqlite3.Connection:
    """Open the board database read-only (search never mutates it).

    The factory builds the ``file:...?mode=ro`` URI (correct Windows
    path escaping) and opens with ``uri=True``.
    """
    return sqlite_conn.connect(store.board_path, mode="readonly")


def _run_match(conn: sqlite3.Connection, query: str, column: str,
               limit: int):
    """Run the FTS5 match; returns (cards, error).

    ``cards`` is a list of dicts (``card_id``, ``sources``, ``snippet``)
    ordered by FTS5 rank (best first), one entry per matching card. A
    card whose ``card`` and ``goal`` rows both match appears once, with
    both sources listed and the best-ranked snippet. Invalid MATCH
    syntax degrades to an error string, never an exception.
    """
    # Fetch one extra card so the caller can report truncation. The
    # per-row fetch keeps snippet() out of the aggregate context (FTS5
    # rejects it there); cards are merged by rank in Python.
    # Note: this SQLite build only accepts the 6-argument snippet()
    # form (no column-name argument).
    # Cards and features are matched in one pass: card/goal/comment
    # rows join the cards table (the column filter applies to cards
    # only); feature-side rows (source 'feature', feature id in
    # card_id) stand alone and are exempt from the column filter.
    sql = (
        "SELECT s.card_id AS card_id, s.source AS source, rank, "
        "snippet(card_search, 2, '[', ']', '...', ?) AS snippet, "
        "cards.column AS column "
        "FROM card_search AS s LEFT JOIN cards ON cards.id = s.card_id "
        "WHERE card_search MATCH ? AND (s.source = 'feature' "
        "OR cards.id IS NOT NULL)"
    )
    # Bind parameters in order of appearance in the SQL: the snippet
    # token count comes first, then the MATCH query, then the optional
    # column filter, then the row limit.
    params = [SNIPPET_TOKENS, query]
    if column:
        sql += " AND (s.source = 'feature' " \
               "OR cards.column = ?)"
        params.append(column)
    sql += " ORDER BY rank LIMIT ?"
    params.append((limit + 1) * 2)  # rows, not entities: one may match twice
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        return None, "error: invalid search query: %s" % exc
    except sqlite3.Error as exc:  # noqa: BLE001 — degrade to a tool result
        return None, "error: search failed: %s: %s" % (type(exc).__name__, exc)

    cards: dict = {}
    order: list = []
    for row in rows:
        card_id = row["card_id"]
        if card_id not in cards:
            cards[card_id] = {
                "card_id": card_id,
                "column": row["column"],
                "sources": [],
                "snippet": row["snippet"],
            }
            order.append(card_id)
        entry = cards[card_id]
        if row["source"] not in entry["sources"]:
            entry["sources"].append(row["source"])
    return [cards[card_id] for card_id in order], None


# -- the tool --------------------------------------------------------------------

def board_search(store, query: str, column: str = None,
                 limit: int = None, default_limit: int = None) -> str:
    """Full-text search over card titles, descriptions, and goal text.

    ``default_limit`` (optional) replaces :data:`DEFAULT_SEARCH_LIMIT`
    as the card cap used when the caller does not pass ``limit``; the
    ``MAX_SEARCH_LIMIT`` clamp still applies to both. ``None`` (the
    default) keeps the shipped default.
    """
    query = str(query or "").strip()
    if not query:
        return "error: query must not be empty"
    column = str(column).strip() if column else None
    if column and column not in _COLUMN_FILTERS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    effective_default = (DEFAULT_SEARCH_LIMIT if default_limit is None
                         else default_limit)
    limit, error = _bounded_int(limit, "limit", effective_default,
                                MAX_SEARCH_LIMIT)
    if error:
        return error

    try:
        conn = _connect_catalog_readonly(store)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    try:
        rows, error = _run_match(conn, query, column, limit)
    finally:
        conn.close()
    if error:
        return error

    truncated = len(rows) > limit
    rows = rows[:limit]
    lines = ["search ok (%d goal(s)%s, limit=%d):"
             % (len(rows), ", truncated" if truncated else "", limit)]
    if not rows:
        lines.append("  (no matches)")
        return "\n".join(lines)
    for row in rows:
        # Feature-side sources carry a feature id in card_id; everything
        # else is a card.
        is_feature = "feature" in row["sources"]
        lines.append(
            "  - id=%s title=%r %s source=%s\n    %s" % (
                row["card_id"], _title_of(store, row["card_id"], is_feature),
                "" if is_feature else "column=%s " % row["column"],
                "+".join(row["sources"]) or "-",
                (row["snippet"] or "").replace("\n", " "),
            ))
    if truncated:
        lines.append("... truncated: more matches exist (limit=%d)" % limit)
    return "\n".join(lines)


def _title_of(store, entity_id: str, is_feature: bool = False) -> str:
    """Best-effort title for the result line ('?' when unavailable).

    A feature-side match may name a feature whose row was deleted while
    its index rows linger; fall back to the card lookup so the line
    still shows something.
    """
    if is_feature:
        try:
            return store.get_feature(entity_id)["title"]
        except Exception:  # noqa: BLE001 — fall through to the card lookup
            pass
    try:
        return store.get_card(entity_id)["title"]
    except Exception:  # noqa: BLE001 — the index row is the source of truth
        return "?"
