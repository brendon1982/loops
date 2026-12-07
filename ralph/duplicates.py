"""Duplicate-command detection.

Each tool call is mapped to a semantic key; repeated calls that produce the
same normalised result are counted, warned about, blocked, and eventually
stop the iteration.
"""

from __future__ import annotations

from dataclasses import dataclass

from tools.intent import operation_key


@dataclass
class DuplicateState:
    last_result: str
    same_count: int = 1
    blocked_count: int = 0


def command_key(name: str, arguments: dict) -> str:
    """Duplicate-detection key for one tool call.

    `run_command` uses the semantic intent signature, so commands that
    differ in text but touch the same target collapse to one intent. The
    structured file tools use an exact hash of the canonical arguments,
    so distinct operations (different line ranges, content, or edit
    hunks) are never treated as duplicates of each other.
    """
    return operation_key(name, arguments)
