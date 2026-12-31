"""Shared shell-triple resolution for loop-like runtimes.

The loop engine (``ralphman/loop/``) and the subagent runner
(``ralphman/subagent/``) both execute ``run_command`` through the
``tools/`` dispatch, which needs the shell triple (command, kind,
label). This module holds the one implementation both import, so the
two packages no longer carry a copy each.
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
