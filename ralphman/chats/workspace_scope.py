#!/usr/bin/env python3
"""Workspace-scope operations for
:class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`WorkspaceScopeOperations.get_scoped_root` and
:meth:`WorkspaceScopeOperations.set_scoped_root`. The scope is the
chat's ``scoped_root`` catalogue column: the workspace root a chat
belongs to. ``NULL`` means "use the server default scope" (the
resolved source root), so chats created before the column existed —
and chats never explicitly scoped — keep their server-scoped behavior
with no backfill.

The column lives in the catalogue database (``data/chats.db``): the
scope must be resolvable before the chat's own database exists.
"""

from __future__ import annotations

from .base import ChatNotFoundError


class WorkspaceScopeOperations:

    # -- workspace scope -----------------------------------------------------

    def get_scoped_root(self, chat_id: str) -> str | None:
        """Return the chat's workspace scope, or None for the server default.

        ``NULL`` means "use the server default scope" (the resolved
        source root); a non-NULL value is the workspace root the chat
        belongs to. Raises :class:`ChatNotFoundError` for a missing chat.
        """
        with self._catalogue() as conn:
            row = conn.execute(
                "SELECT scoped_root FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        if row is None:
            raise ChatNotFoundError("Chat not found: %s" % chat_id)
        return row["scoped_root"]

    def set_scoped_root(self, chat_id: str, scoped_root: str | None) -> dict:
        """Set the chat's workspace scope (or clear it with None).

        Returns the updated catalogue record. Passing ``None`` restores
        the server-default scope behavior.
        """
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET scoped_root = ? WHERE id = ?",
                (scoped_root, chat_id),
            )
        self._flush_now()
        return self.get_chat(chat_id)
