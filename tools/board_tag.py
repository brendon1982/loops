"""The card-tagging board tool: ``board_tag``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``board_tag`` manages the tags of one card:

* ``add`` — comma-separated tag names to attach (created on demand);
* ``remove`` — comma-separated tag names to detach;
* neither — list the card's current tags.

Tag names are normalised (trimmed, lowercased) by the store. The output
is always the card's tag list after the operation (or for listing).

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.board_support import get_board_store  # noqa: F401  (convention)

TOOL_SPEC_TAG = {
    "type": "function",
    "function": {
        "name": "board_tag",
        "description": (
            "Manage the tags of one board card. Provide 'add' and/or "
            "'remove' (comma-separated tag names) to change the tags, "
            "or neither to list the card's current tags. Tag names are "
            "normalised (trimmed, lowercased) and created on demand. "
            "Returns the card's tag list after the operation."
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
            "required": ["card_id"],
            "additionalProperties": False,
        },
    },
}

#: The tag board tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other board tool modules).
BOARD_TAG_TOOL_SPECS = [TOOL_SPEC_TAG]


# -- helpers -------------------------------------------------------------------

def _split_names(value) -> list[str]:
    """Split a comma-separated argument into trimmed, non-empty names."""
    if value is None:
        return []
    return [part.strip() for part in str(value).split(",") if part.strip()]


def _fmt_tag_list(card_id: str, tags: list[str]) -> str:
    """The card's tag list as a result string."""
    if not tags:
        return "card %s: no tags" % card_id
    return "card %s tags: %s" % (card_id, ", ".join(tags))


# -- the tool --------------------------------------------------------------------

def board_tag(store, card_id: str, add: str = None,
              remove: str = None) -> str:
    """Add, remove, or list the tags of one card."""
    card_id = str(card_id or "").strip()
    if not card_id:
        return "error: card_id is required"
    add_names = _split_names(add)
    remove_names = _split_names(remove)

    try:
        store.get_card(card_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if add_names:
            tags = store.add_tags(card_id, add_names)
        if remove_names:
            tags = store.remove_tags(card_id, remove_names)
        if not add_names and not remove_names:
            tags = store.tags_for_card(card_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return _fmt_tag_list(card_id, tags)