#!/usr/bin/env python3
"""Card link operations for BoardStore (card_links table)."""

from __future__ import annotations

import time

from ._common import LINK_KINDS


class LinksMixin:
    """Directed card links (depends_on / related_to)."""

    def add_link(self, card_id: str, link_to: str, kind: str) -> list[dict]:
        """Add a directed link from ``card_id`` to ``link_to``.

        ``kind`` is one of ``depends_on``, ``related_to``; ``depends_on``
        is the sequencing edge (the scheduler skips a card until its
        ``depends_on`` links are done). Adding the same
        ``(from_id, to_id, kind)`` triple twice is a no-op (the UNIQUE
        constraint makes it idempotent). Self-links are refused for
        every kind; ``depends_on`` links that would create a cycle are
        refused with a ValueError naming the cycle. Returns the card's
        link list after the operation.
        """
        self.get_card(card_id)  # existence check
        self.get_card(link_to)  # existence check
        kind = str(kind or "").strip()
        if kind not in LINK_KINDS:
            raise ValueError(
                "Invalid link kind: %r (allowed: %s)"
                % (kind, ", ".join(LINK_KINDS)))
        if card_id == link_to:
            raise ValueError(
                "A card cannot link to itself: %s" % card_id)
        if kind == "depends_on":
            self._check_link_cycle(card_id, link_to, kind)
        with self._board() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO card_links (from_id, to_id, kind, "
                "created) VALUES (?, ?, ?, ?)",
                (card_id, link_to, kind, time.time()))
        return self.links_for_card(card_id)

    def remove_link(self, card_id: str, link_to: str = None,
                    kind: str = None) -> list[dict]:
        """Remove links of one card; return the remaining link list.

        With ``link_to`` given, only links between the two cards are
        removed (all kinds when ``kind`` is None, otherwise just that
        kind). With ``link_to`` None, every link of ``kind`` touching
        the card is removed in either direction (``kind`` None removes
        all of the card's links). Removing a link that does not exist
        is a no-op.
        """
        self.get_card(card_id)  # existence check
        if kind is not None:
            kind = str(kind).strip()
            if kind not in LINK_KINDS:
                raise ValueError(
                    "Invalid link kind: %r (allowed: %s)"
                    % (kind, ", ".join(LINK_KINDS)))
        with self._board() as conn:
            if link_to:
                link_to = str(link_to).strip()
                sql = "DELETE FROM card_links WHERE " \
                      "((from_id = ? AND to_id = ?) OR (from_id = ? AND " \
                      "to_id = ?))"
                params = [card_id, link_to, link_to, card_id]
                if kind is not None:
                    sql += " AND kind = ?"
                    params.append(kind)
                conn.execute(sql, params)
            else:
                sql = "DELETE FROM card_links WHERE (from_id = ? OR " \
                      "to_id = ?)"
                params = [card_id, card_id]
                if kind is not None:
                    sql += " AND kind = ?"
                    params.append(kind)
                conn.execute(sql, params)
        return self.links_for_card(card_id)

    def links_for_card(self, card_id: str) -> list[dict]:
        """Return the card's links, oldest first.

        Each entry is ``{id, from_id, to_id, kind, created, direction}``
        where ``direction`` is ``out`` when the card is the ``from_id``
        and ``in`` when it is the ``to_id``. Links whose other card no
        longer exists are included (the link rows outlive cards).
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT id, from_id, to_id, kind, created FROM card_links "
                "WHERE from_id = ? OR to_id = ? ORDER BY id ASC",
                (card_id, card_id),
            ).fetchall()
        links = []
        for row in rows:
            entry = dict(row)
            entry["direction"] = "out" if entry["from_id"] == card_id else "in"
            links.append(entry)
        return links

    def _check_link_cycle(self, card_id: str, link_to: str, kind: str) -> None:
        """Refuse a ``depends_on`` link that would close a cycle.

        ``depends_on`` is the only gating edge and the only
        cycle-relevant kind: the new link ``card_id -> link_to`` closes
        a cycle exactly when ``card_id`` is already reachable from
        ``link_to`` through existing ``depends_on`` links.
        ``related_to`` links are symmetric and exempt (never traversed
        here).
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT from_id, to_id FROM card_links "
                "WHERE kind = 'depends_on'").fetchall()
        adjacency: dict = {}
        for row in rows:
            adjacency.setdefault(row[0], []).append(row[1])
        # Breadth-first walk from link_to; if we reach card_id, the new
        # edge would close a cycle.
        seen = {link_to}
        queue = [link_to]
        while queue:
            node = queue.pop(0)
            if node == card_id:
                raise ValueError(
                    "Link would create a cycle: %s already reaches %s "
                    "through %s links" % (link_to, card_id, kind))
            for nxt in adjacency.get(node, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)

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
