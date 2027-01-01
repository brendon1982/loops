"""The `run_command` tool: run one non-interactive shell command."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

from ralphman.shared.clock import Clock, RealClock
from tools.support.hedge_truncation import truncate_hedged

TOOL_NAME = "run_command"

#: Defaults for the tunable knobs. These match the values this module used
#: to hard-code; the loop flows configured settings in through
#: ``tools.core.make_execute_tool`` (see ``ralphman/loop/settings.py`` and
#: ``ralphman/settings.py`` for the configuration channels).
DEFAULT_POLL_INTERVAL = 0.25
DEFAULT_KILL_GRACE_TIMEOUT = 5.0
DEFAULT_TASKKILL_TIMEOUT = 10.0

TOOL_SPEC = {
    "type": "function",
    "short_description": "run one non-interactive shell "
                         "command in the workspace",
    "function": {
        "name": TOOL_NAME,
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


#: Base sentence of the run_command description. TOOL_SPEC carries it as
#: a static literal; the shell-aware builder appends the shell clause on
#: top of it so both wordings stay in sync.
BASE_DESCRIPTION = (
    "Run one non-interactive shell command in the workspace. "
    "Returns exit code, duration, and combined stdout/stderr."
)

# Stand-in command used to probe shell_argv's real argument layout so the
# description's invocation clause cannot drift from what actually runs.
_ARGV_PROBE = "\x00command\x00"


def shell_invocation_clause(
    shell: list[str], kind: str, human_label: str
) -> str:
    """Return the clause describing how a command reaches ``shell``.

    The flag layout is probed from :func:`shell_argv` itself (never
    restated as a literal) so the description stays in sync with the
    argv that actually executes.
    """
    argv = shell_argv(shell, kind, _ARGV_PROBE)
    flags = " ".join(argv[len(shell):-1])
    return (
        f"Commands run through {human_label} "
        f"(`{' '.join(shell)} {flags} \"<command>\"`)."
    )


def build_shell_aware_description(
    shell: list[str], kind: str, human_label: str
) -> str:
    """Compose the ``run_command`` description for a resolved shell.

    Pure and argument-driven: takes the resolved shell triple (as
    returned by :func:`detect_shell`, or an injected shell) and never
    consults the environment, so the description always matches what
    actually executes.
    """
    return f"{BASE_DESCRIPTION} {shell_invocation_clause(shell, kind, human_label)}"


def detect_shell() -> tuple[list[str], str, str]:
    """Return ([executable], invocation_kind, human_label)."""
    override = os.environ.get("RALPH_SHELL")
    if override:
        executable = shutil.which(override) or override
        if not Path(executable).is_file() and shutil.which(executable) is None:
            raise SystemExit(f"RALPH_SHELL not found: {override}")
        name = Path(executable).name.lower()
        if name.startswith("cmd"):
            kind = "cmd"
        elif "pwsh" in name or "powershell" in name:
            kind = "powershell"
        else:
            kind = "posix"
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
        pwsh = shutil.which("pwsh")
        if pwsh:
            return [pwsh], "powershell", "PowerShell"
        powershell = shutil.which("powershell")
        if powershell:
            return [powershell], "powershell", "PowerShell"
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec], "cmd", "cmd.exe"

    bash = shutil.which("bash")
    if bash:
        return [bash], "posix", bash
    return ["/bin/sh"], "posix", "/bin/sh"


def shell_argv(shell: list[str], kind: str, command: str) -> list[str]:
    if kind == "cmd":
        return [*shell, "/d", "/s", "/c", command]
    if kind == "powershell":
        return [*shell, "-NoProfile", "-NonInteractive", "-Command", command]
    return [*shell, "-c", command]


def kill_tree(
    process: subprocess.Popen[bytes],
    taskkill_timeout: float = DEFAULT_TASKKILL_TIMEOUT,
) -> None:
    """Kill the process tree of ``process``.

    ``taskkill_timeout`` bounds the ``taskkill`` call itself on Windows.
    """
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=taskkill_timeout,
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
    cancel_check=None,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    kill_grace_timeout: float = DEFAULT_KILL_GRACE_TIMEOUT,
    taskkill_timeout: float = DEFAULT_TASKKILL_TIMEOUT,
    clock: Clock | None = None,
) -> tuple[str, int | None, float, bool]:
    """Run a command and return (model_visible_result, exit_code, seconds, timed_out).

    ``cancel_check`` (optional) is polled while the command runs; when it
    returns True the process tree is killed via :func:`kill_tree` and the
    result is marked ``cancelled: true``.

    ``poll_interval`` is how often the in-flight subprocess is polled;
    ``kill_grace_timeout`` bounds the wait after a kill; ``taskkill_timeout``
    bounds the ``taskkill`` call on Windows. All three default to the values
    this module used to hard-code. ``clock`` (optional) is the timing seam
    (default :class:`~ralphman.shared.clock.RealClock`): the deadline and elapsed
    measurement run through it so tests can inject a virtual clock.
    """
    command = command.strip()
    if not command:
        return "error: empty command", None, 0.0, False

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    argv = shell_argv(shell, shell_kind, command)
    clock = clock if clock is not None else RealClock()
    started = clock.monotonic()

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
        cancelled = False
        deadline = clock.monotonic() + timeout
        while True:
            try:
                process.wait(timeout=poll_interval)
                break
            except subprocess.TimeoutExpired:
                if cancel_check is not None and cancel_check():
                    cancelled = True
                    kill_tree(process, taskkill_timeout=taskkill_timeout)
                    try:
                        process.wait(timeout=kill_grace_timeout)
                    except subprocess.TimeoutExpired:
                        pass
                    break
                if clock.monotonic() >= deadline:
                    timed_out = True
                    kill_tree(process, taskkill_timeout=taskkill_timeout)
                    try:
                        process.wait(timeout=kill_grace_timeout)
                    except subprocess.TimeoutExpired:
                        pass
                    break

        elapsed = clock.monotonic() - started
        output.seek(0)
        raw = output.read()
        # Character ceiling, applied to the DECODED text: ``max_output``
        # is a CHAR cap (the unit every user-facing result cap uses).
        # Decode-first is deliberate: the stream is fully captured by
        # the subprocess lifetime anyway, and cutting bytes could split
        # a multi-byte char at a seam; cutting decoded chars cannot.
        text = raw.decode("utf-8", errors="replace")
        total_chars = len(text)
        truncated = total_chars > max_output
        if truncated:
            text = truncate_hedged(
                text, max_output, "maxOutput",
                marker_template=("\n... truncated: %d chars omitted "
                                 "(%s=%d) ...\n"))
        text = text.rstrip()
    header = [
        f"exit_code: {process.returncode}",
        f"duration: {elapsed:.2f}s",
    ]
    if timed_out:
        header.append(f"timed_out: true (limit {timeout:g}s)")
    if cancelled:
        header.append("cancelled: true")
    if truncated:
        header.append(f"output_truncated: true "
                      f"({total_chars} chars total)")
    header.append("output:")
    header.append(text or "(no output)")
    return "\n".join(header), process.returncode, elapsed, timed_out
