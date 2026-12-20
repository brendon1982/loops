#!/usr/bin/env python3
"""Watch-parking metadata: the ``watch_parked`` event payload.

A chat turn parks when the assistant announces watch tool calls: the
calls execute (the subscription registers) but the turn ends without
another model call — the waiting state is the dangling watch call in
the persisted history. The ``watch_parked`` event lets the client show
a waiting banner without a refetch; this module builds that event's
payload from the stored history. Extracted from :mod:`turn` (the
turn loop's remaining concern is the model/tool loop itself).
"""

from __future__ import annotations

import json
import logging

from .park import SUBAGENT_TOOL_NAME, dangling_parkable_calls
from .park import dangling_watch_calls

logger = logging.getLogger("ralphman.chat_engine.watch")


def _watch_parked_payload(chat_id: str, history: list[dict]) -> dict:
    """The ``watch_parked`` payload: what the parked turn is waiting for.

    Reads the dangling watch call from the persisted history (the same
    shape :mod:`chat_api_watch`'s pending guard uses) and parses its
    arguments into structured fields the client can render. Degrades
    gracefully: an unreadable history or unparseable arguments yield
    placeholder values — the park itself already happened, and the
    banner must not lose the event over metadata.
    """
    payload = {"chatId": chat_id, "name": "watch", "target": "?",
               "until": "?"}
    try:
        # The parkable seam (N dangling calls accepted); the payload
        # today describes the first one — the generalized multi-call
        # payload shape is a later concern, the seam is not.
        dangling = dangling_watch_calls(history)
    except Exception:  # noqa: BLE001 - metadata must never break the park
        logger.debug("watch-parked inspection failed for chat %s",
                     chat_id, exc_info=True)
        return payload
    if not dangling:
        return payload
    call = dangling[0]
    function = call.get("function") or {}
    payload["name"] = function.get("name", "watch")
    try:
        arguments = json.loads(function.get("arguments") or "{}")
    except (TypeError, ValueError):
        arguments = {}
    if isinstance(arguments, dict):
        payload["target"] = (arguments.get("goal_id")
                             or arguments.get("feature_id") or "?")
        payload["until"] = (arguments.get("until") or "?")
    return payload


def _parked_events(chat_id: str, history: list[dict]) -> list[tuple]:
    """The parked-turn events: ``(event_name, payload)`` per family.

    The turn parks on the set of dangling parkable calls; the client
    keys its waiting banner on the family. A dangling subagent call
    fires ``subagent_parked`` (the subagent delivery answers it);
    dangling watch calls fire ``watch_parked`` as before. A batch
    with both fires both events. Degrades to no events on an
    unreadable history — the park itself already happened.
    """
    try:
        dangling = dangling_parkable_calls(history)
    except Exception:  # noqa: BLE001 - metadata must never break the park
        logger.debug("parked-turn inspection failed for chat %s",
                     chat_id, exc_info=True)
        return []
    events = []
    if any(_call_tool_name(call) == SUBAGENT_TOOL_NAME for call in dangling):
        events.append(("subagent_parked", {"chatId": chat_id}))
    if any(_call_tool_name(call) != SUBAGENT_TOOL_NAME
           for call in dangling):
        events.append(("watch_parked", _watch_parked_payload(
            chat_id, history)))
    return events


def _call_tool_name(call: dict) -> str:
    return str((call.get("function") or {}).get("name") or "")
