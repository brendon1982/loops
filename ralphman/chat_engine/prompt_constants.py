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

#: The placeholder-mode compact-tool note (the ``compactMode`` setting
#: selects it instead of :data:`COMPACT_TOOL_NOTE`): same trigger
#: wording, but it describes the placeholder view exactly — every
#: message keeps its place, stripped tool results carry a pointer
#: placeholder, and the summary survives once in the compact call's
#: own arguments (the result is a confirmation line). Appended by
#: ``build_chat_messages`` on
#: every system message in placeholder mode (same append pattern).
COMPACT_TOOL_NOTE_PLACEHOLDER = (
    "A compact tool is available for managing context: when the user "
    "asks to compact the conversation, or when a context-pressure "
    "nudge arrives, call it with a short summary. It replaces every "
    "prior tool result with a pointer placeholder in place — your "
    "summary is NOT copied into those rows; it survives exactly once "
    "in this tool call's own arguments, and the assistant "
    "messages that issued the calls stay intact."
)

#: The truncate-mode compact-tool note (the ``compactMode`` setting
#: selects it instead of :data:`COMPACT_TOOL_NOTE`): same trigger
#: wording, but it describes the truncate view exactly — everything
#: before the compact call is dropped from context (user turns,
#: assistant turns, images, prior summaries), the call (with its
#: summary arguments), its confirmation result, and everything after
#: survive, and a new summary supersedes
#: any prior summaries dropped by this compact. Appended by
#: ``build_chat_messages`` on every system message in truncate mode
#: (same append pattern).
COMPACT_TOOL_NOTE_TRUNCATE = (
    "A compact tool is available for managing context: when the user "
    "asks to compact the conversation, or when a context-pressure "
    "nudge arrives, call it with a short summary. It drops EVERYTHING "
    "before the call from the model context — user messages, "
    "assistant replies, images, and any prior summaries — while this "
    "call (with its summary arguments), its confirmation result, and "
    "everything after them survive. "
    "Your new summary supersedes any prior summaries the compact "
    "drops, so make it self-contained: write into it anything you "
    "may still need later."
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

#: The subagent mechanism's note for the chat turn. Appended for the
#: same reason as :data:`BOARD_GUIDANCE_NOTE`: the subagent tool is
#: chat-registry-only but the default prompt is user-overridable, so
#: anything folded into ``chatSystemPrompt`` would vanish whenever a
#: user configures it. :func:`build_chat_messages` appends it only
#: when the offered tool specs include the subagent spawn tool;
#: registries without it (loops, the classifier's trimmed-history
#: path) get nothing appended.
#:
#: Like the board note, this carries the mechanism's PURPOSE and the
#: skill gate, nothing else. The tier tests (inline vs. subagent vs.
#: board), the brief formula, and the anti-patterns live in the
#: ``subagent-delegation`` skill; the park/resume delivery mechanics
#: live in the spawn tool's own description. The gate makes the skill
#: mandatory before any spawn, so restating its content here would
#: only duplicate and drift.
SUBAGENT_NOTE = (
    "A subagent mechanism is available alongside the two others for "
    "big work: you can do a task inline in this turn, spawn a "
    "subagent for it, or decompose it into board goals for a Ralph "
    "loop. Choosing among them is a real decision to make for each "
    "piece of work. "
    "\n"
    "\n"
    "The subagent tool spawns a scoped worker that completes one task "
    "in its own run, with its own context window, and files its "
    "outcome back: the work's exploration and process cost land in "
    "the subagent's context, not yours. The right kind of work is "
    "medium-sized, self-contained work whose outcome is a report or "
    "a bounded change — an investigation with a report, a refactor, "
    "a code review, a UX review. "
    "\n"
    "\n"
    "A spawn call parks the turn: the conversation pauses, the run "
    "happens, and when it finishes the tool result is inserted "
    "against the call and the turn resumes as any turn does. Park "
    "PAUSES the turn — it does not end it — so expect a result from "
    "the subagent following the spawn call. "
    "\n"
    "\n"
    "Strict requirement: before spawning any subagent, you must "
    "first load the 'subagent-delegation' skill with read_skill "
    "(when to delegate, and how to write a brief the subagent can "
    "execute without asking questions)."
)

#: The context-pressure nudge. Injected as a user-style message
#: when the last known context usage reaches ``compactAtPercent`` of the
#: window and something is compactable. Advisory only: the model decides
#: whether to call the compact tool; the engine never force-compacts.
COMPACT_NUDGE_TEXT = (
    "Context is at {percent}% of the window. Call the compact tool to "
    "summarize and drop old tool results before continuing."
)

#: The post-compact nudge (strip mode only). Appended to the in-memory
#: API view — never persisted, never emitted as a stored ``message``
#: event — right after a successful strip-mode compact: the stripped
#: transcript the model reads is full of action-less narration, and this
#: reminder pattern-breaks it into continuing with tool calls.
POST_COMPACT_NUDGE_TEXT = (
    "Context was compacted. If you have work in progress, continue it "
    "by calling the tool for the next step directly — describing a step "
    "is not performing it."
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
