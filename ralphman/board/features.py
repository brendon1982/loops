#!/usr/bin/env python3
"""Feature CRUD, scoping, rollup, and archive for BoardStore."""

from __future__ import annotations

import json
import time
import uuid

from ._common import (
    COLUMNS,
    FEATURE_STATUSES,
    _CARD_FIELDS,
    _FEATURE_FIELDS,
    _HISTORY_FIELDS,
    FeatureNotFoundError,
    publish_created,
)

#: The lean listing row fields for the archived listing (no worktree
#: triple — the listing is a catalogue view, not a worktree view).
_ARCHIVED_LIST_FIELDS = (
    "id", "title", "description", "status", "position",
    "needs_attention", "created", "updated",
)


class _Unset:
    """Sentinel: "argument not passed" (distinct from an explicit None)."""

    def __repr__(self):
        return "<unset>"


_UNSET = _Unset()


class FeaturesMixin:
    """Feature CRUD, card scoping, and rollup."""

    def create_feature(self, title: str, description: str = "",
                       status: str = "draft", position: float = None, *,
                       chat_id: str = None, worktree_path: str = None,
                       branch: str = None, base_sha: str = None) -> dict:
        """Create a new feature and a history row (reason ``create``).

        The id is generated like card ids (``uuid4().hex``); when
        ``position`` is None the feature is appended after the last
        feature (same midpoint scheme as cards). ``status`` must be one
        of :data:`FEATURE_STATUSES`. ``worktree_path`` / ``branch`` /
        ``base_sha`` describe the feature's git worktree (the Phase 5
        feature-coordinator hooks pass them when a worktree is created
        at creation time); all default to ``NULL``.

        After the feature row is committed, the durable
        ``feature_created`` event is published on the board channel (the
        store is the single publisher of feature-creation events);
        ``chatId`` is added to the payload when ``chat_id`` is given.
        """
        status = self._validate_feature_status(status)
        title = (title or "").strip()
        if not title:
            raise ValueError("Feature title must not be empty.")
        feature_id = uuid.uuid4().hex
        now = time.time()
        if position is None:
            position = self._next_feature_position()
        else:
            position = float(position)
        with self._board() as conn:
            conn.execute(
                "INSERT INTO features (id, title, description, status, "
                "position, needs_attention, worktree_path, branch, "
                "base_sha, created, updated) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
                (feature_id, title, description or "", status, position,
                 worktree_path, branch, base_sha, now, now),
            )
            self._record_feature_history(conn, feature_id, None, status,
                                         "create", when=now)
            self._index_feature(conn, {"id": feature_id, "title": title,
                                       "description": description or ""})
        feature = self.get_feature(feature_id)
        publish_created("feature_created", {"feature": feature},
                        chat_id=chat_id)
        return feature

    def get_feature(self, feature_id: str) -> dict:
        """Return the feature record or raise FeatureNotFoundError."""
        with self._board() as conn:
            row = conn.execute(
                "SELECT %s FROM features WHERE id = ?"
                % ", ".join(_FEATURE_FIELDS),
                (feature_id,),
            ).fetchone()
        if row is None:
            raise FeatureNotFoundError("Feature not found: %s" % feature_id)
        return dict(row)

    def update_feature(self, feature_id: str, title: str = None,
                       description: str = None, status: str = None,
                       needs_attention: int = None,
                       worktree_path=_UNSET, branch=_UNSET,
                       base_sha=_UNSET) -> dict:
        """Update a feature's editable fields. Returns the updated record.

        A ``status`` change appends a ``card_history`` row (the feature
        id as ``card_id``, ``reason`` ``status``); text edits refresh
        the feature's ``card_search`` index rows.

        ``worktree_path`` / ``branch`` / ``base_sha`` (the Phase 5
        feature-worktree triple) are keyword-only in practice; passing
        ``None`` explicitly CLEARS the column (the worktree-removal
        path needs that — a plain None default could not distinguish
        "not passed" from "clear it"), while the private ``_UNSET``
        sentinel means "not passed, leave alone". Callers must never
        pass the sentinel themselves.
        """
        self.get_feature(feature_id)  # existence check
        sets = []
        params = []
        text_changed = False
        if title is not None:
            title = title.strip()
            if not title:
                raise ValueError("Feature title must not be empty.")
            sets.append("title = ?")
            params.append(title)
            text_changed = True
        if description is not None:
            sets.append("description = ?")
            params.append(description)
            text_changed = True
        if status is not None:
            status = self._validate_feature_status(status)
            sets.append("status = ?")
            params.append(status)
        if needs_attention is not None:
            sets.append("needs_attention = ?")
            params.append(1 if int(needs_attention) else 0)
        # The worktree triple: explicit None clears the column (the
        # removal path), the sentinel leaves it untouched.
        for name, value in (("worktree_path", worktree_path),
                            ("branch", branch), ("base_sha", base_sha)):
            if value is not _UNSET:
                sets.append("%s = ?" % name)
                params.append(value)
        if sets:
            sets.append("updated = ?")
            params.append(time.time())
            params.append(feature_id)
            with self._board() as conn:
                # Read the pre-update status first: the history row must
                # record the transition from the old status, not from
                # the one just written.
                before = (self._feature_status(feature_id)
                          if status is not None else None)
                conn.execute("UPDATE features SET %s WHERE id = ?"
                             % ", ".join(sets), params)
                if status is not None:
                    self._record_feature_history(
                        conn, feature_id, before, status, "status")
            if text_changed:
                self.refresh_feature_search(feature_id)
        return self.get_feature(feature_id)

    def delete_feature(self, feature_id: str) -> None:
        """Delete a feature; cascade for non-done child cards (decision 14).

        The feature's goal cards that are NOT in ``done`` are deleted
        (their goal database files, tags, links, comments, and index
        rows go with them via :meth:`delete_card`); done cards are kept
        (their history/events survive — ``card_history`` is append-only
        and survives card deletion by design) with their ``feature_id``
        cleared (the feature row is gone; the relation is enforced in
        code). The feature's own ``card_search`` index rows are removed
        with it; its ``card_history`` rows (feature status log) survive.
        The feature's ``feature_links`` rows go with it in either
        direction (the link rows live in the feature namespace; their
        counterparts in ``card_links`` die with their cards).

        Stop-then-delete: when a child card is currently running (in
        ``wip``), the deletion path first signals the scheduler's
        cancel event through the store's ``stop_hook`` (wired to
        ``Scheduler.stop_current`` by ``paths``) so the loop observes
        the cancellation before its rows are removed.

        This NULL-clearing is the one sanctioned exception to the
        "every card has a feature parent" invariant: done cards are
        historical records, and their history must survive feature
        deletion.
        """
        self.get_feature(feature_id)  # existence check
        children = self.cards_for_feature(feature_id)
        for card in children:
            if card["column"] == "wip" and self.stop_hook is not None:
                # Signal the scheduler's cancel event before removing
                # the running card's rows (see delete_card).
                self.stop_hook()
        for card in children:
            if card["column"] != "done":
                self.delete_card(card["id"])
        with self._board() as conn:
            # Kept (done) cards lose their scoping: the feature row is
            # about to be gone, and the relation is enforced in code.
            conn.execute("UPDATE cards SET feature_id = NULL, updated = ? "
                         "WHERE feature_id = ?", (time.time(), feature_id))
            # The feature's feature_links rows go with it in either
            # direction (mirrors delete_card removing a card's
            # card_links rows).
            conn.execute("DELETE FROM feature_links WHERE from_id = ? "
                         "OR to_id = ?", (feature_id, feature_id))
            conn.execute("DELETE FROM features WHERE id = ?", (feature_id,))
            # The feature's own search index rows go with it.
            self._unindex_feature(conn, feature_id)

    def list_features(self) -> list[dict]:
        """Return all features, ordered by position then id."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM features" % ", ".join(_FEATURE_FIELDS)
            ).fetchall()
        features = [dict(row) for row in rows]
        features.sort(key=lambda f: (f["position"], f["id"]))
        return features

    def features_by_status(self) -> dict:
        """Return features grouped by status, each list ordered by position.

        Every allowed status is present (possibly empty), in
        :data:`FEATURE_STATUSES` order; features stranded in a retired
        status (an existing database predating the startup remap) are
        returned under that legacy status key rather than dropped.
        """
        grouped = {name: [] for name in FEATURE_STATUSES}
        for feature in self.list_features():
            grouped.setdefault(feature["status"], []).append(feature)
        return grouped

    # -- archive -----------------------------------------------------------

    def archive_feature(self, feature_id: str) -> dict:
        """Move a feature to ``archived`` (idempotent) + history row.

        The in-flight guard mirrors :meth:`update_feature`'s status
        validation: a feature whose goal loop is in flight (a ``wip``
        child card currently picked by the scheduler) is refused with
        :class:`ValueError` — stop the feature first. Re-archiving an
        already-archived feature succeeds (no history row, the
        ``updated`` timestamp is not rewritten either: nothing
        changed).
        """
        return self._set_feature_archive(feature_id, "archived")

    def unarchive_feature(self, feature_id: str) -> dict:
        """Restore an archived feature to ``draft`` (idempotent).

        Same in-flight guard as :meth:`archive_feature`. Unarchiving a
        feature that is not archived restores ``draft`` (the status a
        feature is born with; the previous status is not remembered
        past the archive transition). Re-unarchiving a ``draft``
        feature is a no-op (no history row).
        """
        return self._set_feature_archive(feature_id, "draft")

    def _set_feature_archive(self, feature_id: str, target: str) -> dict:
        """The archive/unarchive status write (shared by both ops).

        The wip-child guard stands in for the scheduler-boundary check
        the API layer runs (``tools.feature_board.feature_stop_support``): a ``wip``
        card is by definition the one currently being worked, so a
        feature with a wip child is refused the archive transition.
        The history row (reason ``status``) records the transition from
        the previous status; a no-op write records nothing.
        """
        self.get_feature(feature_id)  # existence check
        before = self._feature_status(feature_id)
        if before == target:
            return self.get_feature(feature_id)
        wip = self.cards_for_feature(feature_id)
        if any(card["column"] == "wip" for card in wip):
            raise ValueError(
                "Cannot archive a feature with a goal loop in flight; "
                "stop the feature first.")
        with self._board() as conn:
            conn.execute(
                "UPDATE features SET status = ?, updated = ? WHERE id = ?",
                (target, time.time(), feature_id))
            self._record_feature_history(
                conn, feature_id, before, target, "status")
        return self.get_feature(feature_id)

    def list_archived_features(self, limit: int, offset: int = 0,
                               title_filter: str = None) -> list[dict]:
        """One page of archived features, most recently updated first.

        Lean rows: ``{id, title, description, status, position,
        needs_attention, created, updated}`` — no goal ``cards``
        payload (the archived listing is a catalogue view). Both
        paging arguments must be non-negative ints (``ValueError``
        otherwise; bools are rejected) and are passed as bound
        parameters, never interpolated into the SQL. ``title_filter``
        is a case-insensitive substring match applied before paging
        (the chat archive's contract, chats/status_ops.py).
        """
        for name, value in (("limit", limit), ("offset", offset)):
            if isinstance(value, bool) or not isinstance(value, int) \
                    or value < 0:
                raise ValueError("%s must be a non-negative int, got %r"
                                 % (name, value))
        sql = ("SELECT %s FROM features WHERE status = 'archived' "
               % ", ".join(_ARCHIVED_LIST_FIELDS))
        params: list = []
        if title_filter:
            # Case-insensitive substring match: lower() both sides, with
            # LIKE's wildcard characters in the filter escaped (and
            # declared with ESCAPE '\' so they stay literal) — the
            # chat archive's contract (chats/status_ops.py).
            escaped = (title_filter.lower()
                       .replace("\\", "\\\\").replace("%", "\\%")
                       .replace("_", "\\_"))
            sql += "AND LOWER(title) LIKE ? ESCAPE '\\' "
            params.append("%" + escaped + "%")
        sql += "ORDER BY updated DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._board() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def set_card_feature(self, card_id: str, feature_id: str = None) -> dict:
        """Scope a card to a feature.

        ``feature_id`` is required and must name an existing feature;
        passing None raises ``ValueError`` (cards cannot be unscoped —
        the only sanctioned NULL-clearing is the done-card cleanup in
        :meth:`delete_feature`). Returns the updated card record.
        """
        self.get_card(card_id)  # existence check
        if feature_id is None:
            raise ValueError("A goal must have a feature parent; "
                             "pass feature_id.")
        self.get_feature(feature_id)  # existence check
        with self._board() as conn:
            conn.execute(
                "UPDATE cards SET feature_id = ?, updated = ? WHERE id = ?",
                (feature_id, time.time(), card_id))
        return self.get_card(card_id)

    def cards_for_feature(self, feature_id: str) -> list[dict]:
        """Return the feature's cards, in board order (column, position)."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM cards WHERE feature_id = ?"
                % ", ".join(_CARD_FIELDS),
                (feature_id,),
            ).fetchall()
        cards = [dict(row) for row in rows]
        order = {name: i for i, name in enumerate(COLUMNS)}
        cards.sort(key=lambda c: (order[c["column"]], c["position"], c["id"]))
        return cards

    def feature_rollup(self, feature_id: str) -> dict:
        """Return the feature's card counts per column (rollup helper).

        The result maps every allowed column to its card count (zero
        when empty) and adds ``total`` (all cards) and ``needs_attention``
        (the feature's flag). Raises FeatureNotFoundError for an unknown
        feature id. Used later by the feature coordinator; tested now.
        """
        self.get_feature(feature_id)  # existence check
        counts = {name: 0 for name in COLUMNS}
        with self._board() as conn:
            rows = conn.execute(
                "SELECT column, COUNT(*) FROM cards WHERE feature_id = ? "
                "GROUP BY column", (feature_id,),
            ).fetchall()
        for column, count in rows:
            counts[column] = int(count)
        counts["total"] = sum(counts[name] for name in COLUMNS)
        counts["needs_attention"] = int(
            self.get_feature(feature_id)["needs_attention"])
        return counts

    def feature_history(self, feature_id: str) -> list[dict]:
        """Return the feature's status history, oldest first.

        Feature status changes are recorded in ``card_history`` with
        the feature id as ``card_id`` (see the module docstring).
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM card_history WHERE card_id = ? "
                "ORDER BY id ASC" % ", ".join(_HISTORY_FIELDS),
                (feature_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_feature_worktree_history(self, feature_id: str,
                                        detail: dict, when: float = None) -> None:
        """Append one ``worktree_created`` feature history row.

        One row per successful worktree-creation episode (fresh
        creation or linked-shared adoption); the table is append-only,
        so N episodes accumulate as N rows. ``detail`` is stored as a
        JSON object carrying the episode's ``branch`` and
        ``worktree_path``. The feature's current status fills the row's
        ``from_column``/``to_column`` (a creation episode is not a
        status move).
        """
        feature = self.get_feature(feature_id)  # existence check
        status = feature["status"]
        with self._board() as conn:
            self._record_feature_history(
                conn, feature_id, status, status, "worktree_created",
                when=when, detail=json.dumps(detail))

    def set_feature_attention(self, feature_id: str, needs_attention: bool) -> dict:
        """Set or clear a feature's ``needs_attention`` flag atomically.

        The flag write and its history row (reason ``attention_set``
        on 0 -> 1, ``attention_cleared`` on 1 -> 0) happen in one
        transaction, so the flag lifecycle is never observable
        without its trace. When the flag already holds the requested
        value, nothing is written and no row is recorded.
        """
        self.get_feature(feature_id)  # existence check
        target = 1 if needs_attention else 0
        reason = "attention_set" if target else "attention_cleared"
        now = time.time()
        with self._board() as conn:
            before = conn.execute(
                "SELECT needs_attention, status FROM features WHERE id = ?",
                (feature_id,)).fetchone()
            if before is not None and bool(before[0]) != bool(target):
                conn.execute(
                    "UPDATE features SET needs_attention = ?, updated = ? "
                    "WHERE id = ?", (target, now, feature_id))
                self._record_feature_history(
                    conn, feature_id, before[1], before[1], reason,
                    when=now)
        return self.get_feature(feature_id)

    def _next_feature_position(self) -> float:
        """Return a position after the last feature (midpoint scheme)."""
        with self._board() as conn:
            row = conn.execute(
                "SELECT MAX(position) FROM features").fetchone()
        return (row[0] or 0.0) + 1.0

    def _feature_status(self, feature_id: str):
        """Return the feature's current status (None when it is gone)."""
        with self._board() as conn:
            row = conn.execute("SELECT status FROM features WHERE id = ?",
                               (feature_id,)).fetchone()
        return row[0] if row is not None else None

    def rewrite_feature_status(self, feature_id: str, status: str) -> dict:
        """Write a feature status without status-set validation.

        Recovery-only escape hatch: the startup stranded-status remap
        must read and rewrite rows stranded in retired statuses
        (``reviewing`` — no longer valid write targets for ordinary
        updates; :meth:`update_feature` validates against
        :data:`FEATURE_STATUSES`), and tests seed such rows the same
        way a pre-removal database would hold them. Used only by
        ``Coordinator.recover`` and its tests; every other caller must
        go through :meth:`update_feature`.
        """
        self.get_feature(feature_id)  # existence check
        before = self._feature_status(feature_id)
        with self._board() as conn:
            conn.execute("UPDATE features SET status = ?, updated = ? "
                         "WHERE id = ?", (status, time.time(), feature_id))
            self._record_feature_history(conn, feature_id, before, status,
                                         "status")
        return self.get_feature(feature_id)

