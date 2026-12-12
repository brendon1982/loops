#!/usr/bin/env python3
"""Chat-level stop-flag operations for
:class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`StopFlagOperations.set_stop_flag`,
:meth:`StopFlagOperations.clear_stop_flag` and
:meth:`StopFlagOperations.is_stop_set`. The flag is the durable half of
the chat-level stop (the watch dispatcher suppresses resume turns while
it is set); it is cleared only by an explicit user action, never
automatically.
"""

from __future__ import annotations

import time


class StopFlagOperations:

    # -- chat-level stop flag ------------------------------------------------

    def set_stop_flag(self, chat_id: str) -> None:
        """Set the chat's durable stop flag (idempotent).

        The chat-level stop: while the flag is set the watch dispatcher
        suppresses resume turns for the chat. Cleared only by an
        explicit user action (:meth:`clear_stop_flag`), never
        automatically — an automatic clear would resurrect the loop the
        user just stopped.
        """
        self._ensure_open()
        with self._catalogue() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO chat_stop_flags (chat_id, created) "
                "VALUES (?, ?)",
                (chat_id, time.time()),
            )
        self._flush_now()

    def clear_stop_flag(self, chat_id: str) -> None:
        """Clear the chat's stop flag (idempotent; no row is an error)."""
        self._ensure_open()
        with self._catalogue() as conn:
            conn.execute(
                "DELETE FROM chat_stop_flags WHERE chat_id = ?", (chat_id,))
        self._flush_now()

    def is_stop_set(self, chat_id: str) -> bool:
        """Whether the chat's stop flag is set."""
        with self._catalogue() as conn:
            row = conn.execute(
                "SELECT 1 FROM chat_stop_flags WHERE chat_id = ?",
                (chat_id,)).fetchone()
        return row is not None
