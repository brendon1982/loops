"""Entry point: wire the CLI, API, and iteration loop together."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import ralph as _ralph
from .cli import parse_args
from .constants import (
    DUPLICATE_BLOCK_AT,
    DUPLICATE_STOP_AT,
    DUPLICATE_WARN_AT,
)
from .context import build_system_prompt
from .iteration import run_iteration, tool_precedence_nudge
from .progress_notes import append_blocked_note, append_stuck_note


def detect_shell() -> tuple[list[str], str, str]:
    from tools.run_command import detect_shell as _detect_shell

    return _detect_shell()


def main() -> int:
    args = parse_args()
    workspace = args.workspace.expanduser().resolve()
    if not workspace.is_dir():
        raise SystemExit(f"workspace is not a directory: {workspace}")

    base_url = args.base_url.rstrip("/")
    api_key = os.environ.get("RALPH_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
    # Resolved through the package namespace so tests can patch
    # ``ralph.resolve_model`` and have the change take effect here.
    try:
        model = _ralph.resolve_model(base_url, api_key, args.model)
    except SystemExit as exc:
        # Keep the friendly CLI message instead of a traceback.
        raise SystemExit(str(exc))
    shell, shell_kind, shell_label = detect_shell()

    prompt_path = workspace / "PROMPT.md"
    goal_path = workspace / "GOAL.md"
    progress_path = workspace / "PROGRESS.md"

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    run_dir = workspace / ".ralph" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "config.json").write_text(
        json.dumps(
            {
                "base_url": base_url,
                "model": model,
                "workspace": str(workspace),
                "shell": shell_label,
                "max_iterations": args.max_iterations,
                "max_steps": args.max_steps,
                "progress_steps": args.progress_steps,
                "command_timeout": args.command_timeout,
                "max_output": args.max_output,
                "max_tokens": args.max_tokens,
                "poll_interval": args.poll_interval,
                "kill_grace_timeout": args.kill_grace_timeout,
                "taskkill_timeout": args.taskkill_timeout,
                "max_write_size": args.max_write_size,
                "max_edit_hunks": args.max_edit_hunks,
                "search_skip_dirs": args.search_skip_dirs,
                "search_context_lines": args.search_context_lines,
                "search_max_matches": args.search_max_matches,
                "search_line_max_chars": args.search_line_max_chars,
                "code_tools_enabled": args.code_tools_enabled,
                "code_tools_max_file_size": args.code_tools_max_file_size,
                "code_outline_max_entries": args.code_outline_max_entries,
                "code_search_def_max_results": args.code_search_def_max_results,
                "code_search_def_max_bytes": args.code_search_def_max_bytes,
                "code_search_node_max_results": args.code_search_node_max_results,
                "code_tools_dry_run_default": args.code_tools_dry_run_default,
                "code_edit_node_max_replacements": (
                    args.code_edit_node_max_replacements),
                "duplicate_warn_at": DUPLICATE_WARN_AT,
                "duplicate_block_at": DUPLICATE_BLOCK_AT,
                "duplicate_stop_at": DUPLICATE_STOP_AT,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    print(f"[ralph] endpoint: {base_url}")
    print(f"[ralph] model:    {model}")
    print(f"[ralph] workspace:{workspace}")
    print(f"[ralph] shell:    {shell_label}")
    print(f"[ralph] log:      {run_dir}")

    previous_stuck_key: str | None = None
    try:
        for iteration in range(1, args.max_iterations + 1):
            print(f"[ralph] iteration {iteration}/{args.max_iterations}")
            system_prompt = build_system_prompt(
                workspace,
                prompt_path,
                goal_path,
                progress_path,
                args.goal,
                shell_label,
                nudge=tool_precedence_nudge(),
            )
            (run_dir / f"iter-{iteration:02d}.system.txt").write_text(
                system_prompt, encoding="utf-8"
            )
            result = _ralph.run_iteration(
                iteration=iteration,
                max_steps=args.max_steps,
                progress_steps=args.progress_steps,
                system_prompt=system_prompt,
                workspace=workspace,
                base_url=base_url,
                api_key=api_key,
                model=model,
                shell=shell,
                shell_kind=shell_kind,
                shell_label=shell_label,
                command_timeout=args.command_timeout,
                max_output=args.max_output,
                max_tokens=args.max_tokens,
                poll_interval=args.poll_interval,
                kill_grace_timeout=args.kill_grace_timeout,
                taskkill_timeout=args.taskkill_timeout,
                max_write_size=args.max_write_size,
                max_edit_hunks=args.max_edit_hunks,
                search_skip_dirs=args.search_skip_dirs,
                search_context_lines=args.search_context_lines,
                search_max_matches=args.search_max_matches,
                search_line_max_chars=args.search_line_max_chars,
                code_tools_enabled=args.code_tools_enabled,
                code_tools_max_file_size=args.code_tools_max_file_size,
                code_outline_max_entries=args.code_outline_max_entries,
                code_search_def_max_results=args.code_search_def_max_results,
                code_search_def_max_bytes=args.code_search_def_max_bytes,
                code_search_node_max_results=args.code_search_node_max_results,
                code_tools_dry_run_default=args.code_tools_dry_run_default,
                code_edit_node_max_replacements=(
                    args.code_edit_node_max_replacements),
                log_path=run_dir / f"iter-{iteration:02d}.jsonl",
                verbose=args.verbose,
            )
            status = result.status

            if result.final:
                print(f"[ralph] final: {result.final[:2000]}")
            print(f"[ralph] iteration result: {status}")

            if status == "complete":
                print("[ralph] goal complete")
                return 0
            if status == "blocked":
                print("[ralph] blocked; see PROGRESS.md")
                return 2
            if status == "stuck":
                append_stuck_note(
                    progress_path,
                    iteration,
                    result.stuck_command,
                    result.stuck_count,
                    result.stuck_result,
                )
                print(f"[ralph] stuck on: {result.stuck_command}")
                if (
                    result.stuck_key is not None
                    and previous_stuck_key == result.stuck_key
                ):
                    append_blocked_note(
                        progress_path, iteration, result.stuck_command
                    )
                    print("BLOCKED: repeated stuck pattern")
                    return 2
                previous_stuck_key = result.stuck_key
            else:
                previous_stuck_key = None

            if iteration < args.max_iterations and args.interval > 0:
                time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n[ralph] interrupted")
        return 130
    except RuntimeError as exc:
        print(f"[ralph] error: {exc}", file=sys.stderr)
        return 1

    print("[ralph] max iterations reached without completion")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
