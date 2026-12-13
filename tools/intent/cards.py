"""Board and feature tool intent signatures."""

from __future__ import annotations

# Goal tools whose intent signature is per-goal (`goal:<goal_id>`),
# plus the board-wide per-goal tool `board_history`. Everything else in
# the board tool set is a listing operation
# (`board:list:<column-or-filter>`). Kept in sync with
# `tools/core/registry_names.py::GOAL_CARD_TOOLS`.
GOAL_CARD_TOOLS = frozenset({
    "goal_read",
    "goal_update",
    "goal_delete",
    "goal_move",
    "goal_stop",
    "board_history",
    "goal_tag",
    "goal_link",
    "goal_comment",
    "goal_watch",
})


# Feature tools whose intent signature is per-feature
# (`feature:<feature_id>`); the rest are listing operations
# (`feature:list:<status-or-filter>`). Kept in sync with
# `tools/core/registry_names.py::FEATURE_CARD_TOOLS`.
FEATURE_CARD_TOOLS = frozenset({
    "feature_read",
    "feature_update",
    "feature_delete",
    "feature_stop",
    "feature_pipeline",
    "feature_rerun_pipeline",
    "feature_watch",
})


def feature_intent(name: str, arguments: dict) -> str:
    """Intent signature for one feature tool call.

    Per-feature operations (read/update/delete/pipeline) collapse to
    ``feature:<feature_id>``: repeated calls against the same feature
    are the same intent regardless of the other arguments. Listing
    operations (list/create) collapse to
    ``feature:list:<status-or-filter>`` where the filter is the first of
    ``status`` or ``title`` present, or ``all`` when none is given.
    """
    if name in FEATURE_CARD_TOOLS:
        feature_id = str(arguments.get("feature_id", "")).strip()
        return f"feature:{feature_id or 'unknown'}"
    if name == "pipeline_events":
        # The transcript is scoped to one run/step, not a feature id.
        run_id = str(arguments.get("run_id", "")).strip()
        step_id = str(arguments.get("step_id", "")).strip()
        return f"pipeline_events:{run_id or 'unknown'}:{step_id or 'unknown'}"
    for key in ("status", "title"):
        value = str(arguments.get(key, "")).strip()
        if value:
            return f"feature:list:{value}"
    return "feature:list:all"


def board_intent(name: str, arguments: dict) -> str:
    """Intent signature for one board tool call.

    Per-goal operations (read/update/delete/move/history/tag/link/
    comment/watch) collapse to ``goal:<goal_id>``: repeated calls
    against the same goal are the same intent regardless of the other
    arguments. Listing operations (list/create/query/stats/search/events)
    collapse to ``board:list:<column-or-filter>`` where the filter is the
    first of ``column``, ``tag``, ``query``, or ``search`` present, or
    ``all`` when none is given.
    """
    if name in GOAL_CARD_TOOLS:
        goal_id = str(arguments.get("goal_id", "")).strip()
        return f"goal:{goal_id or 'unknown'}"
    for key in ("search", "query", "tag", "column"):
        value = str(arguments.get(key, "")).strip()
        if value:
            return f"board:list:{value}"
    return "board:list:all"
