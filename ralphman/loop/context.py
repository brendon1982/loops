"""Run-context assembly for the v2 loop: the system prompt builder.

Loop-only module, NOT a vendored copy: the system-prompt builder is a
v2 concern. Unlike v1, the v2 builder does NOT read ``PROMPT.md``: the
instruction text arrives as the ``instructions`` argument (resolved by
the scheduler from the workspace DB / global settings / default),
falling back to :data:`shared.prompts.DEFAULT_PROMPT` when empty.
"""

from __future__ import annotations

from pathlib import Path

from shared.prompts import DEFAULT_PROMPT
from shared.prompt_files import guidance_sections
from tools.code.descriptions import supported_languages_text
from tools.loop_registry_v2 import TOOLS as LOOP_TOOL_SPECS
from tools.nudge import tool_precedence_nudge


def read_text(path: Path, limit: int = 20000) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(limit + 1)
    except FileNotFoundError:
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
        parts.append("### %s" % header)
        parts.append(content.strip())
    return "\n\n".join(parts)


def build_system_prompt(
    workspace: Path,
    goal_path: Path,
    progress_path: Path,
    goal_override: str | None,
    shell_label: str,
    instructions: str | None = None,
    progress_text: str | None = None,
    prompt_files: list[str] | None = None,
    prompt_file_limit: int = 8000,
    project_guidance_hint: str = "",
) -> str:
    base = (instructions or "").strip() or DEFAULT_PROMPT
    goal = goal_override if goal_override is not None else read_text(goal_path)
    # Goal C: with a progress store the engine passes the record text
    # (already prompt-capped) via ``progress_text``; without one the
    # file fallback reads ``progress_path``.
    if progress_text is not None:
        progress = progress_text
    else:
        progress = read_text(progress_path)

    guidance = build_guidance_section(
        workspace, prompt_files, project_guidance_hint,
        per_file_cap=prompt_file_limit)

    # The tool-precedence nudge is generated from the v2 loop registry's
    # actual tool specs and appended after the base prompt, so stale
    # stored instruction text cannot hide it.
    nudge = tool_precedence_nudge(
        [spec["function"]["name"] for spec in LOOP_TOOL_SPECS],
        supported_languages_text())

    parts = [base.strip()]
    if nudge:
        parts.append(nudge)
    if guidance is not None:
        parts.append(guidance)
    parts.extend([
        "# Run context",
        f"Workspace: {workspace}",
        f"Shell: {shell_label}",
        "## Goal",
        (goal or "(goal is missing or empty)").strip(),
        "## Progress record",
        (progress or "(progress record is empty)").strip(),
    ])
    return "\n\n".join(parts)
