"""The Ralph loop program.

The implementation lives in cohesive modules:

- ``constants``: shared regexes, thresholds, and defaults.
- ``prompts``: the default system prompt and in-iteration instructions.
- ``normalization``: tool-result and tool-call normalisation.
- ``duplicates``: duplicate-command detection keys and state.
- ``api``: OpenAI-compatible HTTP access (requests, model, chat).
- ``context``: system-prompt assembly and run logging.
- ``progress_notes``: PROGRESS.md section appends (stuck/blocked notes).
- ``iteration``: the per-iteration model/tool loop.
- ``cli``: argument parsing.
- ``main``: the entry point that wires everything together.

This package re-exports the public surface so ``import ralph`` keeps
working unchanged.
"""

from tools.loop_registry import ToolOutcome, execute_tool

from .api import api_request, chat, resolve_model
from .cli import parse_args
from .constants import (
    BLOCKED_RE,
    COMPLETE_RE,
    DEFAULT_BASE_URL,
    DEFAULT_PROGRESS_STEPS,
    DUPLICATE_BLOCK_AT,
    DUPLICATE_STOP_AT,
    DUPLICATE_WARN_AT,
    DURATION_LINE_RE,
)
from .context import append_jsonl, build_system_prompt, read_text
from .duplicates import DuplicateState, command_key
from .iteration import IterationResult, run_iteration, tool_precedence_nudge
from .main import detect_shell, main
from .normalization import normalize_tool_calls, normalize_tool_result
from .progress_notes import (
    append_blocked_note,
    append_progress_section,
    append_stuck_note,
    fenced,
)
from .prompts import DEFAULT_PROMPT, progress_message, reflection_message

__all__ = [
    "BLOCKED_RE",
    "COMPLETE_RE",
    "DEFAULT_BASE_URL",
    "DEFAULT_PROGRESS_STEPS",
    "DEFAULT_PROMPT",
    "DUPLICATE_BLOCK_AT",
    "DUPLICATE_STOP_AT",
    "DUPLICATE_WARN_AT",
    "DURATION_LINE_RE",
    "DuplicateState",
    "ToolOutcome",
    "execute_tool",
    "IterationResult",
    "tool_precedence_nudge",
    "api_request",
    "append_blocked_note",
    "append_jsonl",
    "append_progress_section",
    "append_stuck_note",
    "build_system_prompt",
    "chat",
    "command_key",
    "detect_shell",
    "fenced",
    "main",
    "normalize_tool_calls",
    "normalize_tool_result",
    "parse_args",
    "progress_message",
    "read_text",
    "reflection_message",
    "resolve_model",
    "run_iteration",
]
