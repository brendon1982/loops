#!/usr/bin/env python3
"""The chat system prompt: assembly and its settings/workspace helpers.

Extracted from :mod:`ralphman.chat_engine.context` so the system-prompt
assembly and the message builder are separate, cohesive modules.
:func:`compose_system_prompt` accumulates the prompt's named sections
through :class:`shared.prompt_composer.PromptComposer` (the ordering
contract lives in one place); the render wraps every section in its
``<name>`` tags and joins those with ``"\\n\\n"``, so wrapping each
recipe section's text the same way reproduces the composed prompt
byte-identically.

Re-exported through :mod:`ralphman.chat_engine.context` (and thus
:mod:`ralphman.chat_engine`) so every existing
``from ...chat_engine.context import X`` call site keeps working.
"""

from __future__ import annotations

import os
import sys

# The repo root (parent of ``src/``) holds the ``tools`` package; the
# ``shared`` package sits under ``src/ralphman/``. Make both importable
# when the module is loaded directly.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
for _root in (_WORKSPACE_ROOT, os.path.join(_WORKSPACE_ROOT, "src")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from shared.prompt_composer import PromptComposer  # noqa: E402
from shared.prompt_files import (  # noqa: E402
    guidance_sections, wrap_guidance_file)

from shared.prompts import workspace_note  # noqa: E402
from shared.skills import build_skill_listing  # noqa: E402
from tools.code.descriptions import supported_languages_text  # noqa: E402
from tools.core.registry_names import (  # noqa: E402
    has_board_tool,
    has_subagent_tool,
)
from tools.chat_support.nudge import tool_precedence_nudge  # noqa: E402

from ralphman.chat_engine.compact_view import (  # noqa: E402
    COMPACT_MODE_PLACEHOLDER,
    COMPACT_MODE_TRUNCATE,
    resolve_compact_mode,
)
from ralphman.chat_engine.prompt_constants import (  # noqa: E402
    BOARD_GUIDANCE_NOTE,
    BULK_KILL_NOTE,
    CHAT_SYSTEM_PROMPT,
    COMPACT_TOOL_NOTE,
    COMPACT_TOOL_NOTE_PLACEHOLDER,
    COMPACT_TOOL_NOTE_TRUNCATE,
    SUBAGENT_NOTE,
)


def chat_system_prompt(settings: dict) -> str:
    """Return the system prompt for a chat turn.

    The prompt comes from the ``chatSystemPrompt`` setting; when the setting
    is missing or blank the built-in default is used instead.
    """
    prompt = str((settings or {}).get("chatSystemPrompt") or "").strip()
    return prompt or CHAT_SYSTEM_PROMPT


def build_workspace_note(workspace=None) -> str | None:
    """Return the workspace-directory note, or ``None`` when unresolved
    (``workspace`` defaults to ``paths.ROOT_DIR``; no paths module or
    empty value means no note).
    """
    if workspace is None:
        try:
            import paths
            workspace = paths.ROOT_DIR
        except Exception:  # noqa: BLE001 - no paths module: no note
            return None
    return workspace_note(workspace) if workspace else None


def build_guidance_section(settings: dict = None,
                           workspace=None) -> str | None:
    """Return the ``## Project guidance`` section, or ``None`` when empty.

    Built from the ``promptFiles`` / ``projectGuidanceHint`` settings.
    The files are re-read on every call so edits between
    turns take effect immediately. The section is omitted entirely when
    ``promptFiles`` is empty or no listed file exists/is readable.
    """
    settings = settings or {}
    prompt_files = settings.get("promptFiles") or []
    if not prompt_files:
        return None
    if workspace is None:
        try:
            import paths
            workspace = paths.ROOT_DIR
        except Exception:  # noqa: BLE001 - no paths module: no injection
            return None
    try:
        limit = int(settings.get("promptFileLimit") or 8000)
    except (TypeError, ValueError):
        limit = 8000
    sections = guidance_sections(workspace, prompt_files, per_file_cap=limit)
    if not sections:
        return None
    parts = ["## Project guidance"]
    hint = str(settings.get("projectGuidanceHint") or "").strip()
    if hint:
        parts.append(hint)
    for header, content in sections:
        parts.append(wrap_guidance_file(header, content))
    return "\n\n".join(parts)


def compose_system_prompt(settings: dict = None, workspace=None,
                          tool_specs=None, compact_mode: str = None,
                          chat_context: str = None,
                          collect_sections: bool = False):
    """Compose the chat system message text (and optionally its sections).

    The sections, in append order (each appended only when its
    condition holds):

    1. ``base`` - ``chat_system_prompt(settings)`` (always).
    2. ``compact_tool_note`` - the variant matching the resolved
       ``compact_mode`` (always; rides even a user-configured prompt).
    3. ``bulk_kill_note`` - :data:`BULK_KILL_NOTE` (always).
    4. ``workspace_note`` - :func:`build_workspace_note` (when resolved).
    5. ``tool_precedence_nudge`` - generated from ``tool_specs`` (only
       when tool specs are offered and the nudge is non-empty).
    6. ``board_guidance_note`` - only when the offered tool set
       includes a board tool.
    7. ``subagent_note`` - only when the offered tool set includes the
       subagent spawn tool.
    8. ``skills_listing`` - only when tool specs are offered and
       skills resolve (re-read every turn).
    9. ``project_guidance`` - :func:`build_guidance_section` (when
       non-empty).
    10. ``chat_context`` - the caller's extra line (when non-empty).

    ``collect_sections`` False (the default) returns the composed
    string; True returns ``(string, sections)`` where ``sections`` is
    the composer's :class:`~shared.prompt_composer.PromptSection` list
    in append order.
    """
    # The view mode for the compact-tool note: resolved from the
    # ``compactMode`` setting when the caller did not pin it (the
    # turn plumbing passes the same resolution).
    if compact_mode is None:
        compact_mode = resolve_compact_mode(settings)
    composer = PromptComposer()
    # The compact-tool note rides on every system message, even
    # a user-configured prompt, so the model always knows the tool
    # exists (the user-initiated "compact this conversation" path).
    # The wording matches the mode actually in force: placeholder mode
    # keeps every message in place and carries a pointer in the stripped
    # rows, so its note must not claim the results are dropped.
    if compact_mode == COMPACT_MODE_PLACEHOLDER:
        compact_note = COMPACT_TOOL_NOTE_PLACEHOLDER
    elif compact_mode == COMPACT_MODE_TRUNCATE:
        compact_note = COMPACT_TOOL_NOTE_TRUNCATE
    else:
        compact_note = COMPACT_TOOL_NOTE
    composer.append(
        "base", chat_system_prompt(settings),
        provenance="chatSystemPrompt setting (built-in default fallback)",
        condition="always")
    composer.append(
        "compact_tool_note", compact_note,
        provenance="ralphman.chat_engine.prompt_constants (mode variant)",
        condition="always; wording selected by the resolved compact mode")
    # The bulk-kill rule rides on every system message too (same
    # append pattern): process cleanup is PID-scoped regardless of
    # what chatSystemPrompt says, because a name-pattern kill takes
    # down the user's processes, the running server, and other
    # agents' work (the loop prompt carries the same rule inline).
    composer.append(
        "bulk_kill_note", BULK_KILL_NOTE,
        provenance="shared.prompts.BULK_KILL_RULE_TEXT", condition="always")
    # The workspace-directory note rides on every system message too
    # (same append pattern) so the model knows the absolute location.
    composer.append(
        "workspace_note", build_workspace_note(workspace),
        provenance="shared.prompts.workspace_note",
        condition="when the workspace directory resolves")
    # The tool-precedence nudge rides on every system message too,
    # generated from the registry's actual tool specs (same append
    # pattern as the compact note).
    if tool_specs:
        nudge = tool_precedence_nudge(
            list(tool_specs), supported_languages_text())
        composer.append(
            "tool_precedence_nudge", nudge,
            provenance="tools.chat_support.nudge.tool_precedence_nudge",
            condition="only when tool specs are offered")
        # The board-usage guidance rides along only when the offered
        # tool set actually includes a board tool (same append
        # pattern). The board tools are chat-registry-only today;
        # registries without them (and the classifier path) get none.
        if has_board_tool(tool_specs):
            composer.append(
                "board_guidance_note", BOARD_GUIDANCE_NOTE,
                provenance="ralphman.chat_engine.prompt_constants",
                condition="only when the offered tool set includes a "
                          "board tool")
        # The subagent note rides along only when the offered tool set
        # includes the subagent spawn tool (same append pattern and
        # gate rationale as the board note): loops and the classifier
        # path get none.
        if has_subagent_tool(tool_specs):
            composer.append(
                "subagent_note", SUBAGENT_NOTE,
                provenance="ralphman.chat_engine.prompt_constants",
                condition="only when the offered tool set includes the "
                          "subagent spawn tool")
        # The level-1 skills listing rides on its own condition: it
        # appears whenever there are skills to show, regardless of
        # the offered tool set (skills are not board knowledge). The
        # classifier's trimmed-history path passes no tool specs and
        # gets no listing. Re-read every turn (freshness like the
        # guidance section); ``None`` means nothing to show.
        composer.append(
            "skills_listing",
            build_skill_listing(settings, workspace=workspace),
            provenance="shared.skills.build_skill_listing",
            condition="only when tool specs are offered and skills "
                      "resolve")
    # The project-guidance section rides on every system
    # message, even a user-configured prompt, and is re-read every turn
    # (same freshness as the compact note). Omitted when empty.
    composer.append(
        "project_guidance",
        build_guidance_section(settings, workspace=workspace),
        provenance="promptFiles / projectGuidanceHint settings",
        condition="when the configured prompt files resolve")
    composer.append(
        "chat_context", chat_context,
        provenance="caller-supplied chat context line",
        condition="when the caller supplies a chat context")
    if collect_sections:
        return composer.render(), composer.sections()
    return composer.render()
