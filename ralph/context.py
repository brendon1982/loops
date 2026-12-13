"""Run-context assembly: the system prompt and run logging."""

from __future__ import annotations

import json
from pathlib import Path

from .prompts import DEFAULT_PROMPT


def read_text(path: Path, limit: int = 20000) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(limit + 1)
    except FileNotFoundError:
        return None
    if len(text) > limit:
        text = text[:limit] + "\n\n... [truncated by ralph.py]"
    return text


#: Workspace-relative guidance files injected into the system prompt.
#: The v1 loop is a frozen island and cannot import the shared
#: prompt-files helper, so it reads a fixed list directly. Missing or
#: unreadable files are skipped silently.
GUIDANCE_FILES = ("AGENTS.md",)

#: Preamble line injected above the guidance sections.
GUIDANCE_HINT = (
    "The following files contain project conventions. Follow them "
    "when writing or editing code."
)


def build_guidance_section(
    workspace: Path,
    guidance_files: tuple[str, ...] = GUIDANCE_FILES,
    hint: str = GUIDANCE_HINT,
    per_file_cap: int = 8000,
) -> str | None:
    """Return the ``## Project guidance`` section, or ``None`` when empty.

    Reads each workspace-relative guidance file with :func:`read_text`
    (capped, truncation-marked); missing or unreadable files are skipped
    silently, mirroring the shared helper's behavior without importing
    it (the v1 island forbids ``shared`` imports).
    """
    parts: list[str] = []
    for rel_path in guidance_files:
        content = read_text(workspace / rel_path, limit=per_file_cap)
        if content is None:
            continue
        parts.append("### %s" % rel_path)
        parts.append(content.strip())
    if not parts:
        return None
    header = ["## Project guidance"]
    hint = (hint or "").strip()
    if hint:
        header.append(hint)
    header.extend(parts)
    return "\n\n".join(header)


def build_system_prompt(
    workspace: Path,
    prompt_path: Path,
    goal_path: Path,
    progress_path: Path,
    goal_override: str | None,
    shell_label: str,
    nudge: str = "",
    guidance_files: tuple[str, ...] = GUIDANCE_FILES,
) -> str:
    base = read_text(prompt_path) or DEFAULT_PROMPT
    goal = goal_override if goal_override is not None else read_text(goal_path)
    progress = read_text(progress_path)
    guidance = build_guidance_section(workspace, guidance_files)

    parts = [base.strip(), nudge.strip()]
    if guidance is not None:
        parts.append(guidance)
    parts.extend([
        "# Run context",
        f"Workspace: {workspace}",
        f"Shell: {shell_label}",
        "## GOAL.md",
        (goal or "(GOAL.md is missing or empty)").strip(),
        "## PROGRESS.md",
        (progress or "(PROGRESS.md is missing or empty)").strip(),
    ])
    return "\n\n".join(parts)


def append_jsonl(path: Path, event: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
