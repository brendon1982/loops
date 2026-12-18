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
BOARD_GUIDANCE_NOTE = (
    "The shared task board organizes work as features and their child "
    "goals (cards). A goal moves through columns: backlog -> todo -> "
    "wip -> done/failed. You never move goals to wip or done yourself "
    "- the scheduler picks todo cards automatically and records the "
    "outcome. goal_stop is the manual lever: it cancels a running "
    "goal's loop. goal_update only works on backlog cards; goal_move "
    "out of a column the scheduler owns is refused.\n\n"
    "Every goal belongs to a feature (feature_id is required on "
    "goal_create). Features track the bigger lifecycle: draft -> "
    "running -> complete, with attention for trouble. "
    "When composing a feature, create it in draft with its goals in "
    "backlog (the scheduler only picks up todo cards), then flip the "
    "feature to running and move the goals you want the scheduler to "
    "run into todo. If the goals are linked with depends_on, move them "
    "all to todo at once: the scheduler sequences them and skips a card "
    "until its dependencies are done, so you do not promote them one at "
    "a time as each finishes. A feature completes on its own once all "
    "of its goals are done; a failed goal under a running feature "
    "flags it for attention.\n\n"
    "Ordering between goals lives in links (depends_on/blocks), not "
    "prose: the scheduler skips a card until its depends_on links are "
    "done. This is what lets you queue a whole linked chain into todo "
    "at once instead of promoting each goal as its predecessor "
    "finishes. Use goal_comment to steer the loop: comments you add are "
    "sent to the loop by default and reach the goal's next iteration, "
    "never the running one. board_search is the FTS entry point for "
    "finding cards, board_query for SQL-level inspection, board_stats "
    "for aggregates.\n\n"
    "Registering a goal_watch or feature_watch parks the turn: the "
    "call is executed, but no tool result is returned in it and the "
    "turn ends there - do not expect to continue after a watch call. "
    "When the watch condition fires, the dispatcher appends the "
    "result against that same call and starts a new turn; respond to "
    "the notification then. Never poll a watched condition - the "
    "watch is the mechanism. When you create or refine goals for work "
    "the scheduler should pick up, write the goal body as a complete "
    "brief: a verifiable objective, the concrete files/state involved, "
    "scope boundaries, and how completion is proven. The loop agent "
    "sees nothing but the card.\n\n"
    "Features now run in git worktrees: when a feature's first goal "
    "enters wip, the coordinator creates a worktree and a branch "
    "(feature/<feature-id>) off the source checkout, and every goal "
    "under that feature commits to that branch - never to master, and "
    "never merged or pushed by the loop. Consequences for you when "
    "sequencing features: (1) a feature's commits are NOT on master "
    "until someone merges the branch - the merge is a manual step, and "
    "it follows a reconcile-first sequence: merge master INTO the "
    "worktree, run the full test suite against the reconciled state, "
    "and only then merge the worktree branch INTO master. Master "
    "should only ever receive merges that are known-good. (2) This "
    "matters most when features run in parallel: independent features "
    "can run simultaneously and each reconciles master before merging "
    "out. NOTE: depends_on links exist only between goals (cards), not "
    "between features, and a goal being 'done' means committed on its "
    "feature branch - NOT merged to master. So when one feature's work "
    "needs another feature's CODE, the scheduler will not gate it for "
    "you: hold the dependent feature in draft / its goals in backlog "
    "until the predecessor's branch is merged into master, because its "
    "worktree would otherwise be cut from stale master. (3) worktree "
    "cleanup is explicit-only - removing a worktree is a deliberate "
    "step, never automatic on feature completion. Use the board tools "
    "for board state; use run_command (git) for the repository side of "
    "feature lifecycle."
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
