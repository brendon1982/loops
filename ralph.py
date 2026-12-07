#!/usr/bin/env python3
"""A minimal Ralph loop with one tool: run_command.

Each iteration starts a fresh model conversation. Durable state lives in
GOAL.md, PROGRESS.md, and the workspace itself.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

COMPLETE_RE = re.compile(r"<promise>\s*COMPLETE\s*</promise>", re.I)
BLOCKED_RE = re.compile(r"<promise>\s*BLOCKED\s*</promise>", re.I)
DURATION_LINE_RE = re.compile(r"(?m)^duration: .*\n?")
DUPLICATE_WARN_AT = 2
DUPLICATE_BLOCK_AT = 3
DUPLICATE_STOP_AT = 4
DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"


@dataclass
class DuplicateState:
    last_result: str
    same_count: int = 1
    blocked_count: int = 0


@dataclass
class IterationResult:
    status: str
    final: str = ""
    stuck_key: str | None = None
    stuck_command: str = ""
    stuck_count: int = 0
    stuck_result: str = ""


def command_key(name: str, command: str) -> str:
    return f"{name}\x00{command.strip()}"


def normalize_tool_result(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = DURATION_LINE_RE.sub("", text, count=1)
    return text.strip()


def reflection_message(command: str) -> str:
    return f"""You are stuck. You have run this command repeatedly and received the
same result:

  {command}

Do not run it again. Before your next tool call:
1. State in one sentence why the result is not progress.
2. Name one different action.
3. If no different action can work, write the blocker to PROGRESS.md
   and output <promise>BLOCKED</promise>."""

DEFAULT_PROMPT = """\
You are Ralph, an autonomous coding agent. You are one iteration of a loop.
Previous iterations persist only through files in the workspace and through git.

You have exactly one tool: `run_command`. It runs a non-interactive shell
command in the workspace and returns its exit code and output.

Work in small, verifiable steps:
1. Inspect the current state before changing anything.
2. Pick the smallest next action that advances GOAL.md.
3. Call `run_command` with one command.
4. Read the result. If it failed, diagnose it before retrying.
5. Update PROGRESS.md after each meaningful step.

When the goal is fully achieved and verified, output exactly
`<promise>COMPLETE</promise>` and make no tool call.
If the goal cannot proceed for an environmental reason, write the blocker to
PROGRESS.md, output `<promise>BLOCKED</promise>`, and make no tool call.

