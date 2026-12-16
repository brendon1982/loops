#!/usr/bin/env python3
"""Per-chat queued-message operations for
:class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`QueuedMessageOperations.enqueue`,
:meth:`QueuedMessageOperations.list_queued` and
:meth:`QueuedMessageOperations.delete_queued`. Queued items are user
messages held until the chat is free to dispatch them. They live in the
chat's ``queued_messages`` table (per-chat database), deliberately
separate from the ``messages`` table: queued items must never leak into
the transcript, windowing, or replay.
"""

from __future__ import annotations

import json
import time


def _queued_from_row(row) -> dict:
    """Build one queue record from its database row.

    The attachments column mirrors the ``messages`` table's format:
    nullable JSON text of ``{name, mime, data}`` dicts. A NULL column
    yields ``None``; unparseable JSON also yields ``None`` — the same
    defensive posture as ``chats.base._message_from_row``'s attachment
    lookup (a corrupt blob must not wedge the whole queue listing).
    """
    record = {"id": row["id"], "text": row["text"],
              "created": row["created"]}
    try:
        attachments = row["attachments"]
    except (IndexError, KeyError):
        attachments = None
    if attachments:
        try:
            record["attachments"] = json.loads(attachments)
        except ValueError:
            record["attachments"] = None
    else:
        record["attachments"] = None
    return record


class QueuedMessageOperations:

    # -- queued messages -----------------------------------------------------

    def enqueue(self, chat_id: str, text: str,
                attachments: list = None) -> dict:
        """Append a message to the chat's queue. Returns the stored record.

        Each record carries ``id``, ``text``, ``created`` and
        ``attachments``. ``attachments`` is a list of
        ``{name, mime, data}`` dicts (same shape the ``messages`` table
        stores) or ``None`` when the item carries none. Raises
        :class:`ChatNotFoundError` for an unknown chat (same convention
        as every other per-chat method, via the existence check in
        ``_connect_chat``).
        """
        self._ensure_open()
        now = time.time()
        with self._connect_chat(chat_id) as conn:
            with self._chat_lock(chat_id):
                self._chat_pending[chat_id] = (
                    self._chat_pending.get(chat_id, 0) + 1)
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:  # commits on exit: same durability as add_message
                        cursor = conn.execute(
                            "INSERT INTO queued_messages "
                            "(text, attachments, created) "
                            "VALUES (?, ?, ?)",
                            (text,
                             json.dumps(attachments) if attachments else None,
                             now),
                        )
                        row = conn.execute(
                            "SELECT id, text, attachments, created "
                            "FROM queued_messages "
                            "WHERE id = ?",
                            (cursor.lastrowid,),
                        ).fetchone()
                finally:
                    self._chat_busy[chat_id] -= 1
        return _queued_from_row(row)



    def list_queued(self, chat_id: str) -> list[dict]:
        """Return the chat's queued messages in insertion order (oldest first).

        Each record carries ``id``, ``text``, ``created`` and
        ``attachments`` (``None`` when the item carries none). An empty
        list means the queue is empty. Raises :class:`ChatNotFoundError`
        for an unknown chat (same convention as :meth:`list_messages`).
        """
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT id, text, attachments, created "
                            "FROM queued_messages "
                            "ORDER BY id ASC"
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_queued_from_row(row) for row in rows]

    def delete_queued(self, chat_id: str, message_id: int) -> bool:
        """Delete one queued message. True if it was removed, False otherwise.

        Returns False when the id is not in the chat's queue (no row
        matched) — deleting is idempotent and never raises for a stale
        id. Raises :class:`ChatNotFoundError` for an unknown chat.
        """
        self._ensure_open()
        with self._connect_chat(chat_id) as conn:
            with self._chat_lock(chat_id):
                self._chat_pending[chat_id] = (
                    self._chat_pending.get(chat_id, 0) + 1)
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        cursor = conn.execute(
                            "DELETE FROM queued_messages WHERE id = ?",
                            (message_id,),
                        )
                        deleted = cursor.rowcount > 0
                finally:
                    self._chat_busy[chat_id] -= 1
        return deleted
