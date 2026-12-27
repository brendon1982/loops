#!/usr/bin/env python3
"""Canonical log-event wire model and the per-storage adapters.

Two log surfaces read loop events from two storages that historically
spoke different wire dialects: the goal-DB rows (engine naming, nested
payload, OpenAI-shaped tool calls) and the ``.ralph`` JSONL projection
written by :mod:`ralphman.log_exporter` (old-loop naming,
OpenAI-shaped calls). The goal DB is the source of truth; the JSONL is
a generated projection of it.

This module defines ONE canonical wire model — the engine shape — and
one adapter per storage backend. Consumers (the board API's
``card_events`` endpoint, the runs API's ``read_run_iteration``) fold
their storage format into the canonical shape once, so the shared JS
renderer sees a single dialect and cannot tell (or care) which storage
an event came from.

Canonical event
---------------

::

    {"seq": <int|None>, "iteration": <int>, "kind": "model_message",
     "step": <int|None>, "payload": {...}, "created": <float|None>}

* ``kind`` uses engine naming: ``model_message``, ``tool_call``,
  ``tool_result``, ``iteration_start``, ``iteration_end``,
  ``progress_phase``, ``complete``,
  ``blocked``, ``error``, ``stopped``, ``step_limit``,
  ``max_iterations``, the note kinds, ... Older exports may carry
  historical kinds the engine no longer emits; readers tolerate them.
* ``payload`` is a flat dict: ``content``, ``tool_calls`` (flat call
  dicts ``{"name", "arguments"}`` — ``arguments`` is a JSON string,
  ``command`` when the kind carries one), ``usage``, ``name``,
  ``command``, ``result``, ``exit_code``, ...
* ``seq`` and ``created`` are ``None`` for runs-sourced events (the
  JSONL projection has neither); ``step`` is nullable too.

The dedupe policy encoded here (and honoured by the shared renderer):
a tool call renders once, from the ``model_message`` event's embedded
``tool_calls``. A standalone ``tool_call`` row is kept in the wire
model (event plumbing — the SSE channel, the thinking indicator —
keys on it) but the renderer skips it, mirroring the log exporter,
which folds ``tool_call`` into the ``assistant`` line's calls and
never emits it separately.
"""

from __future__ import annotations

import json

#: The legacy JSONL event name for what the engine calls
#: ``model_message`` (the exporter renames it on the way out).
_LEGACY_ASSISTANT = "assistant"


def flat_tool_call(call: dict) -> dict:
    """Normalize one tool call into the flat canonical shape.

    Accepts both dialects the storages carry — the OpenAI-shaped
    ``{"function": {"name", "arguments"}}`` and an already-flat
    ``{"name", "arguments"}`` — and returns
    ``{"name": str, "arguments": str}`` with ``arguments`` serialized
    to a JSON string. Unknown extra keys are dropped: the canonical
    call carries exactly the name and the arguments.
    """
    function = call.get("function") or {}
    name = call.get("name") or function.get("name") or ""
    arguments = call.get("arguments")
    if arguments is None:
        arguments = function.get("arguments", "{}")
    if not isinstance(arguments, str):
        arguments = json.dumps(arguments, ensure_ascii=False)
    return {"name": name, "arguments": arguments}


def _flatten_payload(payload: dict) -> dict:
    """Normalize a goal-DB payload dict into the canonical flat shape.

    ``model_message`` payloads carry the turn's tool calls in OpenAI
    shape; they are flattened so every consumer speaks one call shape.
    Every other payload is already flat (``content``, ``name``,
    ``command``, ``result``, ``exit_code``, ...) and passes through.
    """
    flat = dict(payload or {})
    calls = flat.get("tool_calls")
    if isinstance(calls, list):
        flat["tool_calls"] = [flat_tool_call(c) for c in calls
                              if isinstance(c, dict)]
    return flat


def canonical_event_row(row: dict) -> dict:
    """Convert one goal-DB ``events`` row to the canonical wire model.

    ``row`` is the raw dict from the ``events`` table (``seq``,
    ``run_id``, ``iteration``, ``kind``, ``step``, ``payload`` as a
    JSON string or parsed dict, ``created``). ``payload`` is parsed
    and flattened; ``seq``/``run_id``/``created`` are kept as the row
    carries them (``run_id`` is None for pre-identity legacy rows).
    """
    payload = row.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload) if payload else {}
        except ValueError:
            payload = {"raw": payload}
    elif payload is None:
        payload = {}
    elif not isinstance(payload, dict):
        payload = {"raw": payload}
    return {
        "seq": row.get("seq"),
        "run_id": row.get("run_id"),
        "iteration": row.get("iteration"),
        "kind": row.get("kind"),
        "step": row.get("step"),
        "payload": _flatten_payload(payload),
        "created": row.get("created"),
    }


def canonical_jsonl_event(line: dict, iteration: int | None = None) -> dict:
    """Convert one ``.ralph`` JSONL event line to the canonical model.

    ``line`` is a parsed JSONL object (old-loop naming, OpenAI-shaped
    calls); ``iteration`` is the iteration whose file the line came
    from, used when the line itself carries no ``iteration`` key.

    * ``assistant`` becomes ``model_message``: the top-level
      ``content`` / ``tool_calls`` / ``usage`` lift into ``payload``
      and each ``{function: {name, arguments}}`` call is flattened;
    * every other event keeps its engine-named kind (the exporter
      writes non-assistant kinds through unchanged) with its remaining
      top-level keys lifted into ``payload``;
    * a line that could not be parsed arrives as
      ``{"event": "parse_error", "line": <raw text>}`` and becomes an
      ``error`` event carrying the raw line.

    ``seq`` and ``created`` are always ``None``: the JSONL projection
    has neither.
    """
    kind = line.get("event")
    step = line.get("step")
    line_iteration = line.get("iteration")
    if kind == "parse_error":
        return {
            "seq": None,
            "iteration": line_iteration if line_iteration is not None
            else iteration,
            "kind": "error",
            "step": step,
            "payload": {
                "error": "Could not parse event line: %s"
                % line.get("line", ""),
            },
            "created": None,
        }
    meta = {"event", "iteration", "step"}
    payload = {key: value for key, value in line.items()
               if key not in meta}
    if kind == _LEGACY_ASSISTANT:
        kind = "model_message"
        calls = payload.get("tool_calls")
        if isinstance(calls, list):
            payload["tool_calls"] = [flat_tool_call(c) for c in calls
                                     if isinstance(c, dict)]
    return {
        "seq": None,
        "iteration": line_iteration if line_iteration is not None
        else iteration,
        "kind": kind,
        "step": step,
        "payload": payload,
        "created": None,
    }
