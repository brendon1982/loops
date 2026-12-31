"""Run-context assembly for the v2 loop: the system prompt builder.

Loop-only module: the system-prompt builder does NOT read a prompt
file; the instruction text arrives as the ``instructions`` argument (resolved by
the scheduler from the workspace DB / global settings / default),
falling back to :data:`shared.prompts.DEFAULT_PROMPT` when empty.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

# The repo root (parent of ``src/``) holds the ``tools/`` package; the
# ``shared`` package sits under ``src/ralphman/``. Make both importable
# when this module is loaded cold (no earlier import has warmed
# ``sys.path``).
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
for _root in (_WORKSPACE_ROOT, os.path.join(_WORKSPACE_ROOT, "src")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from shared.prompts import (  # noqa: E402
    DEFAULT_PROMPT,
    worktree_note,
    workspace_note,
)
from shared.prompt_composer import PromptComposer  # noqa: E402
from shared.prompt_files import guidance_sections, wrap_guidance_file
from shared.skills import build_skill_listing
from tools.code.descriptions import supported_languages_text
from tools.feature_board.loop_registry_v2 import TOOLS as LOOP_TOOL_SPECS
from tools.chat_support.nudge import tool_precedence_nudge

logger = logging.getLogger(__name__)


def read_text(path: Path, limit: int = 20000) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(limit + 1)
    except FileNotFoundError:
        return None
    except OSError:
        # A locked or otherwise unreadable file degrades to "no text"
        # (the prompt builder treats None as an absent record) instead
        # of escaping to the caller's error handler.
        logger.debug("prompt text read failed: %s", path, exc_info=True)
        return None
    if len(text) > limit:
        text = text[:limit] + "\n\n... [truncated by the loop]"
    return text


def build_guidance_section(
    workspace: Path,
    prompt_files: list[str] | None,
    hint: str = "",
    per_file_cap: int = 8000,
) -> str | None:
    """Return the ``## Project guidance`` section, or ``None`` when empty.

    The section is omitted entirely when ``prompt_files`` is empty or
    none of the listed files exists/is readable.
    """
    sections = guidance_sections(workspace, prompt_files or [],
                                 per_file_cap=per_file_cap)
    if not sections:
        return None
    parts = ["## Project guidance"]
    hint = (hint or "").strip()
    if hint:
        parts.append(hint)
    for header, content in sections:
        parts.append(wrap_guidance_file(header, content))
    return "\n\n".join(parts)


#: The compact-tool note for the loop's system prompt (mirrors the
#: chat engine's ``COMPACT_TOOL_NOTE``): appended after the base prompt
#: so the model always knows the loop's compact tool exists, even when
#: the instruction text is user-configured.
COMPACT_TOOL_NOTE = (
    "A compact tool is available for managing context: when a "
    "context-pressure nudge arrives, or older tool results no longer "
    "matter, call it with a short summary. It replaces older tool "
    "results in this iteration's message list with your summary while "
    "keeping the most recent ones verbatim."
)


def _format_ts(ts: float) -> str:
    """Format a timestamp as ``YYYY-MM-DD HH:MM:SS`` (local, no timezone)."""
    import time
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def build_comments_section(comments: list[dict] | None) -> str | None:
    """Return the ``## User comments`` section, or ``None`` when empty.

    Each comment renders as one row: its timestamp (``YYYY-MM-DD
    HH:MM:SS``, local, no timezone) followed by the full text, oldest
    first. The rows carry no author (authorship is deferred) and the
    text is never truncated — if the user writes too much, that is
    their responsibility.
    """
    if not comments:
        return None
    parts = ["## User comments",
             "Comments from the user, oldest first. A comment newer "
             "than ``Started:`` in the run context is fresh steering; "
             "one older is background context."]
    for comment in comments:
        created = comment.get("created")
        text = str(comment.get("text", ""))
        if created is not None:
            parts.append("- %s %s" % (_format_ts(created), text))
        else:
            parts.append("- %s" % text)
    return "\n\n".join(parts)


def build_system_prompt(
    workspace: Path,
    goal_path: Path,
    progress_path: Path,
    goal_override: str | None,
    instructions: str | None = None,
    progress_text: str | None = None,
    prompt_files: list[str] | None = None,
    prompt_file_limit: int = 8000,
    project_guidance_hint: str = "",
    iteration: int | None = None,
    started: float | None = None,
    now: float | None = None,
    comments: list[dict] | None = None,
    worktree: bool = False,
    skills: dict | None = None,
    skills_dir: str | None = None,
    collect_sections: bool = False,
):
    """Compose the loop system prompt (and optionally its sections).

    The prompt is accumulated as a list of named sections through
    :class:`shared.prompt_composer.PromptComposer` (base instructions,
    workspace note, worktree clause, tool-precedence nudge, compact-tool
    note, skills listing, guidance section, run-context block, user
    comments - each conditional on the run's configuration). With
    ``collect_sections`` True the return value is ``(prompt, sections)``
    instead of just the prompt string; wrapping every section's text in
    its ``<name>`` tags and joining those with ``"\n\n"`` reproduces
    the composed prompt byte-identically. Existing callers keep the
    plain string return.
    """
    base = (instructions or "").strip() or DEFAULT_PROMPT
    goal = goal_override if goal_override is not None else read_text(goal_path)
    # Goal C: with a progress store the engine passes the record text
    # (already prompt-capped) via ``progress_text``; without one the
    # file fallback reads ``progress_path``.
    if progress_text is not None:
        progress = progress_text
    else:
        # The file fallback re-reads only when the caller passed no
        # progress text: the engine always passes ``progress_text`` (the
        # run state degrades a failing read to ``None`` itself), so this
        # fallback serves standalone callers — and a missing file is
        # the normal "no record yet" case, handled inside ``read_text``.
        progress = read_text(progress_path)

    guidance = build_guidance_section(
        workspace, prompt_files, project_guidance_hint,
        per_file_cap=prompt_file_limit)

    # The tool-precedence nudge is generated from the v2 loop registry's
    # actual tool specs and appended after the base prompt, so stale
    # stored instruction text cannot hide it.
    nudge = tool_precedence_nudge(LOOP_TOOL_SPECS,
                                  supported_languages_text())

    composer = PromptComposer()
    composer.append(
        "base", base.strip(),
        provenance="instructions argument (DEFAULT_PROMPT fallback)",
        condition="always")
    # The workspace-directory note rides on every system prompt (same
    # append pattern as the compact note): the run always executes
    # against this workspace directory, and the model must know its
    # absolute location without a ``pwd`` probe.
    composer.append(
        "workspace_note", workspace_note(workspace),
        provenance="shared.prompts.workspace_note", condition="always")
    # The worktree clause rides on top of the base instruction text when
    # the loop runs in a feature worktree (the scheduler decides from the
    # card's feature row): commit locally, never merge or push. It is
    # appended, not folded into the base, so a stale or customised base
    # prompt still carries the rule.
    if worktree:
        composer.append(
            "worktree_note", worktree_note(),
            provenance="shared.prompts.WORKTREE_CLAUSE",
            condition="only when the loop runs in a feature worktree")
    composer.append(
        "tool_precedence_nudge", nudge,
        provenance="tools.chat_support.nudge.tool_precedence_nudge",
        condition="when the nudge is non-empty")
    # The compact-tool note rides on every system prompt too (same
    # append pattern as the chat engine's note), so the model always
    # knows the loop's compact tool exists.
    composer.append(
        "compact_tool_note", COMPACT_TOOL_NOTE,
        provenance="ralphman.loop.context (loop constant)",
        condition="always")
    # The level-1 skills listing rides on every system prompt too,
    # resolved against the run's workspace (the worktree when the loop
    # runs in one) with the ``loop`` consumer's enable map — the loop
    # defaults (board-orchestration skills off) apply automatically.
    # Omitted entirely when nothing is resolvable/enabled (the
    # builder returns ``None``).
    composer.append(
        "skills_listing",
        build_skill_listing(
            {"skills": skills, "skillsDir": skills_dir},
            workspace=workspace, consumer="loop"),
        provenance="shared.skills.build_skill_listing (loop consumer)",
        condition="when skills resolve and are enabled for the loop")
    composer.append(
        "project_guidance", guidance,
        provenance="prompt_files / project_guidance_hint arguments",
        condition="when the configured prompt files resolve")
    # The shell the commands actually run in is described in the
    # ``run_command`` tool description (see
    # ``tools.file_tools.shell_aware_tools``), not as a run-context line.
    run_context = [
        "# Run context",
        f"Workspace: {workspace}",
    ]
    # Run-context timestamps: the model compares comment timestamps
    # against these to frame comment freshness (all local, no timezone).
    if iteration is not None:
        run_context.append(f"Iteration: {iteration}")
    if started is not None:
        run_context.append(f"Started: {_format_ts(started)}")
    if now is not None:
        run_context.append(f"Now: {_format_ts(now)}")
    run_context.extend([
        "## Goal",
        (goal or "(goal is missing or empty)").strip(),
        "## Progress record",
        (progress or "(progress record is empty)").strip(),
    ])
    composer.append(
        "run_context", "\n".join(run_context),
        provenance="goal/progress text and run metadata",
        condition="always")
    composer.append(
        "user_comments", build_comments_section(comments),
        provenance="comments argument (build_comments_section)",
        condition="when the run carries user comments")
    if collect_sections:
        return composer.render(), composer.sections()
    return composer.render()
