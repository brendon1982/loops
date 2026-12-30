"""The feature-linking board tool: ``feature_link``.

The tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

``feature_link`` manages the feature-level relations of one feature
(the ``feature_links`` table — the feature-level counterpart of the
``goal_link`` tool's card links):

* ``link_to`` + ``kind`` — add the directed link ``feature_id -> link_to``
  (``kind`` is ``depends_on`` — the sequencing edge — or
  ``related_to``);
* ``remove`` — remove the link (``link_to`` + ``kind`` given), or every
  link of ``kind`` touching the feature in either direction (``link_to``
  omitted);
* neither — list the feature's current links.

A ``depends_on`` link gates the whole dependent feature AND shares
the group's worktree: the scheduler skips the dependent feature's
goals until the predecessor feature completes, and a linked feature
whose predecessor already has a worktree adopts it, so the group
commits to one branch and merges once.

The output is always the feature's link list after the operation (or
for listing), each entry resolved to the linked feature's title (or
``(deleted)`` when the feature no longer exists). A ``depends_on``
link is the feature-level dependency gate: the scheduler skips the
dependent feature's goals until the predecessor feature completes.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Feature tools are chat-only and never registered for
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
        "name": "feature_link",
        "description": (
            "Manage the links (relations) of one feature. Provide "
            "'link_to' and 'kind' (depends_on, related_to) "
            "to add a directed link from this feature to another "
            "feature; provide 'remove' (with 'link_to' to remove that "
            "link, or without to remove all links of 'kind' in either "
            "direction) to remove links; or neither to list the "
            "feature's current links. depends_on is the sequencing "
            "edge: a depends_on link that would create a cycle is "
            "refused, and a depends_on link holds back the feature's "
            "goals: the scheduler skips them until the predecessor "
            "feature is complete, and the linked features share one "
            "worktree/branch that merges once. Returns the feature's "
            "link list after the operation."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id (required).",
                },
                "link_to": {
                    "type": "string",
                    "description": (
                        "The other feature's id (required to add or "
                        "remove a specific link; omit with 'remove' to "
                        "remove all links of 'kind' in either "
                        "direction)."
                    ),
                },
                "kind": {
                    "type": "string",
                    "enum": list(LINK_KINDS),
                    "description": (
                        "The link kind: depends_on or related_to "
                        "(required to add; optional when "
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
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

#: The link feature tool spec (a single spec, kept as a list for the
#: registry-append convention used by the other feature tool modules).
FEATURE_LINK_TOOL_SPECS = [TOOL_SPEC_LINK]

#: The store accessors the feature link tool uses (the goal link tool
#: uses the card-scoped names — see ``goal_link.py``).
_FEATURE_ACCESSORS = {
    "get": "get_feature",
    "add": "add_feature_link",
    "remove": "remove_feature_link",
    "list": "links_for_feature",
}


# -- the tool --------------------------------------------------------------------

def feature_link(store, feature_id: str, link_to: str = None,
                 kind: str = None, remove=None) -> str:
    """Add, remove, or list the links of one feature."""
    return run_link_tool(store, feature_id, link_to, kind, remove,
                         noun="feature", id_field="feature_id",
                         accessors=_FEATURE_ACCESSORS)
