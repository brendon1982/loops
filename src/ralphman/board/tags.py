#!/usr/bin/env python3
"""Tag operations for BoardStore (tags table + card_tags links)."""

from __future__ import annotations

import time

from ._common import COLUMNS, _CARD_FIELDS, _normalise_tag_names


class TagsMixin:
    """Card tagging: attach, detach, list, and search by tag."""

    def add_tags(self, card_id: str, names) -> list[str]:
        """Attach tags to a card; return the card's full tag list.

        ``names`` is an iterable of tag names (a single string is
        treated as one name). Names are normalised (trimmed,
        lowercased) and created on demand in ``tags``; attaching a tag
        the card already carries is a no-op.
        """
        self.get_card(card_id)  # existence check
        normalised = _normalise_tag_names(names)
        if not normalised:
            return self.tags_for_card(card_id)
        now = time.time()
        with self._board() as conn:
            for name in normalised:
                conn.execute(
                    "INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
                tag_id = conn.execute(
                    "SELECT id FROM tags WHERE name = ?", (name,)
                ).fetchone()[0]
                conn.execute(
                    "INSERT OR IGNORE INTO card_tags (card_id, tag_id, "
                    "created) VALUES (?, ?, ?)",
                    (card_id, tag_id, now))
        return self.tags_for_card(card_id)

    def remove_tags(self, card_id: str, names) -> list[str]:
        """Detach tags from a card; return the card's remaining tag list.

        Removing a tag the card does not carry is a no-op; the tag name
        itself is left in ``tags`` (orphan names are allowed).
        """
        self.get_card(card_id)  # existence check
        normalised = _normalise_tag_names(names)
        if not normalised:
            return self.tags_for_card(card_id)
        with self._board() as conn:
            for name in normalised:
                conn.execute(
                    "DELETE FROM card_tags WHERE card_id = ? "
                    "AND tag_id = (SELECT id FROM tags WHERE name = ?)",
                    (card_id, name))
        return self.tags_for_card(card_id)

    def tags_for_card(self, card_id: str) -> list[str]:
        """Return the card's tag names, alphabetically (empty when none)."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT t.name FROM tags AS t "
                "JOIN card_tags AS ct ON ct.tag_id = t.id "
                "WHERE ct.card_id = ? ORDER BY t.name ASC",
                (card_id,),
            ).fetchall()
        return [row[0] for row in rows]

    def cards_with_tag(self, name: str) -> list[dict]:
        """Return the cards carrying tag ``name``, in board order.

        An unknown (or never-used) tag name simply matches no cards.
        """
        normalised = _normalise_tag_names(name)
        if not normalised:
            return []
        name = normalised[0]
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM cards WHERE id IN ("
                "  SELECT ct.card_id FROM card_tags AS ct "
                "  JOIN tags AS t ON t.id = ct.tag_id WHERE t.name = ?)"
                % ", ".join(_CARD_FIELDS),
                (name,),
            ).fetchall()
        cards = [dict(row) for row in rows]
        order = {col: i for i, col in enumerate(COLUMNS)}
        cards.sort(key=lambda c: (order[c["column"]], c["position"], c["id"]))
        return cards
