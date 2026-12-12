"""The feature pipeline visibility tools: ``feature_pipeline`` and
``pipeline_events`` (goal 25).

The chat tool set previously could not see a feature's review pipeline
at all — only the HTTP API could (``GET /api/board/features/<id>/pipeline``
plus the ``pipeline_step_events`` endpoint). These two tools mirror that
data for the chat bot:

* ``feature_pipeline`` — one feature's pipeline runs (round, status,
  outcome, timestamps) with each run's steps (name, status, tokens,
  steps, error) and the proposals recorded for that run (title, status,
  materialized card id). A ``runs_limit`` knob keeps a long history
  bounded (the ``history_limit`` convention from ``goal_read`` /
  ``feature_read``).
* ``pipeline_events`` — one pipeline step's event transcript, paged by
  ``after`` (a seq high-water mark) exactly like ``goal_events`` and the
  API's ``pipeline_step_events``.

Read-only contract
------------------

Neither tool ever mutates a database. The run/step/proposal rows are
read through the ``BoardStore`` accessors; the event transcript is read
straight from board.db's ``pipeline_events`` table through
``tools.sqlite_conn.connect(path, mode="readonly")``.

Registration
------------

The ``TOOL_SPEC``s are appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Like the other feature tools, these are chat-only
and never registered for the loops.
"""

from __future__ import annotations

from tools import sqlite_conn
from tools.board_insight.events import _fmt_payload
from tools.feature_tools import _fmt_time, _positive_int

#: Default and maximum number of pipeline runs feature_pipeline returns.
DEFAULT_RUNS_LIMIT = 10
MAX_RUNS_LIMIT = 50

#: Default and maximum number of events pipeline_events returns.
DEFAULT_EVENTS_LIMIT = 100
MAX_EVENTS_LIMIT = 500

TOOL_NAME_PIPELINE = "feature_pipeline"
TOOL_NAME_EVENTS = "pipeline_events"


# -- specs -------------------------------------------------------------------

TOOL_SPEC_PIPELINE = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_PIPELINE,
        "description": (
            "Read one feature's review pipeline: its runs (round, "
            "status, outcome, started/finished) with each run's steps "
            "(name, status, tokens, steps, error) and the proposals "
            "recorded for that run (title, status, materialized card "
            "id). Runs are returned newest first; use runs_limit to "
            "bound a long history. Use pipeline_events for one step's "
            "event transcript."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id (required).",
                },
                "runs_limit": {
                    "type": "integer",
                    "description": (
                        "Maximum number of recent runs to return "
                        "(default 10, max 50)."
                    ),
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_EVENTS = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_EVENTS,
        "description": (
            "Read one pipeline step's event transcript (paged, oldest "
            "first). Events carry seq, iteration, kind, step, payload "
            "(parsed JSON when valid, raw text otherwise), and created "
            "timestamp. Pass the last seq back as 'after' to resume."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "run_id": {
                    "type": "integer",
                    "description": "The pipeline run id (required).",
                },
                "step_id": {
                    "type": "integer",
                    "description": (
                        "The step whose transcript to read (required; "
                        "step ids come from feature_pipeline)."
                    ),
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
            },
            "required": ["run_id", "step_id"],
            "additionalProperties": False,
        },
    },
}

#: The two pipeline tool specs, in tool order.
FEATURE_PIPELINE_TOOL_SPECS = [
    TOOL_SPEC_PIPELINE,
    TOOL_SPEC_EVENTS,
]


# -- validation helpers --------------------------------------------------------

def _positive_int_or_error(value, name: str, maximum: int):
    """Validate a required positive int argument; (value, error)."""
    number, error = _positive_int(value, name, maximum)
    if error is None and number is None:
        return None, f"error: {name} is required"
    return number, error


def _non_negative_int(value, name: str):
    """Validate an optional non-negative int argument; (value, error)."""
    if value is None:
        return None, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 0:
        return None, f"error: {name} must not be negative"
    return number, None


def _bounded_int(value, name: str, default: int, maximum: int):
    """Validate an optional limit argument; (value, error)."""
    number, error = _non_negative_int(value, name)
    if error:
        return None, error
    if number is None:
        return default, None
    if number == 0:
        return 0, None
    return min(number, maximum), None


# -- formatting helpers --------------------------------------------------------

def _fmt_step_line(step: dict) -> str:
    """One pipeline step as a compact line."""
    return (
        "    - id=%s name=%r status=%s tokens=%s steps=%s error=%s "
        "started=%s finished=%s" % (
            step["id"], step["name"], step["status"] or "-",
            step["tokens"] if step["tokens"] is not None else "-",
            step["steps"] if step["steps"] is not None else "-",
            step["error"] or "-",
            _fmt_time(step["started"]) or "-",
            _fmt_time(step["finished"]) or "-",
        ))


