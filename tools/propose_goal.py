"""The ``propose_goal`` tool: the consolidation agent's only write path.

The consolidation agent (goal 14) runs with the review registry plus
this one tool (see ``tools/consolidation_registry.py``). It never sees
the board: the feature and run it proposes for are bound by the
coordinator through the ``feature_id`` / ``run_id`` arguments the
coordinator injects into every call (the agent's model never supplies
them — the tool validates that they are present and consistent).

Each call inserts one ``goal_proposals`` row (status ``proposed``)
bound to the feature and the current pipeline run. Materialization
into goal cards is the coordinator's job after consolidation finishes
(this tool only records the proposal).

Registration
------------

The ``TOOL_SPEC`` is appended to the consolidation registry's ``TOOLS``
list; dispatch and labelling live in ``tools/core.py``. The tool is
registered ONLY in the consolidation registry — never in the review,
chat, or loop registries.
"""

from __future__ import annotations

TOOL_NAME = "propose_goal"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Propose one follow-up goal for the feature under review. "
            "Call this once per concrete follow-up goal the review "
            "found; the proposal is recorded and materialized as a "
            "goal card after the review round. Do not call this when "
            "the round is clean."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Short goal title (one line).",
                },
                "body": {
                    "type": "string",
                    "description": "The goal text: what to do and why.",
                },
                "rationale": {
                    "type": "string",
                    "description": "Why the review found this necessary.",
                },
            },
            "required": ["title", "body", "rationale"],
        },
    },
}


def propose_goal(store, arguments: dict, *,
                 feature_id: str = None, run_id: int = None) -> str:
    """Record one consolidation proposal; returns a model-visible string.

    ``feature_id`` / ``run_id`` are the coordinator-bound context (the
    agent never sees them). ``arguments`` carries the model-supplied
    ``title`` / ``body`` / ``rationale``. Errors are always
    ``error: ...`` strings; no exception escapes.
    """
    if feature_id is None or run_id is None:
        return ("error: propose_goal is not bound to a feature/run in "
                "this context")
    title = str(arguments.get("title") or "").strip()
    if not title:
        return "error: title must not be empty."
    body = str(arguments.get("body") or "")
    rationale = str(arguments.get("rationale") or "")
    try:
        store.get_feature(feature_id)  # existence check
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return "error: %s: %s" % (type(exc).__name__, exc)
    try:
        proposal_id = store.record_proposal(
            feature_id, run_id, title, body=body, rationale=rationale)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return "error: %s: %s" % (type(exc).__name__, exc)
    return ("Proposed goal recorded (proposal id %d): %s. It will be "
            "materialized as a goal card after this review round."
            % (proposal_id, title))