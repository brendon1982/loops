"""Loop settings for the ralph2 engine.

A plain dataclass with the same knobs the ``ralph/`` CLI exposes, so the
scheduler (goal 03) can construct one per card without argparse.
"""

from __future__ import annotations

from dataclasses import dataclass

from ralph.constants import (
    DEFAULT_BASE_URL,
    DEFAULT_PROGRESS_STEPS,
    DUPLICATE_BLOCK_AT,
    DUPLICATE_STOP_AT,
    DUPLICATE_WARN_AT,
)


@dataclass
class Settings:
    """Configuration for one :func:`ralph2.engine.run_loop` run."""

    base_url: str = DEFAULT_BASE_URL
    api_key: str = ""
    model: str = ""
    max_iterations: int = 10
    max_steps: int = 25
    progress_steps: int = DEFAULT_PROGRESS_STEPS
    command_timeout: float = 120.0
    max_output: int = 8000
    max_tokens: int = 16384
    #: How many times a truncated XML tool call may be retried within
    #: one iteration before the iteration ends with ``no_action``.
    max_truncated_tool_call_retries: int = 2
    interval: float = 0.0
    duplicate_warn_at: int = DUPLICATE_WARN_AT
    duplicate_block_at: int = DUPLICATE_BLOCK_AT
    duplicate_stop_at: int = DUPLICATE_STOP_AT