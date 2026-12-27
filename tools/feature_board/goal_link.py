"""The goal-linking board tool: ``goal_link``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``goal_link`` manages the relations of one goal:

* ``link_to`` + ``kind`` — add the directed link ``goal_id -> link_to``
  (``kind`` is ``depends_on`` — the sequencing edge — or
  ``related_to``);
* ``remove`` — remove the link (``link_to`` + ``kind`` given), or every
  link of ``kind`` touching the goal in either direction (``link_to``
  omitted);
* neither — list the goal's current links.

The output is always the goal's link list after the operation (or for
listing), each entry resolved to the linked goal's title (or
``(deleted)`` when the goal no longer exists).

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.feature_board.board_support import get_board_store  # noqa: F401  (convention)

#: The allowed link kinds (mirrors ralphman.board.LINK_KINDS).
LINK_KINDS = ("depends_on", "related_to")

TOOL_SPEC_LINK = {
    "type": "function",
    "function": {
        "name": "goal_link",
        "description": (
            "Manage the links (relations) of one goal. Provide "
            "'link_to' and 'kind' (depends_on, related_to) "
            "to add a directed link from this goal to another goal; "
            "provide 'remove' (with 'link_to' to remove that link, or "
            "without to remove all links of 'kind' in either "
            "direction) to remove links; or neither to list the goal's "
            "current links. depends_on is the sequencing edge: the "
            "scheduler skips the goal until its depends_on links are "
            "done; a depends_on link that would create a cycle is "
            "refused. Returns the goal's link list after the "
            "operation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id (required).",
                },
                "link_to": {
                    "type": "string",
                    "description": (
                        "The other goal's id (required to add or remove "
                        "a specific link; omit with 'remove' to remove "
                        "all links of 'kind' in either direction)."
                    ),
                },
                "kind": {
                    "type": "string",
                    "enum": list(LINK_KINDS),
                    "description": (
                        "The link kind: depends_on or related_to "
                        "(required to add; optional when removing)."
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
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

#: The link goal tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other goal tool modules).
GOAL_LINK_TOOL_SPECS = [TOOL_SPEC_LINK]


# -- helpers -------------------------------------------------------------------

def _fmt_link_list(store, goal_id: str, links: list[dict]) -> str:
    """The goal's link list as a result string, titles resolved."""
    if not links:
        return "goal %s: no links" % goal_id
    lines = []
    for link in links:
        other = link["to_id"] if link["direction"] == "out" else link["from_id"]
        try:
            title = store.get_card(other)["title"]
        except Exception:  # noqa: BLE001 — the target goal is gone
            title = "(deleted)"
        lines.append("  - %s %s %s (%s)" % (
            link["direction"], link["kind"], other, title))
    return "goal %s links:\n%s" % (goal_id, "\n".join(lines))


# -- the tool --------------------------------------------------------------------

def goal_link(store, goal_id: str, link_to: str = None,
              kind: str = None, remove=None) -> str:
    """Add, remove, or list the links of one goal."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    link_to = str(link_to or "").strip() or None
    kind = str(kind or "").strip() or None
    remove = bool(remove)

    try:
        store.get_card(goal_id)  # existence check
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    try:
        if remove:
            if kind is None:
                return ("error: kind is required when removing "
                        "(depends_on, related_to)")
            if kind not in LINK_KINDS:
                return ("error: invalid kind %r (allowed: %s)"
                        % (kind, ", ".join(LINK_KINDS)))
            links = store.remove_link(goal_id, link_to, kind=kind)
        elif link_to or kind:
            if not link_to:
                return "error: link_to is required when adding a link"
            if kind is None:
                return ("error: kind is required when adding a link "
                        "(depends_on, related_to)")
            if kind not in LINK_KINDS:
                return ("error: invalid kind %r (allowed: %s)"
                        % (kind, ", ".join(LINK_KINDS)))
            links = store.add_link(goal_id, link_to, kind)
        else:
            links = store.links_for_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return _fmt_link_list(store, goal_id, links)
