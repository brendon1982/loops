#!/usr/bin/env python3
"""Card link operations for BoardStore (card_links table)."""

from __future__ import annotations

from ._links_common import (
    add_link as _add_link,
    check_link_cycle as _check_link_cycle,
    links_for as _links_for,
    remove_link as _remove_link,
)

#: The card link table (shared-implementation parameter).
_CARD_LINKS_TABLE = "card_links"


class LinksMixin:
    """Directed card links (depends_on / related_to).

    The card-level counterpart of
    :class:`~ralphman.board.feature_links.FeatureLinksMixin`: the same
    relation shape and rules over the ``card_links`` table. The shared
    implementation lives in :mod:`ralphman.board._links_common`; the
    methods below bind it to cards and keep the public card-link API.
    """

    def add_link(self, card_id: str, link_to: str, kind: str) -> list[dict]:
        """Add a directed link from ``card_id`` to ``link_to``.

        ``depends_on`` is the sequencing edge (the scheduler skips a
        card until its ``depends_on`` links are done). Duplicate
        ``(from_id, to_id, kind)`` triples are idempotent; self-links
        are refused; cycle-closing ``depends_on`` links raise ValueError.
        Returns the card's link list after the operation.
        """
        return _add_link(
            self._board, _CARD_LINKS_TABLE, "card",
            self.get_card, self.links_for_card, self._check_link_cycle,
            card_id, link_to, kind)

    def remove_link(self, card_id: str, link_to: str = None,
                    kind: str = None) -> list[dict]:
        """Remove links of one card; return the remaining link list.

        With ``link_to`` given, only links between the two cards are
        removed; with ``link_to`` None, every link of ``kind`` touching
        the card is removed in either direction. Removing a link that
        does not exist is a no-op.
        """
        return _remove_link(
            self._board, _CARD_LINKS_TABLE,
            self.get_card, self.links_for_card, card_id, link_to, kind)

    def links_for_card(self, card_id: str) -> list[dict]:
        """Return the card's links, oldest first.

        Each entry is ``{id, from_id, to_id, kind, created, direction}``
        where ``direction`` is ``out`` when the card is the ``from_id``
        and ``in`` when it is the ``to_id``. Links whose other card no
        longer exists are included (the link rows outlive cards).
        """
        return _links_for(self._board, _CARD_LINKS_TABLE, card_id)

    def _check_link_cycle(self, card_id: str, link_to: str, kind: str) -> None:
        """Refuse a ``depends_on`` link that would close a cycle.

        ``related_to`` links are symmetric and exempt (never traversed
        here). Mirrors
        :meth:`FeatureLinksMixin._check_feature_link_cycle` on the
        card-link graph.
        """
        _check_link_cycle(self._board, _CARD_LINKS_TABLE,
                          card_id, link_to, kind)

    def blocked_cards(self) -> list[dict]:
        """Return todo cards whose ``depends_on`` links are not all done.

        Each entry is the card record plus a ``blocked_by`` list of the
        unmet dependencies as ``{id, title}`` dicts (title ``None`` when
        the dependency card no longer exists), ordered by the
        dependency's link id. Cards with no dependencies, or whose
        dependencies are all in ``done``, are eligible and excluded.
        The result is ordered by board position.
        """
        todo = self.list_cards_by_column().get("todo", [])
        if not todo:
            return []
        with self._board() as conn:
            rows = conn.execute(
                "SELECT cl.id, cl.from_id, cl.to_id FROM card_links AS cl "
                "LEFT JOIN cards AS dep ON dep.id = cl.to_id "
                "WHERE cl.kind = 'depends_on' AND cl.from_id IN (%s) "
                "AND (dep.id IS NULL OR dep.column != 'done') "
                "ORDER BY cl.id ASC"
                % ",".join("?" for _ in todo),
                tuple(card["id"] for card in todo),
            ).fetchall()
        unmet: dict = {}
        for row in rows:
            unmet.setdefault(row["from_id"], []).append(row["to_id"])
        blocked = []
        for card in todo:
            deps = unmet.get(card["id"])
            if not deps:
                continue
            entry = dict(card)
            entry["blocked_by"] = [
                {"id": dep_id, "title": self._card_title(dep_id)}
                for dep_id in deps
            ]
            blocked.append(entry)
        return blocked

    def _card_title(self, card_id: str):
        """Return a card's title, or None when the card no longer exists."""
        with self._board() as conn:
            row = conn.execute("SELECT title FROM cards WHERE id = ?",
                               (card_id,)).fetchone()
        return row[0] if row is not None else None
