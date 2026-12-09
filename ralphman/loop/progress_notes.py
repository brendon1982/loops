"""PROGRESS.md maintenance: appending sections and stuck/blocked notes.

Loop-only fallback, NOT a vendored copy: the production scheduler path
always passes a :class:`~ralphman.loop.progress_store.ProgressStore` and never
touches these file writers. They exist for standalone ``run_loop`` calls
without a store (CLI use, tests, ``tools/verify_log_exporter.py``).
"""

from __future__ import annotations

import sys
from pathlib import Path

from shared.normalization import normalize_tool_result


def append_progress_section(progress_path: Path, section: str) -> None:
    try:
        existing = progress_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        existing = ""
    except OSError as exc:
        print(f"[ralphman.loop] warning: could not read {progress_path}: {exc}", file=sys.stderr)
        return

    body = existing.rstrip()
    if body:
        body += "\n\n"
    body += section.strip() + "\n"
    try:
        progress_path.write_text(body, encoding="utf-8")
    except OSError as exc:
        print(f"[ralphman.loop] warning: could not write {progress_path}: {exc}", file=sys.stderr)


def fenced(text: str) -> str:
    return "```text\n" + text.replace("```", "'''") + "\n```"


def append_stuck_note(
    progress_path: Path,
    iteration: int,
    command: str,
    count: int,
    last_result: str,
) -> None:
    excerpt = normalize_tool_result(last_result)
    if len(excerpt) > 1000:
        excerpt = excerpt[:1000] + "\n... [truncated]"
    section = f"""## Stuck

- Iteration: {iteration}
- Identical results: {count}
- Do not retry unchanged. Change approach or declare the blocker.

Command:

{fenced(command)}

Last result:

{fenced(excerpt)}
"""
    append_progress_section(progress_path, section)


def append_blocked_note(progress_path: Path, iteration: int, command: str) -> None:
    section = f"""## Blocked

- Iteration: {iteration}
- The same stuck command repeated across consecutive iterations.
- Stopped with `BLOCKED: repeated stuck pattern`.

Command:

{fenced(command)}
"""
    append_progress_section(progress_path, section)
