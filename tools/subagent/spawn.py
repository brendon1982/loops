#!/usr/bin/env python3
"""The ``subagent`` tool: spawn a subagent run from a chat turn.

The spawn tool is the chat registry's deferred-work entry point: like
``goal_watch``'s register-and-return contract, the call parks the turn
(the batch executor's park decision keys on the parkable registry) and
the real tool result arrives later — one digest per call, appended by
the delivery layer (:mod:`ralphman.subagent.parking`) when the last
run of the parked batch settles.

The implementation is create-and-enqueue:

* the run record is created in the chat store (status ``running``, the
  brief stored verbatim, the parked call's ``tool_call_id`` stamped so
  delivery can match results back to this call, the validated absolute
  ``workspace`` scope persisted on the run);
* one ``subagent.job`` row is published on the durable topic
  (:mod:`ralphman.subagent.queue`) carrying only the run id — the
  worker resolves everything else from the persisted record, including
  the workspace: the run executes against its STORED scope, never the
  spawning chat's scope and never the server default.

The mandatory ``workspace`` argument is validated before anything is
created (required, non-empty, absolute, existing, a real directory —
the same semantics as ``tools.chat_support.chat_scope``) so a bad scope never
produces a run record.

The returned string is a placeholder: it is appended to the API view
only (the parked call's persisted result is the delivery's digest),
so it never reaches the parent model — it just keeps the batch
executor's contract (every executed call yields a result string).
Errors are always ``error: ...`` strings; no exception escapes.
"""

from __future__ import annotations

from pathlib import Path

try:
    from ralphman.subagent.queue import publish_subagent_job
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from subagent.queue import publish_subagent_job

TOOL_NAME = "subagent"

#: The prefix of the placeholder result (the parked call's real
#: result is the delivery digest, appended against ``tool_call_id``).
SPAWNED_PREFIX = "subagent run started"

#: Short display-name cap for ``label`` (the run list shows it).
LABEL_MAX_CHARS = 80


def spawn_subagent(store, log, arguments: dict, *,
                   chat_id: str | None = None,
                   tool_call_id: str | None = None) -> str:
    """Create one subagent run and enqueue its worker job.

    ``store`` is the chat store and ``log`` the durable
    :class:`~ralphman.events_log.EventLog` (both injected — this
    module never reaches for production globals). ``chat_id`` is the
    chat the call came from; ``tool_call_id`` is the parked call's id
    (delivery matches the run's digest to this call with it).

    The ``workspace`` argument is the run's MANDATORY scope: the
    absolute directory path the subagent's tools operate against. It
    is validated (required, absolute, existing, a directory — the same
    error-string semantics as ``tools.chat_support.chat_scope.set_workspace_scope``)
    and the resolved absolute path is persisted on the run record, so
    the worker and recovery execute the run against the stored value —
    never the chat's scope, never the server default.

    Returns the confirmation string (placeholder result) or an
    ``error: ...`` string.
    """
    if not chat_id:
        return "error: no chat context for a subagent spawn"
    brief = str(arguments.get("brief") or "").strip()
    if not brief:
        return "error: brief is required"
    raw_workspace = str(arguments.get("workspace") or "").strip()
    if not raw_workspace:
        return "error: workspace is required"
    candidate = Path(raw_workspace)
    if not candidate.is_absolute():
        return "error: workspace must be absolute: %s" % raw_workspace
    if not candidate.exists():
        return "error: workspace does not exist: %s" % raw_workspace
    if not candidate.is_dir():
        return "error: workspace is not a directory: %s" % raw_workspace
    workspace = str(candidate)
    label = arguments.get("label")
    label = str(label).strip()[:LABEL_MAX_CHARS] if label else None
    run = store.create_subagent_run(
        chat_id, brief, tool_call_id=tool_call_id, label=label,
        workspace=workspace)
    publish_subagent_job(log, run["id"])
    return "%s (run id: %s)." % (SPAWNED_PREFIX, run["id"])
