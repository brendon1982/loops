#!/usr/bin/env python3
"""Turn-start repair of dangling (orphaned) non-watch tool calls.

A well-formed transcript never carries a ``tool_calls`` entry without a
matching ``tool`` result — OpenAI-compatible endpoints reject an
assistant message whose announced calls are not all answered. The
cancel path persists interruption placeholders itself (see
:mod:`ralphman.chat_engine.turn`'s cancel handling), so this guard is
the REPAIR NET: any leak path that still leaves the shape behind (a
crash between the announce and the placeholder writes, a lost
shutdown generation, a transcript written by an older build) is
repaired here before the first model call.

:func:`repair_orphan_tool_calls` runs once at turn start, before the
first model call: every dangling non-watch call is answered with a
cancellation placeholder result and the placeholder is persisted
through the same ``add_message`` path as every other message. Watch
calls are never touched — a dangling watch call is the parking signal
the dispatcher answers with the real result. The wording
(:data:`ORPHAN_CALL_RESULT`) intentionally matches the cancel path's
interrupted-call placeholder family, but the repair cannot know
whether the call ran — the generic "stopped before it ran" wording is
the safer claim for a repaired orphan.
"""

from __future__ import annotations

import logging
import os
import sys

# Repo root (parent of ``src/``) holds ``tools``; ``shared`` sits under
# ``src/ralphman/``. Mirror the turn module's setup for standalone use.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
for _root in (_WORKSPACE_ROOT, os.path.join(_WORKSPACE_ROOT, "src")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from .park import orphan_tool_calls

logger = logging.getLogger("ralphman.chat_engine.repair")

#: The persisted placeholder result for a call that was announced but
#: never executed. Wording matters to the model: it must read as a
#: deliberate system cancellation of THAT execution, not a standing
#: prohibition on the tool. A blanket "do not retry" made the model
#: refuse to re-issue a genuinely-needed call later (the placeholder is
#: bound to this call_id, but the model reads it as a rule about the
#: tool), so the text states the fact and leaves future calls open.
ORPHAN_CALL_RESULT = (
    "cancelled: this call was stopped by the user before it ran and "
    "did not execute. This only cancelled this one call; if the user "
    "asks for it again, you may make it normally."
)

#: The persisted placeholder result for a call that WAS running when
#: the user stopped the turn: the tool was interrupted mid-execution
#: (e.g. its subprocess killed), so it produced no real result. As with
#: ORPHAN_CALL_RESULT, the text cancels only this execution and must not
#: read as a standing prohibition on re-issuing the call later.
INTERRUPTED_CALL_RESULT = (
    "cancelled: this call was interrupted mid-execution by the user's "
    "stop and produced no result. This only cancelled this one call; if "
    "the user asks for it again, you may make it normally."
)


def repair_orphan_tool_calls(store, chat_id: str, history: list[dict]) -> int:
    """Persist placeholder results for orphaned tool calls.

    Finds every dangling non-watch ``tool_calls`` entry in ``history``
    and persists one ``tool``-role message per call id, carrying
    :data:`ORPHAN_CALL_RESULT`. Returns the number of placeholders
    persisted. (The cancel path persists its own interruption
    placeholders — this is the net for shapes that leak past it.)
    Watch calls are left dangling (the parking signal).
    The stored transcript is never edited in place — the repair is
    append-only, so a repaired history stays a valid transcript and
    the repair survives restarts.
    """
    orphans = orphan_tool_calls(history)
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