Rules:
- Never claim work you did not actually run.
- Never run interactive commands or commands that wait for stdin.
- Keep changes inside the workspace unless the goal explicitly requires otherwise.
- Prefer the narrowest useful test over a full suite.
- Do not push to a remote or publish anything.
"""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": (
                "Run one non-interactive shell command in the workspace. "
                "Returns exit code, duration, and combined stdout/stderr."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute.",
                    }
                },
                "required": ["command"],
                "additionalProperties": False,
            },
        },
    }
]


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
    if args.command_timeout <= 0:
        parser.error("--command-timeout must be positive")
    if args.max_output < 500:
        parser.error("--max-output must be at least 500")
    return args


def read_text(path: Path, limit: int = 20000) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            text = handle.read(limit + 1)
    except FileNotFoundError:
        return None
    if len(text) > limit:
        text = text[:limit] + "\n\n... [truncated by ralph.py]"
    return text


def detect_shell() -> tuple[list[str], str, str]:
    """Return ([executable], invocation_kind, human_label)."""
    override = os.environ.get("RALPH_SHELL")
    if override:
        executable = shutil.which(override) or override
        if not Path(executable).is_file() and shutil.which(executable) is None:
            raise SystemExit(f"RALPH_SHELL not found: {override}")
        kind = "cmd" if Path(executable).name.lower().startswith("cmd") else "posix"
        return [executable], kind, str(executable)

    if os.name == "nt":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Git/bin/bash.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Git/bin/bash.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Git/bin/bash.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return [str(candidate)], "posix", "Git Bash"
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec], "cmd", "cmd.exe"

    bash = shutil.which("bash")
    if bash:
        return [bash], "posix", bash
    return ["/bin/sh"], "posix", "/bin/sh"


def shell_argv(shell: list[str], kind: str, command: str) -> list[str]:
    if kind == "cmd":
        return [*shell, "/d", "/s", "/c", command]
    return [*shell, "-c", command]


def kill_tree(process: subprocess.Popen[bytes]) -> None:
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        try:
            process.kill()
        except OSError:
            pass


def run_command(
    command: str,
    workspace: Path,
    shell: list[str],
    shell_kind: str,
    timeout: float,
    max_output: int,
) -> tuple[str, int | None, float, bool]:
    """Run a command and return (model_visible_result, exit_code, seconds, timed_out)."""
    command = command.strip()
    if not command:
        return "error: empty command", None, 0.0, False

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    argv = shell_argv(shell, shell_kind, command)
    started = time.monotonic()

    with tempfile.TemporaryFile() as output:
        kwargs: dict[str, object] = {}
        if os.name == "posix":
            kwargs["start_new_session"] = True
        elif os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            process = subprocess.Popen(
                argv,
                cwd=str(workspace),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=env,
                **kwargs,
            )
        except OSError as exc:
            return f"error: could not start shell: {exc}", None, 0.0, False

        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_tree(process)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

        elapsed = time.monotonic() - started
        size = output.tell()
        output.seek(0)
        if size <= max_output:
            raw = output.read()
        else:
            head = output.read(max_output // 3)
            output.seek(max(0, size - (max_output - len(head))))
            raw = head + b"\n... [output truncated] ...\n" + output.read()

    text = raw.decode("utf-8", errors="replace").rstrip()
    header = [
        f"exit_code: {process.returncode}",
        f"duration: {elapsed:.2f}s",
    ]
    if timed_out:
        header.append(f"timed_out: true (limit {timeout:g}s)")
    if size > max_output:
        header.append(f"output_truncated: true ({size} bytes total)")
    header.append("output:")
    header.append(text or "(no output)")
    return "\n".join(header), process.returncode, elapsed, timed_out


def api_request(
    base_url: str,
    path: str,
    api_key: str,
    payload: dict | None = None,
    timeout: float = 600,
) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    last_error: Exception | None = None

    for attempt in range(4):
        request = urllib.request.Request(
            base_url.rstrip("/") + path,
            data=body,
            method="POST" if body is not None else "GET",
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:2000]
            last_error = RuntimeError(f"HTTP {exc.code} from {path}: {detail}")
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                break
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            last_error = exc
            if attempt == 3:
                break
        time.sleep(2**attempt)

    raise RuntimeError(f"request to {base_url.rstrip('/')}{path} failed: {last_error}")


def resolve_model(base_url: str, api_key: str, requested: str) -> str:
    if requested:
        return requested
    response = api_request(base_url, "/models", api_key)
    models = response.get("data") or response.get("models") or []
    if not models:
        raise SystemExit("no models returned by /v1/models; pass --model")
    return str(models[0]["id"])


def chat(base_url: str, api_key: str, model: str, messages: list[dict]) -> dict:
    response = api_request(
        base_url,
        "/chat/completions",
        api_key,
        {
            "model": model,
            "messages": messages,
            "tools": TOOLS,
            "tool_choice": "auto",
            "temperature": 0,
            "max_tokens": 4096,
        },
    )
    choices = response.get("choices") or []
    if not choices:
        raise RuntimeError(f"no choices in response: {response}")
    return choices[0].get("message") or {}


def build_system_prompt(
    workspace: Path,
    prompt_path: Path,
    goal_path: Path,
    progress_path: Path,
    goal_override: str | None,
    shell_label: str,
) -> str:
    base = read_text(prompt_path) or DEFAULT_PROMPT
    goal = goal_override if goal_override is not None else read_text(goal_path)
    progress = read_text(progress_path)

    return "\n\n".join(
        [
            base.strip(),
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


def append_progress_section(progress_path: Path, section: str) -> None:
    try:
        existing = progress_path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        existing = ""
    except OSError as exc:
        print(f"[ralph] warning: could not read {progress_path}: {exc}", file=sys.stderr)
        return

    body = existing.rstrip()
    if body:
        body += "\n\n"
    body += section.strip() + "\n"
    try:
        progress_path.write_text(body, encoding="utf-8")
    except OSError as exc:
        print(f"[ralph] warning: could not write {progress_path}: {exc}", file=sys.stderr)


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


def normalize_tool_calls(tool_calls: list[dict], step: int) -> list[dict]:
    normalized = []
    for index, call in enumerate(tool_calls):
        function = call.get("function") or {}
        arguments = function.get("arguments", "{}")
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments)
        normalized.append(
            {
                "id": call.get("id") or f"call_{step}_{index}",
                "type": "function",
                "function": {
                    "name": function.get("name", ""),
                    "arguments": arguments,
                },
            }
        )
    return normalized


def run_iteration(
    *,
    iteration: int,
    max_steps: int,
    system_prompt: str,
    workspace: Path,
    base_url: str,
    api_key: str,
    model: str,
    shell: list[str],
    shell_kind: str,
    shell_label: str,
    command_timeout: float,
    max_output: int,
    log_path: Path,
    verbose: bool,
) -> IterationResult:
    duplicate_states: dict[str, DuplicateState] = {}
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": (
                "Begin this iteration. Inspect the current workspace, then take "
                "the next step toward GOAL.md. Use run_command for every action."
            ),
        },
    ]
    append_jsonl(
        log_path,
        {
            "event": "iteration_start",
            "iteration": iteration,
            "model": model,
            "shell": shell_label,
        },
    )

    for step in range(1, max_steps + 1):
        message = chat(base_url, api_key, model, messages)
        content = (message.get("content") or "").strip()
        raw_calls = message.get("tool_calls") or []
        calls = normalize_tool_calls(raw_calls, step)

        append_jsonl(
            log_path,
            {
                "event": "assistant",
                "iteration": iteration,
                "step": step,
                "content": content,
                "tool_calls": calls,
            },
        )

        if verbose and content:
            print(f"[ralph]   assistant: {content}")

        if calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": content or None,
                    "tool_calls": calls,
                }
            )
            blocked_commands: list[str] = []
            stuck_info: IterationResult | None = None

            for call in calls:
                call_id = call["id"]
                name = call["function"]["name"]
                raw_arguments = call["function"]["arguments"]
                skipped = False

                if stuck_info is not None:
                    skipped = True
                    result = (
                        "error: iteration stopped after a duplicate loop; "
                        "this command was not run"
                    )
                    exit_code = None
                    elapsed = 0.0
                    timed_out = False
                    command = ""
                elif name != "run_command":
                    result = f"error: unknown tool {name!r}; only run_command exists"
                    exit_code = None
                    elapsed = 0.0
                    timed_out = False
                    command = ""
                else:
                    try:
                        arguments = json.loads(raw_arguments or "{}")
                        command = str(arguments.get("command", ""))
                    except json.JSONDecodeError as exc:
                        result = f"error: tool arguments are not valid JSON: {exc}"
                        exit_code = None
                        elapsed = 0.0
                        timed_out = False
                        command = ""
                    else:
                        key = command_key(name, command)
                        state = duplicate_states.get(key)
                        if state is not None and state.same_count >= DUPLICATE_BLOCK_AT - 1:
                            attempts = state.same_count + state.blocked_count + 1
                            result = (
                                "error: duplicate command blocked\n"
                                f"This command has produced the same result "
                                f"{state.same_count} times and was not run again.\n"
                                f"command: {command}"
                            )
                            exit_code = None
                            elapsed = 0.0
                            timed_out = False
                            append_jsonl(
                                log_path,
                                {
                                    "event": "duplicate_blocked",
                                    "iteration": iteration,
                                    "step": step,
                                    "command": command,
                                    "count": attempts,
                                },
                            )
                            if attempts >= DUPLICATE_STOP_AT:
                                result += "\niteration stopped: duplicate loop"
                                stuck_info = IterationResult(
                                    status="stuck",
                                    final=f"stuck: {command}",
                                    stuck_key=key,
                                    stuck_command=command,
                                    stuck_count=attempts,
                                    stuck_result=state.last_result,
                                )
                                append_jsonl(
                                    log_path,
                                    {
                                        "event": "stuck",
                                        "iteration": iteration,
                                        "step": step,
                                        "command": command,
                                        "count": attempts,
                                    },
                                )
                                print(
                                    f"[ralph]   step {step}: duplicate loop stopped: "
                                    f"{command}"
                                )
                            else:
                                state.blocked_count += 1
                                blocked_commands.append(command)
                                print(
                                    f"[ralph]   step {step}: duplicate blocked: {command}"
                                )
                        else:
                            if verbose:
                                print(f"[ralph]   step {step}: {command}")
                            result, exit_code, elapsed, timed_out = run_command(
                                command,
                                workspace,
                                shell,
                                shell_kind,
                                command_timeout,
                                max_output,
                            )
                            normalized = normalize_tool_result(result)
                            if state is None or normalized != state.last_result:
                                state = DuplicateState(last_result=normalized)
                            else:
                                state.same_count += 1
                                state.blocked_count = 0
                            duplicate_states[key] = state
                            if state.same_count == DUPLICATE_WARN_AT:
                                result += (
                                    "\nwarning: this command and result have now "
                                    f"occurred {state.same_count} times."
                                )
                                append_jsonl(
                                    log_path,
                                    {
                                        "event": "duplicate_warning",
                                        "iteration": iteration,
                                        "step": step,
                                        "command": command,
                                        "count": state.same_count,
                                    },
                                )
                            print(
                                f"[ralph]   step {step}: run_command -> "
                                f"exit={exit_code} {elapsed:.2f}s"
                                + (" TIMEOUT" if timed_out else "")
                            )
                            if verbose:
                                print(result)

                append_jsonl(
                    log_path,
                    {
                        "event": "tool_result",
                        "iteration": iteration,
                        "step": step,
                        "call_id": call_id,
                        "name": name,
                        "command": command,
                        "exit_code": exit_code,
                        "duration_s": round(elapsed, 3),
                        "timed_out": timed_out,
                        "result": result,
                        "skipped": skipped,
                    },
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": result,
                    }
                )

            if stuck_info is not None:
                return stuck_info
            if blocked_commands:
                messages.append(
                    {
                        "role": "user",
                        "content": reflection_message(blocked_commands[0]),
                    }
                )
                append_jsonl(
                    log_path,
                    {
                        "event": "reflection",
                        "iteration": iteration,
                        "step": step,
                        "command": blocked_commands[0],
                    },
                )
            continue

        if content:
            if COMPLETE_RE.search(content):
                append_jsonl(
                    log_path,
                    {"event": "complete", "iteration": iteration, "content": content},
                )
                return IterationResult("complete", content)
            if BLOCKED_RE.search(content):
                append_jsonl(
                    log_path,
                    {"event": "blocked", "iteration": iteration, "content": content},
                )
                return IterationResult("blocked", content)

            print("[ralph]   assistant stopped without a tool call")
            append_jsonl(
                log_path,
                {"event": "no_action", "iteration": iteration, "content": content},
            )
            return IterationResult("no_action", content)

        print("[ralph]   empty assistant response")
        append_jsonl(
            log_path,
            {"event": "empty_response", "iteration": iteration},
        )
        return IterationResult("empty", "")

    append_jsonl(
        log_path,
        {"event": "step_limit", "iteration": iteration, "max_steps": max_steps},
    )
    return IterationResult("step_limit", "")


def main() -> int:
    args = parse_args()
    workspace = args.workspace.expanduser().resolve()
    if not workspace.is_dir():
        raise SystemExit(f"workspace is not a directory: {workspace}")

    base_url = args.base_url.rstrip("/")
    api_key = os.environ.get("RALPH_API_KEY") or os.environ.get("OPENAI_API_KEY", "")
    model = resolve_model(base_url, api_key, args.model)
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
                "command_timeout": args.command_timeout,
                "max_output": args.max_output,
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
            )
            (run_dir / f"iter-{iteration:02d}.system.txt").write_text(
                system_prompt, encoding="utf-8"
            )
            result = run_iteration(
                iteration=iteration,
                max_steps=args.max_steps,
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
