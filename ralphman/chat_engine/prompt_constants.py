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
#: The note carries only MECHANICS the model cannot infer from the tool
#: specs - column ownership, watch semantics, the lifecycle facts that
#: prevent wrong actions. The authoring playbooks that used to ride here
#: (feature composition choreography, depends_on chaining recipes,
#: worktree/merge sequencing, goal-brief quality) live in the
#: ``working-with-the-board`` skill and the ``goal-drafting`` skill,
#: one ``read_skill`` call away; the closing line points there so a
#: board-using chat knows the deeper guidance exists.
BOARD_GUIDANCE_NOTE = (
    "The shared task board organizes work as features and their child "
    "goals (cards). A goal moves through columns: backlog -> todo -> "
    "wip -> done/failed. You never move goals to wip or done yourself "
    "- the scheduler picks todo cards automatically and records the "
    "outcome. goal_stop is the manual lever: it cancels a running "
    "goal's loop. goal_update only works on backlog cards; goal_move "
    "out of a column the scheduler owns is refused. Every goal belongs "
    "to a feature (feature_id is required on goal_create); features "
    "track the lifecycle draft -> running -> complete, with attention "
    "for trouble. Ordering lives in depends_on/blocks links: between "
    "goals, the scheduler skips a card until its depends_on links are "
    "done; between features, a feature's goals stay skipped until its "
    "predecessor FEATURE completes, and a linked feature group commits "
    "to one shared branch. When you compose linked features, the "
    "manual gate and per-feature merges do not apply: create both "
    "features, link them, watch the dependent, and merge the shared "
    "group once - see the working-with-the-board skill for the "
    "recipe. Registering a goal_watch or feature_watch parks the turn: "
    "the call is executed, but the turn ends there - do not expect to "
    "continue after a watch call; when the condition fires, the "
    "dispatcher starts a new turn, and you respond then. Never poll a "
    "watched condition - the watch is the mechanism. For composition "
    "playbooks (feature choreography, depends_on chaining, worktrees "
    "and merging, goal-brief quality), load the "
    "working-with-the-board skill with read_skill before creating or "
    "orchestrating cards; the Skills available listing names every "
    "skill."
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
