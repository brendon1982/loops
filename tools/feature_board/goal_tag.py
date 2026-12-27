"""The goal-tagging board tool: ``goal_tag``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``goal_tag`` manages the tags of one goal:

* ``add`` — comma-separated tag names to attach (created on demand);
* ``remove`` — comma-separated tag names to detach;
* neither — list the goal's current tags.

Tag names are normalised (trimmed, lowercased) by the store. The output
is always the goal's tag list after the operation (or for listing).

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.feature_board.board_support import get_board_store  # noqa: F401  (convention)

TOOL_SPEC_TAG = {
    "type": "function",
    "function": {
        "name": "goal_tag",
        "description": (
            "Manage the tags of one goal. Provide 'add' and/or "
            "'remove' (comma-separated tag names) to change the tags, "
            "or neither to list the goal's current tags. Tag names "
            "are normalised (trimmed, lowercased) and created on "
            "demand. Returns the goal's tag list after the operation."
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
                        "Comma-separated tag names to attach."
                    ),
                },
                "remove": {
                    "type": "string",
                    "description": (
                        "Comma-separated tag names to detach."
                    ),
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

#: The tag goal tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other goal tool modules).
GOAL_TAG_TOOL_SPECS = [TOOL_SPEC_TAG]


# -- helpers -------------------------------------------------------------------

def _split_names(value) -> list[str]:
    """Split a comma-separated argument into trimmed, non-empty names."""
    if value is None:
        return []
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _fmt_tag_list(goal_id: str, tags: list[str]) -> str:
    """The goal's tag list as a result string."""
    if not tags:
        return "goal %s: no tags" % goal_id
    return "goal %s tags: %s" % (goal_id, ", ".join(tags))


# -- the tool --------------------------------------------------------------------

def goal_tag(store, goal_id: str, add: str = None,
             remove: str = None) -> str:
    """Add, remove, or list the tags of one goal."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    add_names = _split_names(add)
    remove_names = _split_names(remove)

    try:
        store.get_card(goal_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if add_names:
            tags = store.add_tags(goal_id, add_names)
        if remove_names:
            tags = store.remove_tags(goal_id, remove_names)
        if not add_names and not remove_names:
            tags = store.tags_for_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return _fmt_tag_list(goal_id, tags)
