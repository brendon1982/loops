#!/usr/bin/env python3
"""Feature link operations for BoardStore (feature_links table)."""

from __future__ import annotations

import time

from ._common import LINK_KINDS


class FeatureLinksMixin:
    """Directed feature links (depends_on / related_to).

    The feature-level counterpart of :class:`~ralphman.board.links
    .LinksMixin`: the same relation shape and rules, keyed on feature
    ids instead of card ids (the ``feature_links`` table is separate
    from ``card_links`` because the two id namespaces are disjoint).
    """

    def add_feature_link(self, feature_id: str, link_to: str,
                         kind: str) -> list[dict]:
        """Add a directed link from ``feature_id`` to ``link_to``.

        ``kind`` is one of ``depends_on``, ``related_to``; ``depends_on``
        is the sequencing edge (the scheduler skips the dependent
        feature's goals until the predecessor feature completes).
        Adding the same ``(from_id, to_id, kind)`` triple twice is a
        no-op (the UNIQUE constraint makes it idempotent). Self-links
        are refused for every kind; ``depends_on`` links that would
        create a cycle are refused with a ValueError naming the cycle.
        Returns the feature's link list after the operation.
        """
        self.get_feature(feature_id)  # existence check
        self.get_feature(link_to)  # existence check
        kind = str(kind or "").strip()
        if kind not in LINK_KINDS:
            raise ValueError(
                "Invalid link kind: %r (allowed: %s)"
                % (kind, ", ".join(LINK_KINDS)))
        if feature_id == link_to:
            raise ValueError(
                "A feature cannot link to itself: %s" % feature_id)
        if kind == "depends_on":
            self._check_feature_link_cycle(feature_id, link_to, kind)
        with self._board() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO feature_links (from_id, to_id, "
                "kind, created) VALUES (?, ?, ?, ?)",
                (feature_id, link_to, kind, time.time()))
        return self.links_for_feature(feature_id)

    def remove_feature_link(self, feature_id: str, link_to: str = None,
                            kind: str = None) -> list[dict]:
        """Remove links of one feature; return the remaining link list.

        With ``link_to`` given, only links between the two features are
        removed (all kinds when ``kind`` is None, otherwise just that
        kind). With ``link_to`` None, every link of ``kind`` touching
        the feature is removed in either direction (``kind`` None
        removes all of the feature's links). Removing a link that does
        not exist is a no-op.
        """
        self.get_feature(feature_id)  # existence check
        if kind is not None:
            kind = str(kind).strip()
            if kind not in LINK_KINDS:
                raise ValueError(
                    "Invalid link kind: %r (allowed: %s)"
                    % (kind, ", ".join(LINK_KINDS)))
        with self._board() as conn:
            if link_to:
                link_to = str(link_to).strip()
                sql = "DELETE FROM feature_links WHERE " \
                      "((from_id = ? AND to_id = ?) OR (from_id = ? AND " \
                      "to_id = ?))"
                params = [feature_id, link_to, link_to, feature_id]
                if kind is not None:
                    sql += " AND kind = ?"
                    params.append(kind)
                conn.execute(sql, params)
            else:
                sql = "DELETE FROM feature_links WHERE (from_id = ? OR " \
                      "to_id = ?)"
                params = [feature_id, feature_id]
                if kind is not None:
                    sql += " AND kind = ?"
                    params.append(kind)
                conn.execute(sql, params)
        return self.links_for_feature(feature_id)

    def links_for_feature(self, feature_id: str) -> list[dict]:
        """Return the feature's links, oldest first.

        Each entry is ``{id, from_id, to_id, kind, created, direction}``
        where ``direction`` is ``out`` when the feature is the
        ``from_id`` and ``in`` when it is the ``to_id``. Links whose
        other feature no longer exists are included (the link rows
        outlive features).
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT id, from_id, to_id, kind, created FROM "
                "feature_links WHERE from_id = ? OR to_id = ? "
                "ORDER BY id ASC",
                (feature_id, feature_id),
            ).fetchall()
        links = []
        for row in rows:
            entry = dict(row)
            entry["direction"] = "out" if entry["from_id"] == feature_id else "in"
            links.append(entry)
        return links

    def _check_feature_link_cycle(self, feature_id: str, link_to: str,
                                  kind: str) -> None:
        """Refuse a ``depends_on`` link that would close a cycle.

        ``depends_on`` is the only gating edge and the only
        cycle-relevant kind: the new link ``feature_id -> link_to``
        closes a cycle exactly when ``feature_id`` is already reachable
        from ``link_to`` through existing ``depends_on`` links.
        ``related_to`` links are symmetric and exempt (never traversed
        here). Mirrors :meth:`LinksMixin._check_link_cycle` on the
        feature-link graph.
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT from_id, to_id FROM feature_links "
                "WHERE kind = 'depends_on'").fetchall()
        adjacency: dict = {}
        for row in rows:
            adjacency.setdefault(row[0], []).append(row[1])
        # Breadth-first walk from link_to; if we reach feature_id, the
        # new edge would close a cycle.
        seen = {link_to}
        queue = [link_to]
        while queue:
            node = queue.pop(0)
            if node == feature_id:
                raise ValueError(
                    "Link would create a cycle: %s already reaches %s "
                    "through %s links" % (link_to, feature_id, kind))
            for nxt in adjacency.get(node, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)

    def blocked_features(self) -> list[dict]:
        """Return features whose ``depends_on`` predecessors are not complete.

        A predecessor feature counts as satisfied only when its status
        is ``complete`` (the feature auto-completes when all its goals
        are done — see the coordinator's ``on_card_done`` rollup); a
        predecessor feature row that no longer exists counts as
        unsatisfied (the link's requirement cannot be proven met),
        mirroring the card-level rule where a deleted dependency card
        keeps its dependent blocked.

        Each entry is the feature record plus a ``blocked_by`` list of
        the unmet predecessors as ``{id, title}`` dicts (title ``None``
        when the predecessor feature no longer exists), ordered by the
        predecessor's link id. Features with no dependencies, or whose
        predecessors are all complete, are excluded. The result is
        ordered by feature position. Archived features are excluded
        like the rest of the roster's inertness (nothing runs on them,
        so their blocked state is moot); an archived PREDECESSOR keeps
        gating its dependents (``archived`` is not ``complete`` — the
        link rows are history and survive archiving).
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT fl.id, fl.from_id, fl.to_id FROM feature_links "
                "AS fl LEFT JOIN features AS dep ON dep.id = fl.to_id "
                "WHERE fl.kind = 'depends_on' "
                "AND (dep.id IS NULL OR dep.status != 'complete') "
                "ORDER BY fl.id ASC").fetchall()
        unmet: dict = {}
        for row in rows:
            unmet.setdefault(row["from_id"], []).append(row["to_id"])
        if not unmet:
            return []
        blocked = []
        for feature in self.list_features():
            if feature["status"] == "archived":
                continue
            deps = unmet.get(feature["id"])
            if not deps:
                continue
            entry = dict(feature)
            entry["blocked_by"] = [
                {"id": dep_id, "title": self._feature_title(dep_id)}
                for dep_id in deps
            ]
            blocked.append(entry)
        return blocked

    def _feature_title(self, feature_id: str):
        """Return a feature's title, or None when it no longer exists."""
        with self._board() as conn:
            row = conn.execute("SELECT title FROM features WHERE id = ?",
                               (feature_id,)).fetchone()
        return row[0] if row is not None else None
