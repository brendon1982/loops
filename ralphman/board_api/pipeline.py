"""Pipeline endpoints for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith (goal 16):
read-only views over the pipeline storage (goal 13) — the feature's
runs with their steps and proposals, and one step's event transcript.
Live updates ride the ``feature-<id>`` SSE channel (see
:func:`~ralphman.board_api._common._publish_pipeline` and the
coordinator's publish hooks).
"""

from __future__ import annotations

import json

import paths

from ._common import sqlite_conn, validate_feature_id


def _pipeline_step_payload(store, step: dict) -> dict:
    """One ``pipeline_steps`` row as the API's step shape.

    ``tokens`` is the step's agent run's summed token usage (prompt +
    completion across every model call), or ``None`` when the endpoint
    reported no usage (goal 65). It is never an iteration count.
    """
    return {
        "id": step["id"],
        "name": step["name"],
        "status": step["status"],
        "started": step["started"],
        "finished": step["finished"],
        "tokens": step["tokens"],
        "steps": step["steps"],
        "error": step["error"],
    }


def _pipeline_proposal_payload(proposal: dict) -> dict:
    """One ``goal_proposals`` row as the API's proposal shape."""
    return {
        "id": proposal["id"],
        "run_id": proposal["run_id"],
        "title": proposal["title"],
        "body": proposal["body"],
        "rationale": proposal["rationale"],
        "status": proposal["status"],
        "created": proposal["created"],
        "materialized_card_id": proposal["materialized_card_id"],
    }


def feature_pipeline(feature_id: str) -> dict:
    """The feature's pipeline: runs (newest first) with steps + proposals.

    Each run carries its steps in execution order (name, status,
    timestamps, tokens, steps, error) and the proposals recorded for
    that run (title, body, rationale, status, materialized card id).
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    store.get_feature(feature_id)  # FeatureNotFoundError -> 404
    proposals = store.list_proposals(feature_id=feature_id)
    runs = []
    for run in reversed(store.list_pipeline_runs(feature_id)):
        entry = {
            "id": run["id"],
            "round": run["round"],
            "status": run["status"],
            "started": run["started"],
            "finished": run["finished"],
            "outcome": run["outcome"],
            "steps": [_pipeline_step_payload(store, step)
                      for step in store.list_pipeline_steps(run["id"])],
            "proposals": [_pipeline_proposal_payload(proposal)
                          for proposal in proposals
                          if proposal["run_id"] == run["id"]],
        }
        runs.append(entry)
    return {"featureId": feature_id, "runs": runs}


def pipeline_step_events(run_id: int, step_id: int, after_seq: int = 0,
                         limit: int = 200) -> dict:
    """One pipeline step's event transcript, paged (same shape as goal events).

    The rows live in board.db's ``pipeline_events`` table (goal 13);
    ``seq`` is the table's global autoincrement key, so paging by
    ``after_seq`` works exactly like the goal-DB event endpoint. A
    missing run or step is a 404 (ValueError -> 404 in the router).
    """
    store = paths.get_board_store()
    run = store.get_pipeline_run(int(run_id))
    if run is None:
        raise ValueError("Pipeline run not found: %s" % run_id)
    steps = store.list_pipeline_steps(int(run_id))
    if not any(step["id"] == int(step_id) for step in steps):
        raise ValueError("Pipeline step not found: %s" % step_id)
    conn = sqlite_conn.connect(paths.BOARD_DB_FILE, mode="reader")
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM pipeline_events WHERE step_id = ? AND seq > ? "
                "ORDER BY seq",
                (int(step_id), after_seq)).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM pipeline_events WHERE step_id = ? AND seq > ? "
                "ORDER BY seq LIMIT ?",
                (int(step_id), after_seq, limit)).fetchall()
    finally:
        conn.close()
    events = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except ValueError:
            payload = {"raw": row["payload"]}
        events.append({
            "seq": row["seq"],
            "iteration": row["iteration"],
            "kind": row["kind"],
            "step": row["step"],
            "payload": payload,
            "created": row["created"],
        })
    last_seq = events[-1]["seq"] if events else after_seq
    return {"runId": int(run_id), "stepId": int(step_id),
            "afterSeq": after_seq, "lastSeq": last_seq, "events": events}