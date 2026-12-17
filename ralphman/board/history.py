#!/usr/bin/env python3
"""Movement-history queries for BoardStore (card_history table)."""

from __future__ import annotations

from ._common import _HISTORY_FIELDS


class HistoryMixin:
    """Append-only movement history (cards and feature status rows)."""

    def card_history(self, card_id: str) -> list[dict]:
        """Return the full movement history for one card, oldest first."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM card_history WHERE card_id = ? "
                "ORDER BY id ASC" % ", ".join(_HISTORY_FIELDS),
                (card_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def board_history(self, limit: int = 50, offset: int = 0) -> list[dict]:
        """Return board-wide movement history, newest first, for paging."""
        if limit < 0:
            raise ValueError("limit must not be negative")
        if offset < 0:
            raise ValueError("offset must not be negative")
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM card_history ORDER BY id DESC LIMIT ? OFFSET ?"
                % ", ".join(_HISTORY_FIELDS),
                (limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]
