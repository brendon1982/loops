#!/usr/bin/env python3
"""Feature CRUD, scoping, rollup, and review-pipeline storage for BoardStore."""

from __future__ import annotations

import time
import uuid

from ._common import (
    COLUMNS,
    FEATURE_STATUSES,
    _CARD_FIELDS,
    _FEATURE_FIELDS,
    _HISTORY_FIELDS,
    FeatureNotFoundError,
)


class FeaturesMixin:
    """Feature CRUD, card scoping, rollup, and pipeline storage."""

    def create_feature(self, title: str, description: str = "",
                       status: str = "draft", position: float = None) -> dict:
        """Create a new feature and a history row (reason ``create``).

        The id is generated like card ids (``uuid4().hex``); when
        ``position`` is None the feature is appended after the last
        feature (same midpoint scheme as cards). ``status`` must be one
        of :data:`FEATURE_STATUSES`.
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
                "position, needs_attention, created, updated) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (feature_id, title, description or "", status, position,
                 now, now),
            )
            self._record_feature_history(conn, feature_id, None, status,
                                         "create", when=now)
            self._index_feature(conn, {"id": feature_id, "title": title,
                                       "description": description or ""})
        return self.get_feature(feature_id)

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
                       needs_attention: int = None) -> dict:
        """Update a feature's editable fields. Returns the updated record.

        A ``status`` change appends a ``card_history`` row (the feature
        id as ``card_id``, ``reason`` ``status``); text edits refresh
        the feature's ``card_search`` index rows.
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
            conn.execute("DELETE FROM features WHERE id = ?", (feature_id,))
            # The feature's pipeline rows outlive the feature row (the
            # pipeline tables are not cascade-deleted), so drop their
            # index rows explicitly alongside the feature's own.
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
        :data:`FEATURE_STATUSES` order.
        """
        grouped = {name: [] for name in FEATURE_STATUSES}
        for feature in self.list_features():
            grouped[feature["status"]].append(feature)
        return grouped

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

    # -- review pipeline storage ----------------------------------
    #
    # The pipeline tables (``pipeline_runs`` / ``pipeline_steps`` /
    # ``pipeline_events`` / ``goal_proposals``, board schema migration 11)
    # are written by the feature coordinator: the run/step
    # lifecycle rows here, the event stream through
    # ``ralphman.agent.sinks.PipelineEventSink``, and the consolidation
    # proposals through :meth:`record_proposal` (the ``propose_goal``
    # tool's write path).

    def create_pipeline_run(self, feature_id: str, round: int) -> int:
        """Insert a ``pipeline_runs`` row (status ``running``); return its id.

        ``round`` is the feature's pipeline round number (1-based). The
        feature must exist. The row starts ``running`` with ``started``
        set; :meth:`finish_pipeline_run` closes it.
        """
        self.get_feature(feature_id)  # existence check
        now = time.time()
        with self._board() as conn:
            cursor = conn.execute(
                "INSERT INTO pipeline_runs (feature_id, round, status, "
                "started, finished, outcome) VALUES (?, ?, 'running', ?, "
                "NULL, NULL)",
                (feature_id, int(round), now),
            )
            return int(cursor.lastrowid)

    def get_pipeline_run(self, run_id: int) -> dict | None:
        """Return one ``pipeline_runs`` row as a dict, or None."""
        with self._board() as conn:
            row = conn.execute(
                "SELECT id, feature_id, round, status, started, finished, "
                "outcome FROM pipeline_runs WHERE id = ?",
                (int(run_id),),
            ).fetchone()
        return dict(row) if row is not None else None

    def finish_pipeline_run(self, run_id: int, status: str,
                            outcome: str = None) -> None:
        """Close a pipeline run: set ``status``/``outcome``/``finished``.

        ``status`` is ``complete`` (the run finished), ``failed`` (a
        step or the consolidation errored), or ``stopped`` (cancelled).
        """
        with self._board() as conn:
            conn.execute(
                "UPDATE pipeline_runs SET status = ?, outcome = ?, "
                "finished = ? WHERE id = ?",
                (status, outcome, time.time(), int(run_id)),
            )

    def list_pipeline_runs(self, feature_id: str = None) -> list[dict]:
        """Return pipeline runs (optionally per feature), oldest first."""
        sql = ("SELECT id, feature_id, round, status, started, finished, "
               "outcome FROM pipeline_runs")
        params: tuple = ()
        if feature_id is not None:
            sql += " WHERE feature_id = ?"
            params = (feature_id,)
        sql += " ORDER BY id ASC"
        with self._board() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def create_pipeline_step(self, run_id: int, name: str,
                             system_prompt: str) -> int:
        """Insert a ``pipeline_steps`` row (status ``running``); return id.

        The row snapshots the step config (name + system prompt) as it
        was at run time. ``run_id`` must name an existing run.
        """
        if self.get_pipeline_run(run_id) is None:
            raise ValueError("Pipeline run not found: %s" % run_id)
        now = time.time()
        with self._board() as conn:
            cursor = conn.execute(
                "INSERT INTO pipeline_steps (run_id, name, system_prompt, "
                "status, started, finished, tokens, steps, error) "
                "VALUES (?, ?, ?, 'running', ?, NULL, NULL, NULL, NULL)",
                (int(run_id), name, system_prompt, now),
            )
            return int(cursor.lastrowid)

    def finish_pipeline_step(self, run_id: int, step_id: int, status: str,
                             *, tokens: int = None, steps: int = None,
                             error: str = None) -> None:
        """Close a pipeline step: status, counters, error, ``finished``."""
        with self._board() as conn:
            conn.execute(
                "UPDATE pipeline_steps SET status = ?, finished = ?, "
                "tokens = ?, steps = ?, error = ? WHERE id = ? AND run_id = ?",
                (status, time.time(), tokens, steps, error, int(step_id),
                 int(run_id)),
            )

    def list_pipeline_steps(self, run_id: int) -> list[dict]:
        """Return a run's steps in execution order."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT id, run_id, name, system_prompt, status, started, "
                "finished, tokens, steps, error FROM pipeline_steps "
                "WHERE run_id = ? ORDER BY id ASC", (int(run_id),),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_proposal(self, feature_id: str, run_id: int, title: str,
                        body: str = "", rationale: str = "") -> int:
        """Insert a ``goal_proposals`` row (status ``proposed``); return id.

        The write path of the ``propose_goal`` tool (consolidation
        registry only). ``feature_id`` must name an existing feature;
        ``run_id`` must name an existing pipeline run. The title must
        not be empty.
        """
        self.get_feature(feature_id)  # existence check
        if self.get_pipeline_run(run_id) is None:
            raise ValueError("Pipeline run not found: %s" % run_id)
        title = (title or "").strip()
        if not title:
            raise ValueError("Proposal title must not be empty.")
        with self._board() as conn:
            cursor = conn.execute(
                "INSERT INTO goal_proposals (feature_id, run_id, title, "
                "body, rationale, status, created, materialized_card_id) "
                "VALUES (?, ?, ?, ?, ?, 'proposed', ?, NULL)",
                (feature_id, int(run_id), title, body or "",
                 rationale or "", time.time()),
            )
            return int(cursor.lastrowid)

    def list_proposals(self, feature_id: str = None,
                       status: str = None) -> list[dict]:
        """Return proposals (optionally filtered), oldest first."""
        sql = ("SELECT id, feature_id, run_id, title, body, rationale, "
               "status, created, materialized_card_id FROM goal_proposals")
        clauses = []
        params: list = []
        if feature_id is not None:
            clauses.append("feature_id = ?")
            params.append(feature_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id ASC"
        with self._board() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def mark_proposal_materialized(self, proposal_id: int,
                                   card_id: str) -> None:
        """Mark a proposal ``materialized`` with its goal card id."""
        with self._board() as conn:
            conn.execute(
                "UPDATE goal_proposals SET status = 'materialized', "
                "materialized_card_id = ? WHERE id = ?",
                (card_id, int(proposal_id)),
            )