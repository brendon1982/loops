#!/usr/bin/env python3
"""Default settings values and prompt-text constants for RalphMan.

Settings live in ``ralphman/data/settings.json`` and are the single source of
truth for the loop configuration. The defaults match the loop engine's
hard-coded values, so behaviour is unchanged when no settings file exists.

Changes made while a loop is running apply to the *next* loop: the loop
re-reads this file when it starts.

Channel ownership (one source of truth per value):

* This package owns the **RalphMan UI** settings surface.
* ``ralphman/loop/settings.py`` (``Settings``) owns the **engine path**
  (RalphMan board/scheduler); ``ralphman/server.py::_build_loop_settings``
  maps this module's keys onto the dataclass.

Every key here must have a matching field in ``ralphman/loop/settings.py``;
``ralphman/tests/settings/test_settings_parity.py::ChannelParityTest`` fails loudly when a
key is missing from either channel.

This module holds the ``DEFAULTS`` dict, the prompt-text constants
(:data:`LOOP_PROMPT_MAX`, :data:`LEGACY_LOOP_PROMPT`), and
:func:`default_settings`. Validation lives in ``ralphman/settings/validation.py``
and persistence in ``ralphman/settings/store.py``; the package ``__init__``
re-exports the full public API.
"""

from __future__ import annotations

import copy
import os

from .stale_prompts import LEGACY_LOOP_PROMPT, STALE_LOOP_PROMPTS

# Single source of the loop prompt text: ``shared/prompts.DEFAULT_PROMPT``
# owns it (the engine fallback and this default must never diverge — a
# duplicated copy once drifted, dropping the bulk-kill rule from the
# engine fallback). This module aliases it; ``validate_settings``
# guarantees the key for file-backed settings, and hand-built settings
# dicts read through ``default_settings()``.
from ralphman.shared.prompts import DEFAULT_PROMPT as _LOOP_PROMPT_TEXT

#: Directory holding per-instance settings files (``ralphman/data``).
DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"
)
#: Path of the default instance's settings file.
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

def instance_suffix(instance) -> str:
    """Return the file-name suffix for an instance, or '' for the default.

    ``None`` (or a blank name) selects the default instance with no suffix;
    an explicit name is sanitised so it is safe inside a file name.
    """
    if instance is None:
        return ""
    name = str(instance).strip()
    if not name:
        return ""
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in name)
    safe = safe.strip("-") or "instance"
    return "-" + safe


def settings_path(instance=None) -> str:
    """Return the settings file path for an instance."""
    return os.path.join(DATA_DIR, "settings%s.json" % instance_suffix(instance))


