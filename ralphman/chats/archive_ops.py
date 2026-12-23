#!/usr/bin/env python3
"""Archive operations for
:class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`ArchiveOperations.archive_chat`,
:meth:`ArchiveOperations.unarchive_chat`, and
:meth:`ArchiveOperations.list_archived_chats`. Archiving is a durable
``archived`` flag on the catalogue row: an archived chat vanishes from
:meth:`~ralphman.chats.store.ChatStore.list_chats` (the live list) and
is reachable only through the archived listing. Its transcript and
connections are untouched — archiving hides, it does not delete.
"""

from __future__ import annotations

import time


class ArchiveOperations:

    # -- archive -------------------------------------------------------------

    def archive_chat(self, chat_id: str) -> dict:
        """Mark a chat archived and return its updated catalogue record.

        Idempotent: archiving an already-archived chat succeeds (the
        UPDATE simply rewrites the flag). The ``updated`` timestamp is
        rewritten so the archived list's most-recently-updated order
        reflects the archive action itself.
        """
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET archived = 1, updated = ? WHERE id = ?",
                (time.time(), chat_id),
            )
        self._flush_now()
        return self.get_chat(chat_id)

    def unarchive_chat(self, chat_id: str) -> dict:
        """Clear a chat's archive flag and return its updated record.

        Idempotent, like :meth:`archive_chat`. The ``updated`` timestamp
        is rewritten so the live list's ordering reflects the restore
        action.
        """
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET archived = 0, updated = ? WHERE id = ?",
                (time.time(), chat_id),
            )
        self._flush_now()
        return self.get_chat(chat_id)

    def list_archived_chats(self, limit: int, offset: int = 0,
                            title_filter: str = None) -> list[dict]:
        """Return one page of archived chats, most recently updated first.

        Same row shape as :meth:`~ralphman.chats.store.ChatStore.list_chats`
        (id, title, created, updated, position). ``title_filter`` is a
        case-insensitive substring match applied before paging. Paging
        is ``LIMIT``/``OFFSET``; both arguments must be non-negative
        ints (ValueError otherwise). The ``LIMIT``/``OFFSET`` values are
        passed as bound parameters, never interpolated into the SQL.
        """
        for name, value in (("limit", limit), ("offset", offset)):
            if isinstance(value, bool) or not isinstance(value, int) \
                    or value < 0:
                raise ValueError("%s must be a non-negative int, got %r"
                                 % (name, value))
        sql = ("SELECT id, title, created, updated, position FROM chats "
               "WHERE archived = 1")
        params: list = []
        if title_filter:
            # Case-insensitive substring match: lower() both sides, with
            # LIKE's wildcard characters in the filter escaped (and
            # declared with ESCAPE '\' so they stay literal).
            escaped = (title_filter.lower()
                       .replace("\\", "\\\\").replace("%", "\\%")
                       .replace("_", "\\_"))
            sql += " AND LOWER(title) LIKE ? ESCAPE '\\'"
            params.append("%" + escaped + "%")
        sql += " ORDER BY updated DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._catalogue() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]
