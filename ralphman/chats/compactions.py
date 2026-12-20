#!/usr/bin/env python3
"""Compaction operations for :class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`CompactionOperations.record_compaction` and
:meth:`CompactionOperations.list_compactions`. Behaviour is
unchanged from the former single-module ``ralphman/chats.py``.
"""

from __future__ import annotations

import json
import time

from .base import _compaction_from_row


class CompactionOperations:

    # -- compactions -------------------------------------------------------

    def record_compaction(self, chat_id: str, tool_call_ids, summary: str) -> dict:
        """Record one compaction: the stripped tool-call ids plus summary.

        Persists a single row in the chat's ``compactions`` table (one
        row per compaction event, holding the whole id list as JSON).
        Returns the stored record. Raises :class:`ChatNotFoundError` for
        an unknown chat (same convention as every other per-chat method,
        via the existence check in ``_connect_chat``).
        """
        self._ensure_open()
        ids = [str(t) for t in (tool_call_ids or [])]
        now = time.time()
        with self._connect_chat(chat_id) as conn:
            with self._chat_lock(chat_id):
                self._chat_pending[chat_id] = (
                    self._chat_pending.get(chat_id, 0) + 1)
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:  # commits on exit: same durability as add_message
                        cursor = conn.execute(
                            "INSERT INTO compactions (tool_call_ids, summary, created) "
                            "VALUES (?, ?, ?)",
                            (json.dumps(ids), summary or "", now),
                        )
                        row = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions WHERE id = ?",
                            (cursor.lastrowid,),
                        ).fetchone()
                finally:
                    self._chat_busy[chat_id] -= 1
        return _compaction_from_row(row)

    def list_compactions(self, chat_id: str) -> list[dict]:
        """Return the chat's recorded compactions, oldest first.

        Each record carries ``id``, ``tool_call_ids`` (list), ``summary``
        and ``created``. Subagent-run compactions (``subagent_run_id``
        non-NULL) are excluded — they belong to a run's transcript, not
        the chat's (see :mod:`ralphman.chats.subagent_runs`). An empty
        list means no compactions yet. Raises :class:`ChatNotFoundError`
        for an unknown chat (same convention as :meth:`list_messages`).
        """
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions "
                            "WHERE subagent_run_id IS NULL "
                            "ORDER BY id ASC"
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_compaction_from_row(row) for row in rows]
