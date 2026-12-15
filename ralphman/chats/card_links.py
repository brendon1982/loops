#!/usr/bin/env python3
"""Chat-card link operations for
:class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`CardLinkOperations.add_link`,
:meth:`CardLinkOperations.links_for_card` and
:meth:`CardLinkOperations.cards_for_chat`. A link persistently
associates a chat with a board card (kind ``"goal"`` or ``"feature"``),
many-to-many in both directions, so repeated "ask agent" actions
return the user to the same chat and future flows (a chat creating a
card) can auto-link.

The links live in the catalogue database (``data/chats.db``), not in a
per-chat database: links must be resolvable before any per-chat
database exists. The link stores the card id only — there is no foreign
key into the board database (a separate database file; SQLite cannot
cross-DB constrain). Orphaned-link rule: a link whose chat is deleted
is removed with the chat; a lookup miss simply means "no chat linked
yet" (the caller creates a fresh chat).
"""

from __future__ import annotations

import time


def _link_from_row(row) -> dict:
    """Convert a ``chat_card_links`` row into the public record dict."""
    return {"id": row["id"], "chat_id": row["chat_id"],
            "card_id": row["card_id"], "card_kind": row["card_kind"],
            "created": row["created"]}


class CardLinkOperations:

    # -- chat-card links -----------------------------------------------------

    def add_link(self, chat_id: str, card_id: str, card_kind: str) -> dict:
        """Link a chat to a card. Returns the link record.

        Idempotent: the ``UNIQUE (chat_id, card_id, card_kind)``
        constraint plus ``INSERT OR IGNORE`` means re-adding an
        existing link is a no-op, and the existing row is returned
        (the chat the card is already linked to stays the same).
        """
        self._ensure_open()
        with self._catalogue() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO chat_card_links "
                "(chat_id, card_id, card_kind, created) "
                "VALUES (?, ?, ?, ?)",
                (chat_id, card_id, card_kind, time.time()),
            )
            row = conn.execute(
                "SELECT id, chat_id, card_id, card_kind, created "
                "FROM chat_card_links "
                "WHERE chat_id = ? AND card_id = ? AND card_kind = ?",
                (chat_id, card_id, card_kind),
            ).fetchone()
        self._flush_now()
        return _link_from_row(row)

    def links_for_card(self, card_id: str, card_kind: str) -> list[dict]:
        """Return every chat linked to the card, earliest first.

        Ordered by ``created`` (then ``id`` as a deterministic tiebreak):
        the first row is "the" chat for the card — the one repeated "ask
        agent" actions return to. An empty list means no chat is linked
        yet (the caller creates one).
        """
        with self._catalogue() as conn:
            rows = conn.execute(
                "SELECT id, chat_id, card_id, card_kind, created "
                "FROM chat_card_links "
                "WHERE card_id = ? AND card_kind = ? "
                "ORDER BY created ASC, id ASC",
                (card_id, card_kind),
            ).fetchall()
        return [_link_from_row(row) for row in rows]

    def cards_for_chat(self, chat_id: str) -> list[dict]:
        """Return every card the chat is linked to, earliest first.

        Each record carries ``id``, ``chat_id``, ``card_id``,
        ``card_kind`` and ``created``. Covers both kinds (``"goal"`` and
        ``"feature"``): the chat's full set of cards in link order.
        """
        with self._catalogue() as conn:
            rows = conn.execute(
                "SELECT id, chat_id, card_id, card_kind, created "
                "FROM chat_card_links "
                "WHERE chat_id = ? "
                "ORDER BY created ASC, id ASC",
                (chat_id,),
            ).fetchall()
        return [_link_from_row(row) for row in rows]
