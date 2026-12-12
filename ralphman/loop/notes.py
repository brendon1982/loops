"""Stuck/blocked progress-record notes for the loop engine.

Split out of the former ``ralphman/loop/engine.py``: the note writers
and their section-text builders. With a :class:`ProgressStore` the note
text is built here and appended through ``progress_store.append_note``;
without one, the file-based helpers in :mod:`.progress_notes` keep
their own formatting.
"""

from __future__ import annotations

from pathlib import Path

from .progress_notes import append_blocked_note, append_stuck_note
from .state import _RunState


def write_stuck_note(state: _RunState, progress_path: Path, iteration: int,
                     outcome: dict) -> None:
    """Record the stuck diagnostic in the progress record."""
    if state.progress_store is not None:
        state.progress_store.append_note(
            stuck_note_text(iteration, outcome))
    else:
        append_stuck_note(
            progress_path, iteration,
            outcome.get("stuck_command", ""),
            outcome.get("stuck_count", 0),
            outcome.get("stuck_result", ""),
        )


def write_blocked_note(state: _RunState, progress_path: Path,
                       iteration: int, command: str) -> None:
    """Record the repeated-stuck-pattern note in the progress record."""
    if state.progress_store is not None:
        state.progress_store.append_note(
            blocked_note_text(iteration, command))
    else:
        append_blocked_note(progress_path, iteration, command)


def stuck_note_text(iteration: int, outcome: dict) -> str:
    """The stuck-note section text (store path; mirrors the file helper)."""
    from .progress_notes import fenced
    from shared.normalization import normalize_tool_result

    excerpt = normalize_tool_result(outcome.get("stuck_result", ""))
    if len(excerpt) > 1000:
        excerpt = excerpt[:1000] + "\n... [truncated]"
    return f"""## Stuck

- Iteration: {iteration}
- Identical results: {outcome.get('stuck_count', 0)}
- Do not retry unchanged. Change approach or declare the blocker.

Command:

{fenced(outcome.get('stuck_command', ''))}

Last result:

{fenced(excerpt)}
"""


def blocked_note_text(iteration: int, command: str) -> str:
    """The blocked-note section text (store path; mirrors the file helper)."""
    from .progress_notes import fenced

    return f"""## Blocked

- Iteration: {iteration}
- The same stuck command repeated across consecutive iterations.
- Stopped with `BLOCKED: repeated stuck pattern`.

Command:

{fenced(command)}
"""
