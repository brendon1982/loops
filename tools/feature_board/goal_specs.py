"""Constants and tool specs for the six core goal tools.

Split out of ``tools/feature_board/goal_tools.py`` so the spec/schema definitions
live apart from the tool implementations. ``tools/feature_board/goal_tools.py``
re-exports every name here, so ``from tools.feature_board.goal_tools import ...``
keeps working unchanged.
"""

from __future__ import annotations

TOOL_NAME_LIST = "goal_list"
TOOL_NAME_READ = "goal_read"
TOOL_NAME_CREATE = "goal_create"
TOOL_NAME_UPDATE = "goal_update"
TOOL_NAME_DELETE = "goal_delete"
TOOL_NAME_MOVE = "goal_move"
TOOL_NAME_STOP = "goal_stop"

#: The five allowed columns, in board order (mirrors ralphman.board.COLUMNS).
COLUMNS = ("backlog", "todo", "wip", "done", "failed")

#: Only backlog goals are editable.
EDITABLE_COLUMN = "backlog"

#: Default and maximum number of goals goal_list returns.
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200

#: Default and maximum number of history rows goal_read returns.
DEFAULT_HISTORY_LIMIT = 10
MAX_HISTORY_LIMIT = 50

#: The goal row id in every per-goal goal database (board_api convention).
GOAL_ROW_ID = 1


# -- specs -------------------------------------------------------------------

TOOL_SPEC_LIST = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_LIST,
        "description": (
            "List goals, grouped by column in board order. Goals are "
            "the children of features (see feature_list for the "
            "feature-level view). Optionally filter by column, a "
            "case-insensitive title substring, and/or a tag, and cap "
            "the number of goals returned. Goals that have run loop "
            "iterations carry a compact iteration annotation on their "
            "row (e.g. \"3 iters / 34 steps\"); \"run=? iters\" marks "
            "an unreadable goal DB. Feature titles/descriptions are "
            "searchable via board_search (FTS5)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": "Only list goals in this column.",
                },
                "search": {
                    "type": "string",
                    "description": "Case-insensitive substring of the title.",
                },
                "tag": {
                    "type": "string",
                    "description": (
                        "Only list goals carrying this tag (names are "
                        "normalised: trimmed, lowercased)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of goals to return.",
                },
            },
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_READ = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_READ,
        "description": (
            "Read one goal in full: its record, its goal text "
            "(title/body), its parent feature, and its most "
            "recent history rows. Goals that ran loop iterations "
            "also carry an iterations section: iteration count, "
            "per-iteration steps/timestamps (grouped per run when "
            "retry runs exist), total steps, and the latest "
            "progress record (capped); never-run goals have no "
            "iterations section, and an unreadable goal DB renders "
            "an explicit unavailable marker. Identify the goal by "
            "goal_id, or by a unique title."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
                "title": {
                    "type": "string",
                    "description": (
                        "Goal title for a unique-title lookup (used "
                        "when goal_id is not given)."
                    ),
                },
                "history_limit": {
                    "type": "integer",
                    "description": "Number of recent history rows to return.",
                },
            },
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_CREATE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_CREATE,
        "description": (
            "Create a goal. Goals in the todo column are queued for "
            "the scheduler immediately; backlog goals wait. Pass "
            "feature_id to make the goal a child of an existing "
            "feature — this is how you decompose a feature into goals. "
            "feature_id is required: every goal belongs to a feature."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Goal title (required).",
                },
                "description": {
                    "type": "string",
                    "description": "Short goal description.",
                },
                "goal_title": {
                    "type": "string",
                    "description": "Goal title (defaults to the goal title).",
                },
                "body": {
                    "type": "string",
                    "description": "Goal body text.",
                },
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": "Starting column (default: backlog).",
                },
                "workspace": {
                    "type": "string",
                    "description": "Workspace the goal belongs to.",
                },
                "instance": {
                    "type": "string",
                    "description": "Loop instance the goal belongs to.",
                },
                "position": {
                    "type": "number",
                    "description": "Insert slot within the column.",
                },
                "feature_id": {
                    "type": "string",
                    "description": (
                        "Make the new goal a child of this feature (the "
                        "feature must exist). Required: every goal "
                        "belongs to a feature."
                    ),
                },
            },
            "required": ["title", "feature_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_UPDATE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_UPDATE,
        "description": (
            "Edit a goal's title, description, or goal text. Only "
            "goals in the backlog column are editable."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
                "title": {
                    "type": "string",
                    "description": "New goal title.",
                },
                "description": {
                    "type": "string",
                    "description": "New goal description.",
                },
                "goal_title": {
                    "type": "string",
                    "description": "New goal title.",
                },
                "body": {
                    "type": "string",
                    "description": "New goal body text.",
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_DELETE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_DELETE,
        "description": (
            "Delete a goal. A goal whose loop is running is refused — "
            "stop it first (goal_stop). The goal's movement history "
            "rows survive (the log is append-only). Note: deleting a "
            "feature cascades to its non-done goals — use "
            "feature_delete for that."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_MOVE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_MOVE,
        "description": (
            "Move a goal to another column (e.g. move a failed goal "
            "back to todo to retry it), or reorder it within its "
            "current column. Most goal transitions (todo -> wip -> "
            "done/failed) are driven by the scheduler automatically. "
            "The movement is recorded in the goal history with reason "
            "'user'. A goal in wip cannot be moved manually: stop it "
            "first with goal_stop."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id.",
                },
                "column": {
                    "type": "string",
                    "enum": list(COLUMNS),
                    "description": "Target column.",
                },
                "position": {
                    "type": "number",
                    "description": "Insert slot within the target column.",
                },
            },
            "required": ["goal_id", "column"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_STOP = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_STOP,
        "description": (
            "Stop the running loop for a goal that is currently in "
            "wip. The scheduler keeps running and picks the next "
            "queued goal once the loop observes the cancellation; "
            "the stopped goal is moved out of wip. Only the goal "
            "whose loop is currently running can be stopped."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal id (must be in wip).",
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

#: The core goal tool specs, in board order.
GOAL_CORE_TOOL_SPECS = [
    TOOL_SPEC_LIST,
    TOOL_SPEC_READ,
    TOOL_SPEC_CREATE,
    TOOL_SPEC_UPDATE,
    TOOL_SPEC_DELETE,
    TOOL_SPEC_MOVE,
    TOOL_SPEC_STOP,
]

#: The read-only board access: listing and reading goals, no mutation.
#: Registered in the subagent registry (``tools/chat_support/subagent_registry.py``)
#: only — it is the goal-tool subset a subagent is allowed.
GOAL_READ_ONLY_TOOL_SPECS = [
    TOOL_SPEC_LIST,
    TOOL_SPEC_READ,
]
