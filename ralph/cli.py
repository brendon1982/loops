"""Command-line argument parsing for the Ralph loop."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .constants import DEFAULT_BASE_URL, DEFAULT_PROGRESS_STEPS
from tools.edit_file import DEFAULT_MAX_HUNKS
from tools.search_file import (
    DEFAULT_CONTEXT_LINES,
    DEFAULT_MAX_MATCHES,
    MAX_LINE_CHARS,
    SKIP_DIRS,
)
from tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.write_file import DEFAULT_MAX_WRITE_SIZE


def _parse_bool(text: str) -> bool:
    """Parse a boolean flag value (true/false, 1/0, yes/no, on/off)."""
    lowered = str(text).strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off"):
        return False
    raise argparse.ArgumentTypeError(
        "expected a boolean (true/false), got %r" % (text,))


def _env_bool(name: str, default: bool) -> bool:
    """Read a boolean setting from the environment, falling back to default."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return _parse_bool(raw)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Minimal Ralph loop with a shell-command tool."
    )
    parser.add_argument(
        "--goal",
        help="Override the goal in GOAL.md for this run.",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path.cwd(),
        help="Workspace directory (default: current directory).",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("RALPH_MODEL", ""),
        help="Model id (default: first model from /v1/models).",
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("RALPH_BASE_URL", DEFAULT_BASE_URL),
        help=f"OpenAI-compatible base URL (default: {DEFAULT_BASE_URL}).",
    )
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=int(os.environ.get("RALPH_MAX_ITERATIONS", "10")),
        help="Outer fresh-context iterations (default: 10).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=int(os.environ.get("RALPH_MAX_STEPS", "25")),
        help="Model/tool turns per iteration (default: 25).",
    )
    parser.add_argument(
        "--command-timeout",
        type=float,
        default=float(os.environ.get("RALPH_COMMAND_TIMEOUT", "120")),
        help="Seconds before a shell command is killed (default: 120).",
    )
    parser.add_argument(
        "--max-output",
        type=int,
        default=int(os.environ.get("RALPH_MAX_OUTPUT", "8000")),
        help="Maximum command-output bytes returned to the model (default: 8000).",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=int(os.environ.get("RALPH_MAX_TOKENS", "16384")),
        help="Response token cap for the model (default: 16384).",
    )
    parser.add_argument(
        "--context-window",
        type=int,
        default=int(os.environ.get("RALPH_CONTEXT_WINDOW", "128000")),
        help="Size of the model's context window in tokens (default: 128000).",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=float(os.environ.get("RALPH_POLL_INTERVAL", str(DEFAULT_POLL_INTERVAL))),
        help="Seconds between polls of an in-flight command (default: %s)."
        % DEFAULT_POLL_INTERVAL,
    )
    parser.add_argument(
        "--kill-grace-timeout",
        type=float,
        default=float(os.environ.get(
            "RALPH_KILL_GRACE_TIMEOUT", str(DEFAULT_KILL_GRACE_TIMEOUT))),
        help="Seconds to wait for a killed process tree to exit "
        "(default: %s)." % DEFAULT_KILL_GRACE_TIMEOUT,
    )
    parser.add_argument(
        "--taskkill-timeout",
        type=float,
        default=float(os.environ.get(
            "RALPH_TASKKILL_TIMEOUT", str(DEFAULT_TASKKILL_TIMEOUT))),
        help="Timeout for the taskkill call itself, Windows only "
        "(default: %s)." % DEFAULT_TASKKILL_TIMEOUT,
    )
    parser.add_argument(
        "--max-write-size",
        type=int,
        default=int(os.environ.get(
            "RALPH_MAX_WRITE_SIZE", str(DEFAULT_MAX_WRITE_SIZE))),
        help="Maximum bytes of content in a single write_file call "
        "(default: %s)." % DEFAULT_MAX_WRITE_SIZE,
    )
    parser.add_argument(
        "--max-edit-hunks",
        type=int,
        default=int(os.environ.get(
            "RALPH_MAX_EDIT_HUNKS", str(DEFAULT_MAX_HUNKS))),
        help="Maximum number of hunks in a single edit_file call "
        "(default: %s)." % DEFAULT_MAX_HUNKS,
    )
    parser.add_argument(
        "--progress-steps",
        type=int,
        default=int(os.environ.get("RALPH_PROGRESS_STEPS", str(DEFAULT_PROGRESS_STEPS))),
        help="Model/tool turns reserved for the end-of-iteration PROGRESS.md "
        "update phase (default: %d)." % DEFAULT_PROGRESS_STEPS,
    )
    parser.add_argument(
        "--search-skip-dirs",
        default=os.environ.get(
            "RALPH_SEARCH_SKIP_DIRS",
            ",".join(sorted(SKIP_DIRS))),
        help="Comma-separated directory names skipped during search_file "
        "recursion (default: %s)." % ",".join(sorted(SKIP_DIRS)),
    )
    parser.add_argument(
        "--search-context-lines",
        type=int,
        default=int(os.environ.get(
            "RALPH_SEARCH_CONTEXT_LINES", str(DEFAULT_CONTEXT_LINES))),
        help="Default context lines for search_file matches "
        "(default: %d)." % DEFAULT_CONTEXT_LINES,
    )
    parser.add_argument(
        "--search-max-matches",
        type=int,
        default=int(os.environ.get(
            "RALPH_SEARCH_MAX_MATCHES", str(DEFAULT_MAX_MATCHES))),
        help="Default match cap for search_file (default: %d)."
        % DEFAULT_MAX_MATCHES,
    )
    parser.add_argument(
        "--search-line-max-chars",
        type=int,
        default=int(os.environ.get(
            "RALPH_SEARCH_LINE_MAX_CHARS", str(MAX_LINE_CHARS))),
        help="Per-line truncation threshold for search_file output "
        "(default: %d)." % MAX_LINE_CHARS,
    )
    parser.add_argument(
        "--code-tools-enabled",
        type=_parse_bool,
        default=_env_bool("RALPH_CODE_TOOLS_ENABLED", True),
        help="Master on/off for the code_* tools (default: true).",
    )
    parser.add_argument(
        "--code-tools-max-file-size",
        type=int,
        default=int(os.environ.get(
            "RALPH_CODE_TOOLS_MAX_FILE_SIZE", "1000000")),
        help="Skip parsing files above this byte size in the code_* tools "
        "(default: 1000000).",
    )
    parser.add_argument(
        "--code-outline-max-entries",
        type=int,
        default=int(os.environ.get(
            "RALPH_CODE_OUTLINE_MAX_ENTRIES", "50")),
        help="Cap on definitions returned by code_outline "
        "(default: 50).",
    )
    parser.add_argument(
        "--code-search-def-max-results",
        type=int,
        default=int(os.environ.get(
            "RALPH_CODE_SEARCH_DEF_MAX_RESULTS", "20")),
        help="Cap on matches returned by code_search_def "
        "(default: 20).",
    )
    parser.add_argument(
        "--code-search-def-max-bytes",
        type=int,
        default=int(os.environ.get(
            "RALPH_CODE_SEARCH_DEF_MAX_BYTES", "102400")),
        help="Output byte budget for code_search_def "
        "(default: 102400).",
    )
    parser.add_argument(
        "--code-search-node-max-results",
        type=int,
        default=int(os.environ.get(
            "RALPH_CODE_SEARCH_NODE_MAX_RESULTS", "20")),
        help="Cap on matches returned by code_search_node "
        "(default: 20).",
    )
    parser.add_argument(
        "--code-tools-dry-run-default",
        type=_parse_bool,
        default=_env_bool("RALPH_CODE_TOOLS_DRY_RUN_DEFAULT", False),
        help="When true, code_edit_node/code_wrap_node default to dry-run "
        "mode (default: false).",
    )
    parser.add_argument(
        "--code-edit-node-max-replacements",
        type=int,
        default=int(os.environ.get(
            "RALPH_CODE_EDIT_NODE_MAX_REPLACEMENTS", "50")),
        help="Cap on lines in new_text for code_edit_node "
        "(default: 50).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.environ.get("RALPH_INTERVAL", "1")),
        help="Seconds between iterations (default: 1).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print full command output and assistant text.",
    )
    args = parser.parse_args()

    if args.max_iterations < 1:
        parser.error("--max-iterations must be at least 1")
    if args.max_steps < 1:
        parser.error("--max-steps must be at least 1")
    if args.progress_steps < 1:
        parser.error("--progress-steps must be at least 1")
    if args.command_timeout <= 0:
        parser.error("--command-timeout must be positive")
    if args.max_output < 500:
        parser.error("--max-output must be at least 500")
    if args.max_tokens < 1:
        parser.error("--max-tokens must be at least 1")
    if args.context_window < 1:
        parser.error("--context-window must be at least 1")
    if args.poll_interval <= 0:
        parser.error("--poll-interval must be positive")
    if args.kill_grace_timeout <= 0:
        parser.error("--kill-grace-timeout must be positive")
    if args.taskkill_timeout <= 0:
        parser.error("--taskkill-timeout must be positive")
    if args.max_write_size < 1:
        parser.error("--max-write-size must be at least 1")
    if args.max_edit_hunks < 1:
        parser.error("--max-edit-hunks must be at least 1")
    if args.search_context_lines < 0:
        parser.error("--search-context-lines must be at least 0")
    if args.search_max_matches < 1:
        parser.error("--search-max-matches must be at least 1")
    if args.search_line_max_chars < 50:
        parser.error("--search-line-max-chars must be at least 50")
    if args.code_tools_max_file_size < 1:
        parser.error("--code-tools-max-file-size must be at least 1")
    if args.code_outline_max_entries < 1:
        parser.error("--code-outline-max-entries must be at least 1")
    if args.code_search_def_max_results < 1:
        parser.error("--code-search-def-max-results must be at least 1")
    if args.code_search_def_max_bytes < 500:
        parser.error("--code-search-def-max-bytes must be at least 500")
    if args.code_search_node_max_results < 1:
        parser.error("--code-search-node-max-results must be at least 1")
    if args.code_edit_node_max_replacements < 1:
        parser.error("--code-edit-node-max-replacements must be at least 1")
    return args
