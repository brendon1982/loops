#!/usr/bin/env python3
"""Card comment operations for BoardStore (card_comments table)."""

from __future__ import annotations

import time


class CommentsMixin:
    """Append-only card comments (decisions, caveats, context)."""

    def add_comment(self, card_id: str, author: str, text: str) -> dict:
        """Append one comment to a card; return the stored comment row.

        Comments are append-only: there is no update or delete of
        individual comment text. The one deliberate exception is the
        mutable ``send_to_loop`` flag (see
        :meth:`set_comment_send_to_loop`). ``author`` defaults to
        ``assistant`` when empty; ``text`` must not be empty.
        """
        self.get_card(card_id)  # existence check
        author = str(author or "").strip() or "assistant"
        text = str(text or "").strip()
        if not text:
            raise ValueError("Comment text must not be empty.")
        now = time.time()
        with self._board() as conn:
            cursor = conn.execute(
                "INSERT INTO card_comments (card_id, author, text, "
                "created) VALUES (?, ?, ?, ?)",
                (card_id, author, text, now))
            row = conn.execute(
                "SELECT id, card_id, author, text, created, send_to_loop "
                "FROM card_comments WHERE id = ?",
                (cursor.lastrowid,)).fetchone()
            # Keep the search index in step with the new comment: the
            # joined comment row is replaced wholesale (comments are
            # append-only, so the row only ever grows).
            conn.execute(
                "DELETE FROM card_search WHERE card_id = ? "
                "AND source = 'comment'", (card_id,))
            self._index_comments(conn, card_id)
        return dict(row)

    def comments_for_card(self, card_id: str) -> list[dict]:
        """Return the card's comments, oldest first."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT id, card_id, author, text, created, send_to_loop "
                "FROM card_comments WHERE card_id = ? ORDER BY id ASC",
                (card_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_comment_send_to_loop(self, comment_id: int, send: bool) -> dict:
        """Flip a comment's "send to loop" flag; return the updated row.

        The flag decides whether the comment is injected into the goal's
        future loop iterations. This is the one mutable field on an
        otherwise append-only table: the comment text is never updated
        or deleted, only this flag flips.
        """
        with self._board() as conn:
            conn.execute(
                "UPDATE card_comments SET send_to_loop = ? WHERE id = ?",
                (1 if send else 0, comment_id))
            row = conn.execute(
                "SELECT id, card_id, author, text, created, send_to_loop "
                "FROM card_comments WHERE id = ?",
                (comment_id,)).fetchone()
        if row is None:
            raise KeyError(f"Comment {comment_id} not found.")
        return dict(row)
