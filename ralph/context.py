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


def build_system_prompt(
    workspace: Path,
    prompt_path: Path,
    goal_path: Path,
    progress_path: Path,
    goal_override: str | None,
    shell_label: str,
    nudge: str = "",
) -> str:
    base = read_text(prompt_path) or DEFAULT_PROMPT
    goal = goal_override if goal_override is not None else read_text(goal_path)
    progress = read_text(progress_path)

    return "\n\n".join(
        [
            base.strip(),
            nudge.strip(),
            "# Run context",
            f"Workspace: {workspace}",
            f"Shell: {shell_label}",
            "## GOAL.md",
            (goal or "(GOAL.md is missing or empty)").strip(),
            "## PROGRESS.md",
            (progress or "(PROGRESS.md is missing or empty)").strip(),
        ]
    )


def append_jsonl(path: Path, event: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
