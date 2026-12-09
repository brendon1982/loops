"""The card-linking board tool: ``board_link``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``board_link`` manages the relations of one card:

* ``link_to`` + ``kind`` — add the directed link ``card_id -> link_to``
  (``kind`` is ``depends_on``, ``related_to``, or ``blocks``);
* ``remove`` — remove the link (``link_to`` + ``kind`` given), or every
  link of ``kind`` touching the card in either direction (``link_to``
  omitted);
* neither — list the card's current links.

The output is always the card's link list after the operation (or for
listing), each entry resolved to the linked card's title (or
``(deleted)`` when the card no longer exists).

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.board_support import get_board_store  # noqa: F401  (convention)

#: The allowed link kinds (mirrors ralphman.board.LINK_KINDS).
LINK_KINDS = ("depends_on", "related_to", "blocks")

TOOL_SPEC_LINK = {
    "type": "function",
    "function": {
        "name": "board_link",
        "description": (
            "Manage the links (relations) of one board card. Provide "
            "'link_to' and 'kind' (depends_on, related_to, or blocks) "
            "to add a directed link from this card to another card; "
            "provide 'remove' (with 'link_to' to remove that link, or "
            "without to remove all links of 'kind' in either "
            "direction) to remove links; or neither to list the card's "
            "current links. depends_on/blocks links that would create "
            "a cycle are refused. Returns the card's link list after "
            "the operation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "card_id": {
                    "type": "string",
                    "description": "The card id (required).",
                },
                "link_to": {
                    "type": "string",
                    "description": (
                        "The other card's id (required to add or remove "
                        "a specific link; omit with 'remove' to remove "
                        "all links of 'kind' in either direction)."
                    ),
                },
                "kind": {
                    "type": "string",
                    "enum": list(LINK_KINDS),
                    "description": (
                        "The link kind: depends_on, related_to, or "
                        "blocks (required to add; optional when "
                        "removing)."
                    ),
                },
                "remove": {
                    "type": "boolean",
                    "description": (
                        "Remove the link (or all links of 'kind' when "
                        "'link_to' is omitted) instead of adding it."
                    ),
                },
            },
            "required": ["card_id"],
            "additionalProperties": False,
        },
    },
}

#: The link board tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other board tool modules).
BOARD_LINK_TOOL_SPECS = [TOOL_SPEC_LINK]


# -- helpers -------------------------------------------------------------------

def _fmt_link_list(store, card_id: str, links: list[dict]) -> str:
    """The card's link list as a result string, titles resolved."""
    if not links:
        return "card %s: no links" % card_id
    lines = []
    for link in links:
        other = link["to_id"] if link["direction"] == "out" else link["from_id"]
        try:
            title = store.get_card(other)["title"]
        except Exception:  # noqa: BLE001 — the target card is gone
            title = "(deleted)"
        lines.append("  - %s %s %s (%s)" % (
            link["direction"], link["kind"], other, title))
    return "card %s links:\n%s" % (card_id, "\n".join(lines))


# -- the tool --------------------------------------------------------------------

def board_link(store, card_id: str, link_to: str = None,
               kind: str = None, remove=None) -> str:
    """Add, remove, or list the links of one card."""
    card_id = str(card_id or "").strip()
    if not card_id:
        return "error: card_id is required"
    link_to = str(link_to or "").strip() or None
    kind = str(kind or "").strip() or None
    remove = bool(remove)

    try:
        store.get_card(card_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if remove:
            if kind is None:
                return ("error: kind is required when removing "
                        "(depends_on, related_to, or blocks)")
            if kind not in LINK_KINDS:
                return ("error: invalid kind %r (allowed: %s)"
                        % (kind, ", ".join(LINK_KINDS)))
            links = store.remove_link(card_id, link_to, kind=kind)
        elif link_to or kind:
            if not link_to:
                return "error: link_to is required when adding a link"
            if kind is None:
                return ("error: kind is required when adding a link "
                        "(depends_on, related_to, or blocks)")
            if kind not in LINK_KINDS:
                return ("error: invalid kind %r (allowed: %s)"
                        % (kind, ", ".join(LINK_KINDS)))
            links = store.add_link(card_id, link_to, kind)
        else:
            links = store.links_for_card(card_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return _fmt_link_list(store, card_id, links)