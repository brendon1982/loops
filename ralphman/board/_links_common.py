#!/usr/bin/env python3
"""Shared link implementation for the board link mixins.

The card-level (:mod:`ralphman.board.links`) and feature-level
(:mod:`ralphman.board.feature_links`) link mixins are the same
relation over different tables (``card_links`` vs ``feature_links``)
and entity nouns. This module owns the implementation as plain
functions parameterized by the small vocabulary difference:

* ``table`` — the link table name;
* ``entity`` — the entity noun for error messages ("card"/"feature");
* ``exists`` — an existence-check callable (raises the entity's
  NotFoundError for an unknown id);
* ``links_for`` — the entity's link-listing callable;
* ``cycle_check`` — the entity's cycle-check callable.

Passing the parameters explicitly (rather than overriding hooks on a
shared base) keeps the two mixins independent: neither can accidentally
resolve the other's accessor through the :class:`BoardStore` MRO.

The two id namespaces are disjoint, so the tables stay separate; the
relation rules (idempotent insert, self-link refusal, cycle refusal for
``depends_on``, ``related_to`` exemption) are identical.
"""

from __future__ import annotations

import time

from ._common import LINK_KINDS


def _normalize_kind(kind: str) -> str:
    """Validate a link kind against ``LINK_KINDS`` and strip it.

    None is coerced through ``str(kind or "")`` so the invalid-kind
    error reports ``''`` exactly as the pre-unification code did.
    """
    kind = str(kind or "").strip()
    if kind not in LINK_KINDS:
        raise ValueError(
            "Invalid link kind: %r (allowed: %s)"
            % (kind, ", ".join(LINK_KINDS)))
    return kind


def add_link(connected, table: str, entity: str, exists, links_for,
             cycle_check, entity_id: str, link_to: str, kind: str) -> list[dict]:
    """Add a directed link from ``entity_id`` to ``link_to``.

    ``kind`` is one of ``depends_on``, ``related_to``; ``depends_on``
    is the sequencing edge. Adding the same ``(from_id, to_id, kind)``
    triple twice is a no-op (the UNIQUE constraint makes it
    idempotent). Self-links are refused for every kind; ``depends_on``
    links that would create a cycle are refused with a ValueError
    naming the cycle. ``connected`` is the store's ``_board`` context
    manager factory. Returns the entity's link list after the
    operation.
    """
    exists(entity_id)  # existence check
    exists(link_to)  # existence check
    kind = _normalize_kind(kind)
    if entity_id == link_to:
        raise ValueError(
            "A %s cannot link to itself: %s" % (entity, entity_id))
    if kind == "depends_on":
        cycle_check(entity_id, link_to, kind)
    with connected() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO %s (from_id, to_id, kind, "
            "created) VALUES (?, ?, ?, ?)" % table,
            (entity_id, link_to, kind, time.time()))
    return links_for(entity_id)


def remove_link(connected, table: str, exists, links_for, entity_id: str,
                link_to: str = None, kind: str = None) -> list[dict]:
    """Remove links of one entity; return the remaining link list.

    With ``link_to`` given, only links between the two entities are
    removed (all kinds when ``kind`` is None, otherwise just that
    kind). With ``link_to`` None, every link of ``kind`` touching the
    entity is removed in either direction (``kind`` None removes all
    of the entity's links). Removing a link that does not exist is a
    no-op.
    """
    exists(entity_id)  # existence check
    if kind is not None:
        kind = _normalize_kind(kind)
    with connected() as conn:
        if link_to:
            link_to = str(link_to).strip()
            sql = "DELETE FROM %s WHERE " \
                  "((from_id = ? AND to_id = ?) OR (from_id = ? AND " \
                  "to_id = ?))" % table
            params = [entity_id, link_to, link_to, entity_id]
            if kind is not None:
                sql += " AND kind = ?"
                params.append(kind)
            conn.execute(sql, params)
        else:
            sql = "DELETE FROM %s WHERE (from_id = ? OR " \
                  "to_id = ?)" % table
            params = [entity_id, entity_id]
            if kind is not None:
                sql += " AND kind = ?"
                params.append(kind)
            conn.execute(sql, params)
    return links_for(entity_id)


def links_for(connected, table: str, entity_id: str) -> list[dict]:
    """Return the entity's links, oldest first.

    Each entry is ``{id, from_id, to_id, kind, created, direction}``
    where ``direction`` is ``out`` when the entity is the ``from_id``
    and ``in`` when it is the ``to_id``. Links whose other entity no
    longer exists are included (the link rows outlive the entities).
    """
    with connected() as conn:
        rows = conn.execute(
            "SELECT id, from_id, to_id, kind, created FROM %s "
            "WHERE from_id = ? OR to_id = ? ORDER BY id ASC" % table,
            (entity_id, entity_id),
        ).fetchall()
    links = []
    for row in rows:
        entry = dict(row)
        entry["direction"] = "out" if entry["from_id"] == entity_id else "in"
        links.append(entry)
    return links


def check_link_cycle(connected, table: str, entity_id: str, link_to: str,
                     kind: str) -> None:
    """Refuse a ``depends_on`` link that would close a cycle.

    ``depends_on`` is the only gating edge and the only cycle-relevant
    kind: the new link ``entity_id -> link_to`` closes a cycle exactly
    when ``entity_id`` is already reachable from ``link_to`` through
    existing ``depends_on`` links. ``related_to`` links are symmetric
    and exempt (never traversed here).
    """
    with connected() as conn:
        rows = conn.execute(
            "SELECT from_id, to_id FROM %s "
            "WHERE kind = 'depends_on'" % table).fetchall()
    adjacency: dict = {}
    for row in rows:
        adjacency.setdefault(row[0], []).append(row[1])
    # Breadth-first walk from link_to; if we reach entity_id, the new
    # edge would close a cycle.
    seen = {link_to}
    queue = [link_to]
    while queue:
        node = queue.pop(0)
        if node == entity_id:
            raise ValueError(
                "Link would create a cycle: %s already reaches %s "
                "through %s links" % (link_to, entity_id, kind))
        for nxt in adjacency.get(node, ()):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
