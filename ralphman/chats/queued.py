#!/usr/bin/env python3
"""Per-chat queued-message operations for
:class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`QueuedMessageOperations.enqueue`,
:meth:`QueuedMessageOperations.list_queued`,
:meth:`QueuedMessageOperations.delete_queued` and
:meth:`QueuedMessageOperations.drain_queued`. Queued items are user
messages held until the chat is free to dispatch them. They live in the
chat's ``queued_messages`` table (per-chat database), deliberately
separate from the ``messages`` table: queued items must never leak into
the transcript, windowing, or replay.
"""

from __future__ import annotations

import json
import os
import time

from .base import chat_db_path

#: Maximum number of queued items a single chat may hold. The busy-send
#: path rejects with :class:`QueueFullError` when the cap would be
#: exceeded; the value is deliberately server-side only — clients
#: surface the error message the server returns instead of keeping
#: their own copy of the limit.
QUEUE_DEPTH_CAP = 20


class QueueFullError(Exception):
    """Raised when a chat's queue already holds :data:`QUEUE_DEPTH_CAP` items."""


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
        ``_connect_chat``) and :class:`QueueFullError` when the queue
        already holds :data:`QUEUE_DEPTH_CAP` items.
        """
        self._ensure_open()
        now = time.time()
        with self._connect_chat(chat_id) as conn:
            with self._chat_lock(chat_id):
                if self._queued_count(conn) >= QUEUE_DEPTH_CAP:
                    raise QueueFullError(
                        "This chat's queue is full (limit %d). "
                        "Wait for it to drain or delete a queued "
                        "message." % QUEUE_DEPTH_CAP)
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

    def queued_count(self, chat_id: str) -> int:
        """Return the number of queued items in the chat (0 when empty).

        A chat whose database does not exist yet has never queued
        anything, so the count is 0 without touching disk. Otherwise
        the count goes through the normal :meth:`_connect_chat` path —
        never a raw connection: the per-chat migration (which creates
        ``queued_messages``) only runs on connect, so a chat whose
        database predates the queue would fail with "no such table" on
        any read that bypasses it. Used by the chat-list endpoint to
        badge chats with pending messages.
        """
        self._ensure_open()
        self.get_chat(chat_id)  # existence check (raises ChatNotFoundError)
        if not os.path.exists(chat_db_path(chat_id, self.directory)):
            return 0
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        return conn.execute(
                            "SELECT COUNT(*) FROM queued_messages"
                        ).fetchone()[0]
                finally:
                    self._chat_busy[chat_id] -= 1

    def _queued_count(self, conn) -> int:
        """COUNT(*) on the connection's ``queued_messages`` table.

        The connection comes from :meth:`_connect_chat`, so the table
        is guaranteed to exist (the per-chat migration ran on connect).
        """
        return conn.execute(
            "SELECT COUNT(*) FROM queued_messages").fetchone()[0]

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

    def drain_queued(self, chat_id: str) -> list[dict]:
        """Remove and return EVERY queued record in insertion order.

        The shared pop step of the queued-message delivery path:
        whatever drains the queue — the end-of-turn batch dispatch
        (:mod:`queue_dispatch`) or a mid-turn injection running inside
        a live turn — goes through here, so the two never fork the
        delivery. Each record carries ``id``, ``text``, ``created``
        and ``attachments``, ordered oldest-first (the queue's
        insertion order); an empty list means the queue was empty.
        The caller decides what happens next with the batch (clear
        the stop flag, spawn or deliver the turn) and owns recovery on
        a failed start — this method neither touches the turn manager
        nor assumes any particular calling thread.

        Raises :class:`ChatNotFoundError` for an unknown chat (same
        convention as :meth:`list_queued`).
        """
        self._ensure_open()
        items = []
        for record in self.list_queued(chat_id):
            self.delete_queued(chat_id, record["id"])
            items.append(record)
        return items
