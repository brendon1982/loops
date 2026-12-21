#!/usr/bin/env python3
"""Chat prompt constants.

The static prompt text and tuning constants the chat engine appends to
(or reads while building) a system prompt. Extracted from
:mod:`ralphman.chat_engine.context` so the message builder and the
constants live in separate, cohesive modules. ``context`` re-exports
every name here so existing ``from ...chat_engine.context import X``
call sites keep working.
"""

from __future__ import annotations

import os
import sys

# The workspace root (parent of ``ralphman/``) holds the ``shared/``
# package; make it importable when the module is loaded directly.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

# Single source of the default chat system prompt: ``defaults.py`` owns
# the text (where every other default lives, and where
# ``validate_settings`` guarantees it for file-backed settings); this
# module aliases it as a safety net for hand-built settings dicts that
# skip ``validate_settings`` (tests, the classifier's trimmed-history
# path). Same dual-import pattern as ``events_log`` / ``chat_classifier``:
# prefer the package-qualified module, fall back to the plain import.
try:
    from ralphman.settings.defaults import DEFAULTS as _DEFAULTS
except ImportError:
    from settings.defaults import DEFAULTS as _DEFAULTS

# Single source of the bulk-kill rule (shared/prompts.py owns it; the
# loop prompt carries the same text inline - the drift tripwire is
# test_chat_engine_bulk_kill_note).
try:
    from shared.prompts import BULK_KILL_RULE_TEXT as BULK_KILL_NOTE
except ImportError:
    from prompts import BULK_KILL_RULE_TEXT as BULK_KILL_NOTE

CHAT_SYSTEM_PROMPT = _DEFAULTS["chatSystemPrompt"]

#: The compact-tool note, appended to the system prompt after
#: the configured/default prompt so the model always knows the compact
#: tool exists - even when ``chatSystemPrompt`` is user-configured.
COMPACT_TOOL_NOTE = (
    "A compact tool is available for managing context: when the user "
    "asks to compact the conversation, or when a context-pressure "
    "nudge arrives, call it with a short summary. It drops all prior "
    "tool results and replaces them with your summary."
)

#: The board-usage guidance for the chat turn. This text is appended
#: to the system prompt (like :data:`COMPACT_TOOL_NOTE`) instead of
#: living in the default ``chatSystemPrompt``: the board tools are
#: always registered for the chat, but the default prompt is
#: user-overridable, so guidance folded into it would vanish whenever
#: a user configures ``chatSystemPrompt``. Appending keeps the board
#: contract in every system message regardless of the prompt.
#: :func:`build_chat_messages` appends it only when the offered tool
#: specs include a board tool; registries without board tools (and
#: the classifier's trimmed-history path) get nothing appended.
#:
#: The note carries the board's PURPOSE and the skill gate, nothing
#: else. Every other fact lives at its natural point of contact:
#: board mechanics, composition choreography, sequencing, and steering
#: live in the ``working-with-the-board`` skill; goal writing in
#: ``goal-drafting``; watch pause semantics and the completion trap in
#: the watch tools' own descriptions. The gate makes the skills
#: mandatory before any board action, so restating their content here
#: would only duplicate and drift.
BOARD_GUIDANCE_NOTE = (
    "This system's primary mechanism for big or long-running work is "
    "the Ralph loop: a persistent agent loop that runs to completion "
    "on one goal, iterating across many turns with fresh context each "
    "time. Ralph loops are triggered through the shared task board: "
    "each goal is one Ralph loop, and goals are grouped into "
    "features. A scheduler watches the board and runs the todo goals "
    "of running features automatically, sequencing them by their "
    "depends_on links; you never execute board work yourself - you "
    "decompose it into goals and features and supervise the loops "
    "that pick them up. "
    "\n"
    "\n"
    "Strict requirement: before taking ANY action on the board - "
    "writing goals, moving or linking goals, stopping or watching a "
    "goal, commenting - you must first load both board skills with "
    "read_skill: 'goal-drafting' (how to write a goal so the loop "
    "that receives it can succeed) and 'working-with-the-board' "
    "(the board's mechanics, composition, sequencing, and steering). "
    "The board's rules of ownership and turn semantics live in those "
    "skills and in the tool descriptions, not here."
)

#: The context-pressure nudge. Injected as a user-style message
#: when the last known context usage reaches ``compactAtPercent`` of the
#: window and something is compactable. Advisory only: the model decides
#: whether to call the compact tool; the engine never force-compacts.
COMPACT_NUDGE_TEXT = (
    "Context is at {percent}% of the window. Call the compact tool to "
    "summarize and drop old tool results before continuing."
)

#: Fallback threshold when the ``compactAtPercent`` setting is missing or
#: invalid (the engine reads settings dicts that tests build by hand).
COMPACT_AT_PERCENT_DEFAULT = 80

# Chat duplicate ladder: warn/block match the loop, but the stop count is
# much higher so a user who legitimately repeats a command is not cut off.
CHAT_DUPLICATE_WARN_AT = 2
CHAT_DUPLICATE_BLOCK_AT = 3
CHAT_DUPLICATE_STOP_AT_DEFAULT = 8

STOPPED_DUPLICATE_REPLY = (
    "I stopped this turn because the same tool call kept returning the "
    "same result and was blocked repeatedly. Please rephrase the request "
    "or tell me what you expected, and I will try a different approach."
)
