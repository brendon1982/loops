#!/usr/bin/env python3
"""Feature link operations for BoardStore (feature_links table)."""

from __future__ import annotations

from ._links_common import (
    add_link as _add_link,
    check_link_cycle as _check_link_cycle,
    links_for as _links_for,
    remove_link as _remove_link,
)

#: The feature link table (shared-implementation parameter).
_FEATURE_LINKS_TABLE = "feature_links"


class FeatureLinksMixin:
    """Directed feature links (depends_on / related_to).

    The feature-level counterpart of :class:`~ralphman.board.links
    .LinksMixin`: the same relation shape and rules, keyed on feature
    ids instead of card ids (the ``feature_links`` table is separate
    from ``card_links`` because the two id namespaces are disjoint).
    The shared implementation lives in :mod:`ralphman.board.
    _links_common`; the methods below bind it to features and keep the
    public feature-link API.
    """

    def add_feature_link(self, feature_id: str, link_to: str,
                         kind: str) -> list[dict]:
        """Add a directed link from ``feature_id`` to ``link_to``.

        ``depends_on`` is the sequencing edge (the scheduler skips the
        dependent feature's goals until the predecessor feature
        completes). Duplicate ``(from_id, to_id, kind)`` triples are
        idempotent; self-links are refused; cycle-closing ``depends_on``
        links raise ValueError. Returns the feature's link list after
        the operation.
        """
        return _add_link(
            self._board, _FEATURE_LINKS_TABLE, "feature",
            self.get_feature, self.links_for_feature,
            self._check_feature_link_cycle, feature_id, link_to, kind)

    def remove_feature_link(self, feature_id: str, link_to: str = None,
                            kind: str = None) -> list[dict]:
        """Remove links of one feature; return the remaining link list.

        With ``link_to`` given, only links between the two features are
        removed; with ``link_to`` None, every link of ``kind`` touching
        the feature is removed in either direction. Removing a link
        that does not exist is a no-op.
        """
        return _remove_link(
            self._board, _FEATURE_LINKS_TABLE,
            self.get_feature, self.links_for_feature,
            feature_id, link_to, kind)

    def links_for_feature(self, feature_id: str) -> list[dict]:
        """Return the feature's links, oldest first.

        Each entry is ``{id, from_id, to_id, kind, created, direction}``
        where ``direction`` is ``out`` when the feature is the
        ``from_id`` and ``in`` when it is the ``to_id``. Links whose
        other feature no longer exists are included (the link rows
        outlive features).
        """
        return _links_for(self._board, _FEATURE_LINKS_TABLE, feature_id)

    def _check_feature_link_cycle(self, feature_id: str, link_to: str,
                                  kind: str) -> None:
        """Refuse a ``depends_on`` link that would close a cycle.

        ``related_to`` links are symmetric and exempt (never traversed
        here). Mirrors :meth:`LinksMixin._check_link_cycle` on the
        feature-link graph.
        """
        _check_link_cycle(self._board, _FEATURE_LINKS_TABLE,
                          feature_id, link_to, kind)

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
