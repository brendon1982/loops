#!/usr/bin/env python3
"""Per-turn workspace scope resolution.

A chat's ``scoped_root`` is re-read through the store at every turn
start and becomes the turn's effective workspace when it still
exists — ``run_command`` cwd and the workspace-rooted file tools
operate against it, and the workspace note in the system message
reflects it. A NULL scope (or a stale path) keeps the caller-passed
server default, so a scope swap never breaks a turn. Extracted from
:mod:`turn` (the turn loop's remaining concern is the model/tool loop
itself).

The scope is not a sandbox: it moves the roots the file/code tools and
``run_command`` resolve against (requirement 2 — the effective scope
flows through the SAME workspace parameter), while board/goal tools
resolve their own server-side paths and are unaffected.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger("ralphman.chat_engine.turn")


def _resolve_turn_workspace(store, chat_id: str, workspace) -> Path:
    """The turn's effective workspace: the chat's scope when it holds.

    The chat's ``scoped_root`` is re-read through the store at every
    turn start — the same freshness pattern as the guidance section —
    so a scope swap takes effect on the NEXT turn without a restart
    (``set_workspace_scope`` only writes the column; mid-turn tool
    calls keep the scope this turn resolved with).

    ``NULL`` scope (or no ``get_scoped_root`` seam) keeps ``workspace``
    exactly as passed — the caller's server default. A non-NULL scope
    replaces it ONLY while the directory still exists; a stale path
    degrades gracefully back to the server default, logged at debug.

    The scope is not a sandbox: it moves the roots the file/code tools
    and ``run_command`` resolve against (requirement 2 — the effective
    scope flows through the SAME workspace parameter), while board/goal
    tools resolve their own server-side paths and are unaffected.
    """
    path = Path(workspace)
    getter = getattr(store, "get_scoped_root", None)
    if getter is None:
        return path
    try:
        scoped_root = getter(chat_id)
    except Exception:  # noqa: BLE001 - scope read must never break a turn
        logger.debug("scoped_root read failed for chat %s; using %s",
                     chat_id, path, exc_info=True)
        return path
    if not scoped_root:
        return path
    candidate = Path(scoped_root)
    if candidate.is_dir():
        return candidate
    # Settled: staleness stays out of the chat; the debug log records it.
    logger.debug(
        "chat %s scope %s no longer exists; falling back to %s",
        chat_id, scoped_root, path)
    return path
