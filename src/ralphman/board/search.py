#!/usr/bin/env python3
"""Full-text search index maintenance for BoardStore (card_search FTS5).

The ``card_search`` FTS5 index (board database) covers card
``title``/``description``, the goal ``title``/``body`` of each card's
goal database, the card's comment texts, and feature ``title``/
``description``. FTS5 triggers cannot reach across databases, so the
index is maintained by explicit calls: :meth:`BoardStore.rebuild_search_index`
for a full rebuild, and the per-card / per-feature hooks
(:meth:`_index_card`, :meth:`_unindex_card`, :meth:`refresh_card_search`,
:meth:`_index_feature`, :meth:`_unindex_feature`) invoked from
create/update/delete and goal-text writes. A one-time bootstrap rebuilds
the index on first store construction when it is empty but cards exist.

Archived features stay indexed (settled decision): archiving is a status
move, not a deletion — the feature's text is history, like its
``card_history`` rows. Every consumer of the index decides for itself
whether archived rows should surface: the archived listing's title filter
filters by ``status = 'archived'`` anyway, and the ``board_search`` chat
tool returns archived feature rows on purpose (the tool is how a chat
researches the whole board, archived work included; an archived feature
carries no live card rows of its own to pollute result columns).
"""

from __future__ import annotations

import sqlite3

from ._common import (
    resolve_goal_db,
    CardNotFoundError,
    FeatureNotFoundError,
    _read_goal_row,
)


class SearchMixin:
    """card_search FTS5 index maintenance."""

    def rebuild_search_index(self) -> int:
        """Rebuild the whole ``card_search`` index; return the row count.

        Every card contributes one ``card`` row (title + description)
        and, when its goal database exists and holds a goal row, one
        ``goal`` row (goal title + body), plus one ``comment`` row when
        the card has comments; every feature contributes one ``feature``
        row (title + description). The rebuild is a single transaction:
        delete all index rows, then re-insert from the catalogue, the
        features table, and the per-card goal databases.
        """
        cards = self.list_cards()
        features = self.list_features()
        with self._board() as conn:
            conn.execute("DELETE FROM card_search")
            for card in cards:
                self._index_card(conn, card)
                self._index_comments(conn, card["id"])
            for feature in features:
                self._index_feature(conn, feature)
            count = conn.execute(
                "SELECT COUNT(*) FROM card_search").fetchone()[0]
        return int(count)

    def refresh_card_search(self, card_id: str) -> None:
        """Re-index one card (call after its goal text was written).

        Deletes the card's existing index rows and re-inserts them from
        the current catalogue record, goal database, and comments. A
        no-op for an unknown card id (the card may have just been
        deleted).
        """
        try:
            card = self.get_card(card_id)
        except CardNotFoundError:
            return
        with self._board() as conn:
            self._unindex_card(conn, card_id)
            self._index_card(conn, card)
            self._index_comments(conn, card_id)

    def refresh_feature_search(self, feature_id: str) -> None:
        """Re-index one feature (call after its text was edited).

        Deletes the feature's existing index rows and re-inserts them
        from the current feature record. A no-op for
        an unknown feature id (the feature may have just been deleted).
        """
        try:
            feature = self.get_feature(feature_id)
        except FeatureNotFoundError:
            return
        with self._board() as conn:
            self._unindex_feature(conn, feature_id)
            self._index_feature(conn, feature)

    def _bootstrap_search_index(self) -> None:
        """One-time bootstrap: rebuild the index if it is empty but cards exist.

        Runs on every store construction; the check is two cheap
        COUNT queries, and the rebuild only fires for databases created
        before the FTS5 migration (or after an index wipe).
        """
        try:
            with self._board() as conn:
                indexed = conn.execute(
                    "SELECT COUNT(*) FROM card_search").fetchone()[0]
                cards = conn.execute(
                    "SELECT COUNT(*) FROM cards").fetchone()[0]
                features = conn.execute(
                    "SELECT COUNT(*) FROM features").fetchone()[0]
        except sqlite3.Error:
            return  # never let the bootstrap break store construction
        if not indexed and (cards or features):
            self.rebuild_search_index()

    @staticmethod
    def _index_card(conn: sqlite3.Connection, card: dict) -> None:
        """Insert one card's index rows inside the caller's transaction.

        The ``card`` row holds the catalogue title and description; the
        ``goal`` row (when the goal database exists and has a goal row)
        holds the goal title and body. Comments are indexed separately
        by :meth:`_index_comments`. Empty text is skipped so the index
        stays small.
        """
        card_text = " ".join(
            part for part in (card.get("title"), card.get("description"))
            if part and part.strip())
        if card_text:
            conn.execute(
                "INSERT INTO card_search (card_id, source, text) "
                "VALUES (?, 'card', ?)",
                (card["id"], card_text))
        goal = _read_goal_row(
            resolve_goal_db(card.get("goal_db"), card.get("id")))
        if goal is not None:
            goal_text = " ".join(
                part for part in goal if part and part.strip())
            if goal_text:
                conn.execute(
                    "INSERT INTO card_search (card_id, source, text) "
                    "VALUES (?, 'goal', ?)",
                    (card["id"], goal_text))

    @staticmethod
    def _index_comments(conn: sqlite3.Connection, card_id: str) -> None:
        """Insert one card's ``comment`` index row inside the transaction.

        All of the card's comment texts are joined into a single row
        (source ``comment``); a card without comments contributes no
        row. Comments are append-only, so a single joined row keeps the
        index small and refreshes trivially.
        """
        rows = conn.execute(
            "SELECT text FROM card_comments WHERE card_id = ? "
            "ORDER BY id ASC", (card_id,)).fetchall()
        text = " ".join(
            part for part in (row[0] for row in rows) if part and part.strip())
        if text:
            conn.execute(
                "INSERT INTO card_search (card_id, source, text) "
                "VALUES (?, 'comment', ?)",
                (card_id, text))

    @staticmethod
    def _unindex_card(conn: sqlite3.Connection, card_id: str) -> None:
        """Delete one card's index rows inside the caller's transaction."""
        conn.execute("DELETE FROM card_search WHERE card_id = ?", (card_id,))

    @staticmethod
    def _index_feature(conn: sqlite3.Connection, feature: dict) -> None:
        """Insert one feature's index row inside the caller's transaction.

        The row carries the feature id in ``card_id`` and source
        ``feature``; empty text is skipped so the index stays small.
        """
        text = " ".join(
            part for part in (feature.get("title"), feature.get("description"))
            if part and part.strip())
        if text:
            conn.execute(
                "INSERT INTO card_search (card_id, source, text) "
                "VALUES (?, 'feature', ?)",
                (feature["id"], text))

    @staticmethod
    def _unindex_feature(conn: sqlite3.Connection, feature_id: str) -> None:
        """Delete one feature's index rows inside the caller's transaction."""
        conn.execute(
            "DELETE FROM card_search WHERE card_id = ? AND source = 'feature'",
            (feature_id,))
