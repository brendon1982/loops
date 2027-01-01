"""The goal-commenting board tool: ``goal_comment``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``goal_comment`` manages the annotations of one goal:

* ``add`` — the comment text to append (``author`` optional, default
  ``assistant``);
* neither — list the goal's current comments.

Comments are append-only: there is no update or delete of individual
comments. Commenting is allowed on goals in any column (unlike edits,
which are backlog-only) — context can be added at any time. Adding a
comment returns a short confirmation; listing (no ``add``) returns the
goal's comment list, each entry with author, text, and timestamp.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.feature_board.board_support import get_board_store  # noqa: F401  (convention)
from tools.feature_board.feature_tools import _fmt_time  # noqa: F401  (re-export)

#: The author recorded when no author is given.
DEFAULT_AUTHOR = "assistant"

TOOL_SPEC_COMMENT = {
    "type": "function",
    "function": {
        "name": "goal_comment",
        "description": (
            "Manage the comments (annotations) of one goal. Provide "
            "'add' (the comment text, with optional 'author', default "
            "'assistant') to append a comment, or neither to list the "
            "goal's current comments. Comments are append-only and "
            "may be added to goals in any column. Adding a comment "
            "returns a short confirmation; listing returns the goal's "
            "comment list."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id (required).",
                },
                "add": {
                    "type": "string",
                    "description": (
                        "The comment text to append (omit to list the "
                        "goal's comments instead)."
                    ),
                },
                "author": {
                    "type": "string",
                    "description": (
                        "The comment author (default 'assistant')."
                    ),
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

#: The comment goal tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other goal tool modules).
GOAL_COMMENT_TOOL_SPECS = [TOOL_SPEC_COMMENT]


# -- helpers -------------------------------------------------------------------

def _fmt_comment_list(goal_id: str, comments: list[dict]) -> str:
    """The goal's comment list as a result string (oldest first)."""
    if not comments:
        return "goal %s: no comments" % goal_id
    lines = []
    for comment in comments:
        lines.append("  - [%s] %s: %s" % (
            _fmt_time(comment.get("created")),
            comment.get("author") or DEFAULT_AUTHOR,
            comment.get("text") or "",
        ))
    return "goal %s comments:\n%s" % (goal_id, "\n".join(lines))


# -- the tool --------------------------------------------------------------------

def goal_comment(store, goal_id: str, add: str = None,
                 author: str = None) -> str:
    """Add a comment to, or list the comments of, one goal."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    add = str(add or "").strip() or None

    try:
        store.get_card(goal_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if add is not None:
            store.add_comment(goal_id, author or DEFAULT_AUTHOR, add)
        else:
            return _fmt_comment_list(goal_id,
                                     store.comments_for_card(goal_id))
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return "comment added to goal %s" % goal_id

