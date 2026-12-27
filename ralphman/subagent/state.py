"""Shell-triple resolution for the subagent runner.

The runner executes ``run_command`` through the shared ``tools/``
dispatch, which needs the shell triple (command, kind, label). This
module is the subagent's copy of the loop's ``resolve_shell`` helper —
the host shell detection from ``tools.file_tools.run_command`` when the caller
passes no shell — kept local so the runner imports nothing from the
board loop package (``ralphman/loop/``), which owns its own copy.
"""

from __future__ import annotations


def resolve_shell(shell: list[str] | None,
                  shell_kind: str | None,
                  shell_label: str | None) -> tuple[list[str], str, str]:
    """Resolve the shell triple, defaulting to host shell detection.

    When the caller passes no shell, :func:`tools.file_tools.run_command.
    detect_shell` picks the host shell; explicit values are normalised
    to non-empty strings.
    """
    if shell is None:
        from tools.file_tools.run_command import detect_shell

        shell, shell_kind, shell_label = detect_shell()
    return list(shell), shell_kind or "posix", shell_label or " ".join(shell)
