"""Command-line argument parsing for the Ralph loop."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .constants import DEFAULT_BASE_URL, DEFAULT_PROGRESS_STEPS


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
        "--progress-steps",
        type=int,
        default=int(os.environ.get("RALPH_PROGRESS_STEPS", str(DEFAULT_PROGRESS_STEPS))),
        help="Model/tool turns reserved for the end-of-iteration PROGRESS.md "
        "update phase (default: %d)." % DEFAULT_PROGRESS_STEPS,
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
    return args
