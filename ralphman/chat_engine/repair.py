#!/usr/bin/env python3
"""Turn-start repair of dangling (orphaned) non-watch tool calls.

A well-formed transcript never carries a ``tool_calls`` entry without a
matching ``tool`` result — OpenAI-compatible endpoints reject an
assistant message whose announced calls are not all answered. A user
Stop between persisting the announced assistant message and running the
batch (the per-call cancel check) is the deterministic producer: the
calls were persisted before the batch ran, the cancel path never
persisted results for them, and the shape survives across turns until
repaired. Any other leak path (a crashed worker, a lost shutdown
generation) leaves the same shape behind.

:func:`repair_orphan_tool_calls` runs once at turn start, before the
first model call: every dangling non-watch call is answered with a
cancellation placeholder result and the placeholder is persisted
through the same ``add_message`` path as every other message. Watch
calls are never touched — a dangling watch call is the parking signal
the dispatcher answers with the real result.
"""

from __future__ import annotations

import logging
import os
import sys

_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from .context import _orphan_tool_calls

logger = logging.getLogger("ralphman.chat_engine.repair")

#: The persisted placeholder result for a call that was announced but
#: never executed. Wording matters to the model: it must read as a
#: deliberate system cancellation, not a tool failure to retry.
ORPHAN_CALL_RESULT = (
    "cancelled: this call was stopped by the user before it ran and "
    "will not be executed. Do not retry it; continue from here."
)


def repair_orphan_tool_calls(store, chat_id: str, history: list[dict]) -> int:
    """Persist placeholder results for orphaned tool calls.

    Finds every dangling non-watch ``tool_calls`` entry in ``history``
    and persists one ``tool``-role message per call id, carrying
    :data:`ORPHAN_CALL_RESULT`. Returns the number of placeholders
    persisted. Watch calls are left dangling (the parking signal).
    The stored transcript is never edited in place — the repair is
    append-only, so a repaired history stays a valid transcript and
    the repair survives restarts.
    """
    orphans = _orphan_tool_calls(history)
    if not orphans:
        return 0
    repaired = 0
    for call in orphans:
        call_id = call.get("id")
        name = (call.get("function") or {}).get("name", "?")
        store.add_message(chat_id, "tool", ORPHAN_CALL_RESULT,
                          tool_call_id=call_id)
        repaired += 1
        # Unexpected shape in a transcript: the repair keeps the chat
        # usable, but the leak path deserves a warning record with the
        # identifying ids (logging discipline).
        logger.warning(
            "chat %s: repaired orphan tool call %s (%s) before turn start",
            chat_id, call_id, name)
    return repaired
