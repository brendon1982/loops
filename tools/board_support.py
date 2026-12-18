"""Defensive BoardStore access for the board tools.

The board tools (``goal_list``, ``goal_read``, ...) talk to the Kanban
catalogue through ``ralphman.board.BoardStore``. That module lives in the
RalphMan server package and may be missing or broken in a standalone
workspace, so the tools must never import it at module load time and must
never let a construction failure crash the loop.

:func:`get_board_store` is the single entry point: it returns a working
:class:`~ralphman.board.BoardStore` for the given ``board_path``, or a
clear error string (prefixed ``error:``) suitable as a tool result when
the store cannot be imported or constructed.

Paths are never hard-coded here: callers pass the ``board_path`` they
resolved (the tool argument, defaulted by the registry to
``<workspace>/ralphman/data/board.db``).
"""

from __future__ import annotations

import os

#: Default board database path relative to the workspace directory.
#: Board tools default their ``board_path`` argument to this; the
#: registry resolves it against the workspace.
DEFAULT_BOARD_PATH = os.path.join("ralphman", "data", "board.db")


def resolve_board_path(board_path: str | None, workspace) -> str:
    """Resolve a board path against the workspace.

    ``None`` (or blank) selects :data:`DEFAULT_BOARD_PATH` under the
    workspace directory; an absolute path is used as-is; a relative
    path is joined onto ``workspace``. The result is an absolute, normalised
    path string (Windows-friendly separators preserved by ``os.path``).
    """
    if board_path is None or not str(board_path).strip():
        board_path = DEFAULT_BOARD_PATH
    path = str(board_path).strip()
    if not os.path.isabs(path):
        path = os.path.join(str(workspace), path)
    return os.path.normpath(os.path.abspath(path))


def get_board_store(board_path: str | None, workspace=None, journal_mode=None):
    """Return a BoardStore for ``board_path``, or an error string.

    On success returns a constructed
    :class:`~ralphman.board.BoardStore` (the module is imported
    defensively, so a missing/broken RalphMan package degrades to an
    error message instead of an exception). On ImportError or any
    construction failure returns a ``"error: ..."`` string suitable for a
    tool result.

    ``journal_mode`` is the test-only seam (see ``tools/sqlite_conn.py``):
    production callers never pass it, so the default path is unchanged.
    """
    path = resolve_board_path(board_path, workspace)
    try:
        from ralphman.board import BoardStore
    except ImportError as exc:
        return (f"error: board store unavailable: cannot import "
                f"ralphman.board.BoardStore ({exc})")
    try:
        return BoardStore(path, journal_mode=journal_mode)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return (f"error: cannot open board database {path}: "
                f"{type(exc).__name__}: {exc}")