# Defaults: the loop engine's hard-coded values.
DEFAULTS = {
    "model": "",
    "baseUrl": "http://127.0.0.1:8080/v1",
    # Which API dialect the loop/chat/classifier surfaces talk.
    # ``"openai-compatible"`` uses the ``baseUrl`` endpoint as-is;
    # ``"anthropic"`` switches every surface to the Anthropic Messages
    # API; ``"openai-responses"`` switches every surface to the
    # Responses API (``POST /v1/responses`` on the same ``baseUrl``).
    # Global setting: it selects the endpoint for all surfaces.
    "provider": "openai-compatible",
    # Thinking (reasoning) level per consumer surface: one of
    # "auto"/"none"/"low"/"medium"/"high" (see
    # ``shared/reasoning.REASONING_EFFORTS`` plus the "auto" member).
    # ``"auto"`` (the default) means unset: the consumer binds no
    # reasoning field and the clients omit it from the wire payload
    # entirely (today's wire shape); ``"none"`` is distinct — it maps
    # to the reasoning module's explicit disable spelling. The stored
    # string round-trips verbatim; the "auto" -> unset conversion
    # happens at the consumer call sites, never in validation.
    "loopThinkingLevel": "auto",
    "chatThinkingLevel": "auto",
    "subagentThinkingLevel": "auto",
    # Anthropic thinking token budgets (``budget_tokens``) per level:
    # user-configurable, resolved into the budget map by
    # ``shared.reasoning.default_anthropic_budgets`` and threaded to
    # the Anthropic client. The defaults mirror
    # ``shared/reasoning.ANTHROPIC_BUDGETS`` (low/medium/high), which
    # is the client's fallback when no override is injected; a
    # settings test keeps the two in step.
    "anthropicThinkingBudgetLow": 2048,
    "anthropicThinkingBudgetMedium": 8192,
    "anthropicThinkingBudgetHigh": 16384,
    "maxIterations": 100,
    "maxSteps": 250,
    "progressSteps": 5,
    "commandTimeout": 120,
    #: Char cap (not bytes) on over-long tool results: ``run_command``
    #: hedge-truncates its output to this many CHARACTERS via the
    #: shared ``tools/support/hedge_truncation`` helper, the unit every
    #: user-facing result cap uses.
    "maxOutput": 102400,
    "maxTokens": 16384,
    # How the UI renders dates/times. "" (default) keeps the browser's
    # locale via Date.toLocaleDateString()/toLocaleTimeString();
    # "iso" renders a fixed UTC ``YYYY-MM-DD HH:MM:SS``. The value is
    # validated server-side here, mirrored client-side in
    # ``static/js/settings-validation.js``, and injected into the
    # assembled page by ``index_render`` (so the first paint is
    # correct); ``formatDate`` in ``static/js/format.js`` consumes it.
    "dateFormat": "",
    # Size of the model's context window in tokens. There is no standard
    # API field for it (/models returns ids, not context lengths), so it
    # is a user setting; the chat uses it to compute context pressure
    # (the ``context_usage`` event).
    "contextWindow": 128000,
    # Character cap on the compact tool's summary (tools/chat_support/compact.py).
    # The summary replaces the stripped tool results, so it must stay
    # small; the cap mirrors the tool module's default (8000).
    "compactSummaryMaxChars": 8000,
    # The compaction API-view mode the chat engine builds (see
    # ``ralphman/chat_engine/context.py``): "strip" (default — compacted
    # tool results are omitted from the model's view) or "placeholder"
    # (every message keeps its place and the stripped rows carry a
    # pointer placeholder). Missing/malformed values behave as "strip".
    "compactMode": "strip",
    "pollInterval": 0.25,
    "killGraceTimeout": 5.0,
    "taskkillTimeout": 10.0,
    "maxWriteSize": 1_000_000,
    "maxEditHunks": 50,
    "readImageMaxSizeMB": 10,
    # search_file behaviour. ``searchSkipDirs`` lists directory
    # names skipped during workspace-wide recursion (the module constant
    # SKIP_DIRS in tools/file_tools/search_file.py plus ``.ralph``, which caused the
    # original context blowup). The other three replace the module
    # constants DEFAULT_CONTEXT_LINES / DEFAULT_MAX_MATCHES /
    # MAX_LINE_CHARS; the model's per-call arguments still win.
    "searchSkipDirs": [".git", "__pycache__", "node_modules", ".ralph"],
    "searchContextLines": 5,
    "searchMaxMatches": 20,
    "searchLineMaxChars": 500,
    # Code tools: knobs for the Tree-sitter ``code_*`` tools
    # (``tools/code_*``). The numeric caps mirror the tool modules'
    # hard-coded defaults (DEFAULT_MAX_ENTRIES / DEFAULT_MAX_RESULTS /
    # DEFAULT_MAX_BYTES / DEFAULT_MAX_REPLACEMENT_LINES); the model's
    # per-call arguments still win.
    "codeToolsMaxFileSize": 1_000_000,
    "codeOutlineMaxEntries": 50,
    "codeSearchDefMaxResults": 20,
    "codeSearchDefMaxBytes": 102_400,
    "codeSearchNodeMaxResults": 20,
    "codeEditNodeMaxReplacements": 50,
    # Workspace-scoped language plugins: list of file extensions
    # (e.g. [".py", ".js"]) the ``code_*`` tools may use in this workspace.
    # ``None`` (default) means every registered plugin is available.
    "codeToolsWorkspaceLanguages": None,
    # Character cap for the progress record in the loop's system prompt
    # (loop engine only: ``ProgressStore.read_for_prompt`` replaces an
    # over-limit record with a condensation instruction; see
    # ChannelParityTest in ralphman/tests/settings/test_settings_parity.py).
    "progressPromptLimit": 20000,
    # Prompt-file injection: workspace-relative files whose
    # contents are injected into the loop/chat prompts as guidance
    # sections (``shared/prompt_files.py``; wiring lives in the loop).
    # ``promptFileLimit`` caps each file's injected characters;
    # ``projectGuidanceHint`` is the preamble line injected above the
    # file sections.
    "promptFiles": ["AGENTS.md"],
    # Per-consumer skill enable maps for the skills mechanism
    # (``shared/skills.py``): ``skills.chat`` / ``skills.loop`` /
    # ``skills.subagent`` each map skill names to booleans; a ``false``
    # value disables that name for that consumer (listing +
    # ``read_skill``). The per-consumer maps default to empty because
    # absent names already mean the consumer's default state (chat:
    # everything enabled; loop: everything enabled except the
    # board-orchestration skills; subagent: everything DISABLED — a
    # skill reaches a subagent only through an explicit opt-in).
    # Unknown names are kept (a disabled entry may reference a skill
    # not currently resolvable, e.g. a built-in renamed in a future
    # release). A legacy flat map (name -> bool at the top level) is
    # ignored by the resolver — no user data to migrate.
    "skills": {"chat": {}, "loop": {}, "subagent": {}},
    # Workspace-relative folder holding workspace skills (joined under
    # the workspace root by ``shared/skills.py``). The default matches
    # the resolver's ``WORKSPACE_DIR_NAME``; a non-string or blank
    # value falls back to it (the resolver never breaks over a bad
    # value).
    "skillsDir": ".skills",
    "promptFileLimit": 8000,
    "projectGuidanceHint": (
        "The following files contain project conventions. Follow them "
        "when writing or editing code."
    ),
    # Chat-only board tool row limits (board_query / board_search are
    # never registered for the loops, so these have no CLI/loop
    # counterpart; see ChannelParityTest in ralphman/tests/settings/test_settings_parity.py).
    "boardQueryLimit": 100,
    "boardSearchLimit": 20,
    # Caps the TOTAL rendered result of a board/feature tool call
    # (post-render char ceiling, not a per-row limit); today the
    # cross-tool result-ceiling member reads it as its default (see
    # the ``toolPolicy`` block below). ``None`` disables the ceiling.
    "boardToolMaxChars": 32000,
    # The composable tool-policy block (docs/tool-policy.md): each
    # top-level key is one chain member's options; the chain order is
    # fixed in code, not user data. Read-side rule: the block wins per
    # key, the flat keys (``boardToolMaxChars`` / ``compactSummaryMaxChars``
    # / ``maxOutput``) are honored until normalized — an unconfigured
    # settings file behaves exactly as it did before the block existed.
    "toolPolicy": {
        # The cross-tool post-render char ceiling (ResultCeilingPolicy:
        # every tool's rendered result, hedge-truncated at the dispatch
        # choke point). 32000 chars is roughly 8K tokens at the
        # 4 chars/token convention; ``null`` disables. ``tools`` holds
        # per-tool overrides (chars, or ``null`` = no ceiling for that
        # tool).
        # The flat-key fallbacks map onto this block:
        # ``boardToolMaxChars`` -> ``resultCeiling.chars``,
        # ``maxOutput`` -> ``resultCeiling.tools.run_command``,
        # ``compactSummaryMaxChars`` -> ``resultCeiling.tools.compact``.
        "resultCeiling": {"chars": 32000, "tools": {}},
        # The ``progress_update`` read-mode character ceiling (loop
        # engines): caps the stored record a read returns, which is a
        # stored-record cap, not the tool's rendering — a separate
        # member from the result ceiling because the loop and chat
        # engines disagree on the value today (the loop passes
        # ``maxOutput``; chat passes nothing and gets the tool module's
        # 8000 default).
        "progressRead": {"chars": 102400},
    },
    "interval": 1,
    "verbose": True,
    "chatSystemPrompt": (
        "You are a helpful assistant in the RalphMan chat. You have tools "
        "for running commands, reading and editing files, searching files "
        "for patterns, managing the shared task board, and inspecting loop "
        "runs. Use them when they help answer the user.\n"
        "\n"
        "The current chat's title is provided in the system context; "
        "use the chat_rename tool to rename it when the user asks."
    ),
    # Maximum decoded size (in megabytes) of a single image attachment
    # accepted on the chat send route. Base64 transport inflates the
    # payload ~33%, so the route's body-size allowance is derived from
    # this limit.
    "chatImageMaxSizeMB": 10,
    # The loop's instruction text (the system prompt base). Aliased from
    # ``shared.prompts.DEFAULT_PROMPT`` — the single source of the loop
    # prompt, so this default and the engine fallback cannot diverge.
    # Users can still override it via the settings UI (the file layer
    # wins); the former board-DB ``loop_config`` shadow layer was
    # dropped in favour of this setting.
    "loopPrompt": _LOOP_PROMPT_TEXT,
}

#: Upper bound for the ``loopPrompt`` setting (64 KB).
LOOP_PROMPT_MAX = 64 * 1024


def default_settings() -> dict:
    """Return a deep copy of the built-in default settings.

    The copy is deep so callers can freely mutate nested structures
    without corrupting DEFAULTS.
    """
    return copy.deepcopy(DEFAULTS)

