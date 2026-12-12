"""The feature re-run tool: ``feature_rerun_pipeline``.

A feature can end up stranded in ``reviewing`` with no pipeline ever
running: a crash mid-pipeline (startup recovery fails the stale run and
flags the feature, but a partial pipeline is never auto-re-run — the
user decides) or a hiccuped best-effort ``feature.reviewable`` publish.
The dead-end is total: the completion guard refuses while the latest
run is ``failed``, and the ``reviewing`` status blocks the scheduler
queue.

This tool is the user's escape hatch. It publishes the
``feature.reviewable`` handoff event through the same contract the
rollup hook uses (``ralphman/coordinator/publishing.py``), clears the
recovery flag (``needs_attention`` plus the trailing ``[attention] ...``
note the coordinator appends), and lets the pipeline consumer pick the
event up on its next poll. Nothing re-triggers automatically: the user
always decides.

Each tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

Registration
------------

The ``TOOL_SPEC`` is appended to the chat registry's ``TOOLS`` list
(``tools/chat_registry.py``); dispatch and labelling live in
``tools/core/board_dispatch.py``. Like the other feature tools, this is
chat-only and never registered for the loops.
"""

from __future__ import annotations

try:
    from ralphman import events_log
    from events_log import contract
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import events_log
    from events_log import contract

TOOL_NAME_RERUN = "feature_rerun_pipeline"

#: The feature statuses a stranded feature may sit in when the re-run
#: is accepted: ``reviewing`` (the stranded status) plus ``attention``
#: (a recovery-flagged feature — the re-run supersedes the stale
#: failure).
RERUN_ACCEPTED_STATUSES = ("reviewing", "attention")

#: The marker the coordinator's ``_note_attention`` appends to the
#: feature description; the re-run strips the note it introduces.
ATTENTION_MARKER = "[attention]"


# -- specs -------------------------------------------------------------------

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME_RERUN,
        "description": (
            "Re-queue the review pipeline for a stranded feature: a "
            "feature stuck in 'reviewing' whose pipeline never ran (a "
            "crash mid-pipeline or a failed handoff publish), or a "
            "recovery-flagged 'attention' feature. Publishes the "
            "feature.reviewable handoff event (the pipeline consumer "
            "picks it up on its next poll), clears the recovery flag, "
            "and strips the [attention] note. Refuses while a pipeline "
            "run is already in flight."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "feature_id": {
                    "type": "string",
                    "description": "The feature id (required).",
                },
            },
            "required": ["feature_id"],
            "additionalProperties": False,
        },
    },
}

#: The feature re-run tool specs, in tool order.
FEATURE_RERUN_TOOL_SPECS = [TOOL_SPEC]


# -- helpers -------------------------------------------------------------------

def _strip_attention_note(description: str) -> str:
    """Remove the trailing ``[attention] ...`` note from a description.

    The note is appended by the coordinator's ``_note_attention`` as
    ``"<description>\\n\\n[attention] <note>"``; keep everything before
    the marker and trim trailing whitespace.
    """
    description = description or ""
    index = description.find(ATTENTION_MARKER)
    if index < 0:
        return description
    return description[:index].rstrip()


# -- the tool ------------------------------------------------------------------

def feature_rerun_pipeline(store, feature_id: str) -> str:
    """Re-queue the review pipeline for a stranded feature."""
    feature_id = str(feature_id or "").strip()
    if not feature_id:
        return "error: feature_id is required"
    try:
        feature = store.get_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    status = feature["status"]
    try:
        runs = store.list_pipeline_runs(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    latest = runs[-1] if runs else None
    if latest is not None and latest["status"] == "running":
        return ("error: pipeline run %s is already in flight for "
                "feature %s; wait for it to finish before re-running"
                % (latest["id"], feature_id))

    if status not in RERUN_ACCEPTED_STATUSES:
        return ("error: feature %s is %r; only a stranded 'reviewing' "
                "feature (or a recovery-flagged 'attention' feature) "
                "can be re-run" % (feature_id, status))

    try:
        cards = store.cards_for_feature(feature_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    card_id = cards[0]["id"] if cards else None

    # The same contract the rollup hook publishes through
    # (ralphman/coordinator/publishing.py::publish_reviewable), so the
    # two paths cannot drift. Unlike the hook, a publish failure here
    # is a tool error: the re-run did not happen.
    try:
        events_log.publish(
            events_log.FEATURE_REVIEWABLE_TOPIC,
            events_log.FEATURE_REVIEWABLE_TOPIC,
            contract.make_feature_reviewable(feature_id, card_id))
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    # Clear the recovery flag and strip the coordinator's note.
    try:
        store.update_feature(feature_id, needs_attention=0)
        description = _strip_attention_note(feature["description"])
        if description != (feature["description"] or ""):
            store.update_feature(feature_id, description=description)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    return ("re-run queued for feature %s (%r): the feature.reviewable "
            "handoff event was published; the pipeline consumer will "
            "pick it up on its next poll and start a fresh review "
            "round" % (feature_id, feature["title"]))
