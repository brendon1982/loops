#!/usr/bin/env python3
"""Status operations for :class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`StatusOperations.set_status`,
:meth:`StatusOperations.list_chats_by_status`, and the
:meth:`StatusOperations.list_archived_chats` convenience wrapper.

Every chat carries exactly one ``status`` value from the
:data:`CHAT_STATUSES` enum (``"live"``, ``"do_later"``,
``"archived"``) on its catalogue row. Only live chats appear in
:meth:`~ralphman.chats.store.ChatStore.list_chats`; every other status
is reachable through :meth:`StatusOperations.list_chats_by_status`. A
status change hides or restores the chat — it never deletes the chat,
its transcript, or its links.
"""

from __future__ import annotations

import time

#: The chat status enum: exactly one value per chat, stored in the
#: catalogue ``status`` column. ``live`` is the default.
CHAT_STATUSES = ("live", "do_later", "archived")


class StatusOperations:

    # -- status ---------------------------------------------------------------

    def set_status(self, chat_id: str, status: str) -> dict:
        """Set a chat's status and return its updated catalogue record.

        ``status`` must be one of :data:`CHAT_STATUSES`
        (:class:`ValueError` otherwise). Idempotent: setting the
        status a chat already has succeeds (the UPDATE simply rewrites
        the row). The ``updated`` timestamp is rewritten so the
        non-live listings' most-recently-updated order reflects the
        transition itself. The store publishes nothing — events are the
        API layer's job.
        """
        if status not in CHAT_STATUSES:
            raise ValueError("Unknown chat status %r (expected one of %s)"
                             % (status, ", ".join(CHAT_STATUSES)))
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET status = ?, updated = ? WHERE id = ?",
                (status, time.time(), chat_id),
            )
        self._flush_now()
        return self.get_chat(chat_id)

    # -- archive wrappers ------------------------------------------------------

    def archive_chat(self, chat_id: str) -> dict:
        """Move a chat to the ``archived`` status.

        Thin wrapper over :meth:`set_status`; the event publish is the
        API layer's job.
        """
        return self.set_status(chat_id, "archived")

    def unarchive_chat(self, chat_id: str) -> dict:
        """Restore a chat to ``live``.

        Thin wrapper over :meth:`set_status`; the event publish is the
        API layer's job.
        """
        return self.set_status(chat_id, "live")

    # -- non-live listings -----------------------------------------------------

    def list_chats_by_status(self, status: str, limit: int,
                             offset: int = 0, title_filter: str = None,
                             ) -> list[dict]:
        """Return one page of chats with ``status``, most recently updated first.

        Same row shape as :meth:`~ralphman.chats.store.ChatStore.list_chats`
        (id, title, created, updated, position). ``status`` must be one
        of :data:`CHAT_STATUSES` (:class:`ValueError` otherwise).
        ``title_filter`` is a case-insensitive substring match applied
        before paging. Paging is ``LIMIT``/``OFFSET``; both arguments
        must be non-negative ints (ValueError otherwise). The
        ``LIMIT``/``OFFSET`` values are passed as bound parameters,
        never interpolated into the SQL.
        """
        if status not in CHAT_STATUSES:
            raise ValueError("Unknown chat status %r (expected one of %s)"
                             % (status, ", ".join(CHAT_STATUSES)))
        for name, value in (("limit", limit), ("offset", offset)):
            if isinstance(value, bool) or not isinstance(value, int) \
                    or value < 0:
                raise ValueError("%s must be a non-negative int, got %r"
                                 % (name, value))
        sql = ("SELECT id, title, created, updated, position FROM chats "
               "WHERE status = ?")
        params: list = [status]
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

    def list_archived_chats(self, limit: int, offset: int = 0,
                            title_filter: str = None) -> list[dict]:
        """One page of archived chats — wrapper over
        :meth:`list_chats_by_status` with ``status="archived"``.
        """
        return self.list_chats_by_status("archived", limit, offset=offset,
                                         title_filter=title_filter)
