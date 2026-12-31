"""Shell-triple resolution for the subagent runner.

The runner executes ``run_command`` through the shared ``tools/``
dispatch, which needs the shell triple (command, kind, label). The
resolution lives in :mod:`shared.shell_triple`; this module re-exports
it so the runner keeps its package-local import.
"""

from __future__ import annotations

from ralphman.shared.shell_triple import resolve_shell as _resolve_shell


def resolve_shell(shell: list[str] | None,
                  shell_kind: str | None,
                  shell_label: str | None) -> tuple[list[str], str, str]:
    """Re-export of :func:`shared.shell_triple.resolve_shell`."""
    return _resolve_shell(shell, shell_kind, shell_label)

