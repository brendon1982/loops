"""Tool specs for the insight board tools (history, events, stats)."""

from __future__ import annotations

TOOL_SPEC_HISTORY = {
    "type": "function",
    "function": {
        "name": "board_history",
        "description": (
            "Read the goal movement history (card_history log). With "
            "goal_id, return that goal's full history oldest first; "
            "without goal_id, return board-wide history newest first "
            "with limit/offset paging. Goal ids are resolved to titles "
            "so the log stays readable even for deleted goals."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": (
                        "Return only this goal's history (oldest first). "
                        "Omit for board-wide history (newest first)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum rows to return (board-wide mode; "
                        "default 50, max 200)."
                    ),
                },
                "offset": {
                    "type": "integer",
                    "description": "Rows to skip (board-wide mode paging).",
                },
            },
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_EVENTS = {
    "type": "function",
    "function": {
        "name": "goal_events",
        "description": (
            "Read a goal's loop event stream. Events are returned in seq "
            "order with seq, iteration, kind, step, payload (parsed JSON "
            "when valid, raw text otherwise), and created timestamp. "
            "Optionally filter by iteration, kind, and/or a seq "
            "high-water mark (after). Set tail to return the newest "
            "limit events instead of the oldest."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {
                    "type": "string",
                    "description": "The goal whose events to read.",
                },
                "iteration": {
                    "type": "integer",
                    "description": "Only events from this iteration.",
                },
                "kind": {
                    "type": "string",
                    "description": "Only events with this kind.",
                },
                "after": {
                    "type": "integer",
                    "description": (
                        "Only events with seq greater than this value "
                        "(resume marker)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum events to return (default 100, max 500)."
                    ),
                },
                "tail": {
                    "type": "boolean",
                    "description": (
                        "Return the newest limit matching events instead "
                        "of the oldest (cannot be combined with after)."
                    ),
                },
            },
            "required": ["goal_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_STATS = {
    "type": "function",
    "function": {
        "name": "board_stats",
        "description": (
            "Canned aggregates over the board: goal counts per column, "
            "completion vs failure rate over finished goals, median and "
            "mean iteration count per done goal, oldest backlog item "
            "age in days, and goals started/finished in the window. "
            "Optionally restrict the started/finished counts to a "
            "since_days window."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "since_days": {
                    "type": "number",
                    "description": (
                        "Restrict the started/finished counts to goals "
                        "started/finished within the last N days."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
}

#: The three insight board tool specs, in the order the registry lists them.
BOARD_INSIGHT_TOOL_SPECS = [
    TOOL_SPEC_HISTORY,
    TOOL_SPEC_EVENTS,
    TOOL_SPEC_STATS,
]
