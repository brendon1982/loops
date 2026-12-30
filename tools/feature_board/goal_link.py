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
from tools.feature_board.link_support import LINK_KINDS  # noqa: F401  (re-export)
from tools.feature_board.link_support import fmt_link_list  # noqa: F401  (re-export)
from tools.feature_board.link_support import run_link_tool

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

#: The store accessors the goal link tool uses (the feature link tool
#: uses the feature-scoped names — see ``feature_link.py``).
_GOAL_ACCESSORS = {
    "get": "get_card",
    "add": "add_link",
    "remove": "remove_link",
    "list": "links_for_card",
}


# -- the tool --------------------------------------------------------------------

def goal_link(store, goal_id: str, link_to: str = None,
              kind: str = None, remove=None) -> str:
    """Add, remove, or list the links of one goal."""
    return run_link_tool(store, goal_id, link_to, kind, remove,
                         noun="goal", id_field="goal_id",
                         accessors=_GOAL_ACCESSORS)
