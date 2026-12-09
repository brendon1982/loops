"""Run-context assembly for the ralph2 loop: the system prompt builder.

Vendored from ``ralph/context.py`` for the v2 loop. The v1 package is a
frozen disaster-recovery loop, so v2 keeps its own copy. Unlike v1, the
v2 builder does NOT read ``PROMPT.md``: the instruction text arrives as
the ``instructions`` argument (resolved by the scheduler from the
workspace DB / global settings / default), falling back to
:data:`ralph2.prompts.DEFAULT_PROMPT` when empty.
"""

from __future__ import annotations

from pathlib import Path

from .prompts import DEFAULT_PROMPT


def read_text(path: Path, limit: int = 20000) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(limit + 1)
    except FileNotFoundError:
        return None
    if len(text) > limit:
        text = text[:limit] + "\n\n... [truncated by ralph2]"
    return text


def build_system_prompt(
    workspace: Path,
    goal_path: Path,
    progress_path: Path,
    goal_override: str | None,
    shell_label: str,
    instructions: str | None = None,
    progress_text: str | None = None,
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

    return "\n\n".join(
        [
            base.strip(),
            "# Run context",
            f"Workspace: {workspace}",
            f"Shell: {shell_label}",
            "## GOAL.md",
            (goal or "(GOAL.md is missing or empty)").strip(),
            "## Progress record",
            (progress or "(progress record is empty)").strip(),
        ]
    )
