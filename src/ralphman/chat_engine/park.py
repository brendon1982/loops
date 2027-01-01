#!/usr/bin/env python3
"""The parkable-call seam: which tool calls park the turn.

"Watching" is the current parkable behavior, generalized as a seam:
:data:`PARKABLE_TOOL_NAMES` is the registry of tool names whose calls
park the turn — the turn ends with the call dangling in the persisted
history until a delivery answers it with the real result. Watch tools
are the registry's current members; the registry is the single place
consumers ask about parkability, so a future parkable tool joins here
and every consumer follows without further changes.

The history helpers operate on the SET of dangling parkable calls
(N per chat, not just the first):

* :func:`dangling_parkable_calls` — every dangling parkable call;
* :func:`dangling_watch_calls` — the watch-only subset (the watch
  consumers' existing vocabulary; identical shape and order).

The chat engine's other park consumers import from here:
:mod:`~ralphman.chat_engine.tool_batch` (the park decision),
:mod:`~ralphman.chat_engine.watch` (the ``watch_parked`` payload),
:mod:`~ralphman.chat_engine.repair` (the orphan guard ignores
parkable calls), and the watch dispatcher / queue dispatch deferral
(through :mod:`~ralphman.chat_engine.context`'s re-exports).
"""

from __future__ import annotations

#: The tool names that park the turn: a call to one of these tools
#: starts deferred work (a watch subscription or a subagent run) and
#: the turn ends with the call dangling until its delivery appends
#: the real result. The registry the whole park seam keys on — new
#: parkable tools join here and every consumer (park decision,
#: delivery, cancel, deferral) follows.
PARKABLE_TOOL_NAMES = ("goal_watch", "feature_watch", "subagent")

#: The subagent tool name — the registry member whose park the
#: delivery (:mod:`ralphman.subagent.parking`) and the ``subagent_parked``
#: event key on.
SUBAGENT_TOOL_NAME = "subagent"

#: The watch tools — the registry's current members. Kept as the
#: watch vocabulary the dispatcher, replay inference, and cancel
#: path use (they key on the subscription family, not on
#: parkability generally).
#: Frozen so a later edit of PARKABLE_TOOL_NAMES cannot retroactively
#: widen the watch vocabulary (watch semantics are the family key).
WATCH_TOOL_NAMES = ("goal_watch", "feature_watch")


def is_parkable_tool(name) -> bool:
    """Whether ``name`` is registered as a parkable tool."""
    return name in PARKABLE_TOOL_NAMES


def is_watch_tool(name) -> bool:
    """Whether ``name`` is a watch tool (the parking trigger)."""
    return name in WATCH_TOOL_NAMES


def _answered_call_ids(history: list[dict]) -> set:
    """The set of tool-call ids answered by a ``tool``-role result."""
    answered = set()
    for message in history:
        if message.get("role") == "tool":
            tool_call_id = message.get("tool_call_id")
            if tool_call_id is not None:
                answered.add(str(tool_call_id))
    return answered


def dangling_calls(history: list[dict]) -> list[dict]:
    """Every tool call in ``history`` whose result never landed.

    Returns the call dicts (each with its ``id``) from all assistant
    messages that have no matching ``tool``-role result. Parkable
    calls among them are the parking signal (see
    :func:`dangling_parkable_calls`); the rest are orphans — the turn
    that announced them never persisted their results (a cancellation
    mid-batch, a crashed worker).
    """
    answered = _answered_call_ids(history)
    dangling = []
    for message in history:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            call_id = call.get("id")
            if not call_id:
                continue
            if str(call_id) in answered:
                continue
            dangling.append(call)
    return dangling


def dangling_parkable_calls(history: list[dict]) -> list[dict]:
    """Every dangling parkable call in ``history`` — the parking set.

    Returns the list of call dicts (each with its ``id``) from *all*
    assistant messages whose ``tool_calls`` entry names a registered
    parkable tool (see :data:`PARKABLE_TOOL_NAMES`) and has no
    matching ``tool``-role result yet. An empty list means the chat
    is not parked. Every assistant message is considered, not just
    the last: several parkable calls may be parked across turns (the
    engine parks one turn per call, and a queued delivery appends
    results after all parked calls), and the chat stays parked until
    *none* remain.
    """
    return [call for call in dangling_calls(history)
            if is_parkable_tool((call.get("function") or {}).get("name", ""))]


def dangling_watch_calls(history: list[dict]) -> list[dict]:
    """Every dangling watch call in ``history`` (watch-only subset).

    The watch consumers' vocabulary over :func:`dangling_parkable_calls`:
    the dangling calls whose name is a watch tool. Identical shape
    and order to the parkable set while watch tools are the registry's
    only members.
    """
    return [call for call in dangling_calls(history)
            if is_watch_tool((call.get("function") or {}).get("name", ""))]


def orphan_tool_calls(history: list[dict]) -> list[dict]:
    """Non-parkable dangling tool calls: the transcript-repair candidates.

    The complement of :func:`dangling_parkable_calls` over
    :func:`dangling_calls`: a dangling call to a tool that never
    parks the turn. A well-formed history never contains one — the
    batch executor persists a result for every non-parkable call, and
    the cancel path persists interruption placeholders for every
    announced call a cancelled batch never answered. A leak path that
    still produces this shape (a crash mid-cancel, a lost shutdown
    generation) is repaired by the turn-start guard before the first
    model call: an unrepaired orphan makes every later API view
    malformed.
    """
    return [call for call in dangling_calls(history)
            if not is_parkable_tool((call.get("function") or {}).get("name", ""))]