def _fmt_proposal_line(proposal: dict) -> str:
    """One proposal as a compact line."""
    return (
        "    - id=%s title=%r status=%s card=%s" % (
            proposal["id"], proposal["title"], proposal["status"],
            proposal["materialized_card_id"] or "-",
        ))


# -- the tools ------------------------------------------------------------------

def feature_pipeline(store, feature_id: str, runs_limit: int = None) -> str:
    """One feature's pipeline runs (newest first) with steps + proposals."""
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"
    runs_limit, error = _positive_int(runs_limit, "runs_limit",
                                      MAX_RUNS_LIMIT)
    if error:
        return error
    if runs_limit is None:
        runs_limit = DEFAULT_RUNS_LIMIT
    try:
        feature = store.get_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    try:
        runs = store.list_pipeline_runs(feature_id)
        proposals = store.list_proposals(feature_id=feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    total = len(runs)
    shown = list(reversed(runs))[:runs_limit]
    lines = ["pipeline for feature %s (%r): %d run(s), showing %d "
             "(newest first)" % (feature_id, feature["title"], total,
                                 len(shown))]
    if not shown:
        lines.append("  (no pipeline runs)")
        return "\n".join(lines)
    for run in shown:
        lines.append(
            "  - run id=%s round=%s status=%s outcome=%s started=%s "
            "finished=%s" % (
                run["id"], run["round"], run["status"] or "-",
                run["outcome"] or "-",
                _fmt_time(run["started"]) or "-",
                _fmt_time(run["finished"]) or "-",
            ))
        try:
            steps = store.list_pipeline_steps(run["id"])
        except Exception as exc:  # noqa: BLE001 — degrade to a tool result
            return "error: %s: %s" % (type(exc).__name__, exc)
        if steps:
            lines.extend(_fmt_step_line(step) for step in steps)
        else:
            lines.append("    (no steps)")
        run_proposals = [p for p in proposals if p["run_id"] == run["id"]]
        if run_proposals:
            lines.extend(_fmt_proposal_line(p) for p in run_proposals)
    if total > len(shown):
        lines.append("... %d more run(s) not shown (runs_limit=%d)"
                     % (total - len(shown), runs_limit))
    return "\n".join(lines)


def pipeline_events(store, run_id, step_id, after: int = None,
                    limit: int = None) -> str:
    """One pipeline step's event transcript, paged by seq."""
    run_id, error = _positive_int_or_error(run_id, "run_id", 2 ** 62)
    if error:
        return error
    step_id, error = _positive_int_or_error(step_id, "step_id", 2 ** 62)
    if error:
        return error
    after, error = _non_negative_int(after, "after")
    if error:
        return error
    if after is None:
        after = 0
    limit, error = _bounded_int(limit, "limit", DEFAULT_EVENTS_LIMIT,
                                MAX_EVENTS_LIMIT)
    if error:
        return error

    try:
        run = store.get_pipeline_run(run_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    if run is None:
        return "error: pipeline run not found: %s" % run_id
    try:
        steps = store.list_pipeline_steps(run_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    step = next((s for s in steps if s["id"] == step_id), None)
    if step is None:
        return "error: pipeline step not found: %s (run %s)" % (
            step_id, run_id)

    try:
        conn = sqlite_conn.connect(store.board_path, mode="readonly")
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM pipeline_events "
            "WHERE step_id = ? AND seq > ?", (step_id, after)).fetchone()[0]
        rows = conn.execute(
            "SELECT seq, iteration, kind, step, payload, created "
            "FROM pipeline_events WHERE step_id = ? AND seq > ? "
            "ORDER BY seq LIMIT ?",
            (step_id, after, limit)).fetchall()
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    finally:
        conn.close()

    lines = ["events for run %s step %s (%r): %d matching, showing %d "
             "(seq order, after=%s)" % (run_id, step_id, step["name"],
                                        total, len(rows), after)]
    if not rows:
        lines.append("  (no events)")
        return "\n".join(lines)
    for row in rows:
        lines.append(
            "  - seq=%s iteration=%s kind=%s step=%s created=%s payload=%s"
            % (row["seq"],
               row["iteration"] if row["iteration"] is not None else "-",
               row["kind"] or "-",
               row["step"] if row["step"] is not None else "-",
               _fmt_time(row["created"]),
               _fmt_payload(row["payload"])))
    if total > len(rows):
        lines.append("... %d more event(s) not shown (limit=%d)"
                     % (total - len(rows), limit))
    return "\n".join(lines)
