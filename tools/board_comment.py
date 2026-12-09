"""The card-commenting board tool: ``board_comment``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``board_comment`` manages the annotations of one card:

* ``add`` — the comment text to append (``author`` optional, default
  ``assistant``);
* neither — list the card's current comments.

Comments are append-only: there is no update or delete of individual
comments. Commenting is allowed on cards in any column (unlike edits,
which are backlog-only) — context can be added at any time. The output
is always the card's comment list after the operation (or for listing),
each entry with author, text, and timestamp.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

import time

from tools.board_support import get_board_store  # noqa: F401  (convention)

#: The author recorded when no author is given.
DEFAULT_AUTHOR = "assistant"

TOOL_SPEC_COMMENT = {
    "type": "function",
    "function": {
        "name": "board_comment",
        "description": (
            "Manage the comments (annotations) of one board card. "
            "Provide 'add' (the comment text, with optional 'author', "
            "default 'assistant') to append a comment, or neither to "
            "list the card's current comments. Comments are "
            "append-only and may be added to cards in any column. "
            "Returns the card's comment list after the operation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card id (required).",
                },
                "add": {
                    "type": "string",
                    "description": (
                        "The comment text to append (omit to list the "
                        "card's comments instead)."
                    ),
                },
                "author": {
                    "type": "string",
                    "description": (
                        "The comment author (default 'assistant')."
                    ),
                },
            },
            "required": ["card_id"],
            "additionalProperties": False,
        },
    },
}

#: The comment board tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other board tool modules).
BOARD_COMMENT_TOOL_SPECS = [TOOL_SPEC_COMMENT]


# -- helpers -------------------------------------------------------------------

def _fmt_time(value) -> str:
    """Format a unix timestamp as UTC ISO text (empty when absent)."""
    if value is None:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(float(value)))
    except (ValueError, OSError):
        return str(value)


def _fmt_comment_list(card_id: str, comments: list[dict]) -> str:
    """The card's comment list as a result string (oldest first)."""
    if not comments:
        return "card %s: no comments" % card_id
    lines = []
    for comment in comments:
        lines.append("  - [%s] %s: %s" % (
            _fmt_time(comment.get("created")),
            comment.get("author") or DEFAULT_AUTHOR,
            comment.get("text") or "",
        ))
    return "card %s comments:\n%s" % (card_id, "\n".join(lines))


# -- the tool --------------------------------------------------------------------

def board_comment(store, card_id: str, add: str = None,
                  author: str = None) -> str:
    """Add or list the comments of one card."""
    card_id = str(card_id or "").strip()
    if not card_id:
        return "error: card_id is required"
    add = str(add or "").strip() or None

    try:
        store.get_card(card_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if add is not None:
            store.add_comment(card_id, author or DEFAULT_AUTHOR, add)
        comments = store.comments_for_card(card_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return _fmt_comment_list(card_id, comments)