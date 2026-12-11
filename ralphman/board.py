#!/usr/bin/env python3
"""Kanban board storage for RalphMan: catalogue + per-goal databases.

Two kinds of SQLite database are used:

* a central board catalogue database (``data/board.db``) listing every
  card (id, title, column, position, timestamps) plus the append-only
  ``card_history`` movement log;
* one database per card (``data/goals/goal-<id>.db``) holding that
  card's goal text, loop iterations, event stream, and exporter
  high-water mark.

All access goes through the :class:`BoardStore` abstraction so the
storage engine can be swapped out later without touching the server or
the UI. The module mirrors :mod:`chats` in structure and style.

Design notes
------------

* ``move_card`` appends a ``card_history`` row for every successful
  movement (and for card creation, with ``from_column`` NULL and reason
  ``create``). ``reorder`` — a pure position change within the same
  column — deliberately does NOT write history: it is not a movement,
  just a re-sequencing of cards already in the same column.
* ``position`` is REAL, so inserting at a given position is a midpoint
  insert between neighbours (O(1) writes, no renumbering).
* Card deletion removes the card row, its ``card_tags`` rows, and its
  goal database file, but ``card_history`` rows survive: the log is
  append-only and outlives the cards it describes. Orphan tag names may
  remain in ``tags`` (tag names are cheap to recreate on demand).
* Tag names are normalised (trimmed, lowercased) and created on demand
  in the ``tags`` table; ``card_tags`` links cards to tags.
* ``card_links`` records relations between cards (``depends_on``,
  ``related_to``, ``blocks``). ``from_id``/``to_id`` are deliberately
  NOT foreign keys (the log-style tables in this schema outlive cards):
  deleting a card removes its link rows explicitly, and a link whose
  target card no longer exists simply resolves to ``(deleted)``.
  ``depends_on``/``blocks`` links are cycle-checked on insert; self
  links are refused for every kind.
* ``card_comments`` holds the card's annotations (decisions, caveats,
  context). Comments are append-only: there is no update or delete of
  individual comments. ``card_id`` is deliberately NOT a foreign key;
  deleting a card removes its comment rows explicitly.
* The ``card_search`` FTS5 index (board database) covers card
  ``title``/``description``, the goal ``title``/``body`` of each
  card's goal database, the card's comment texts, feature
  ``title``/``description``, and feature pipeline data (step errors
  and proposal titles/bodies). FTS5
  triggers cannot reach across databases, so the index is maintained
  by explicit calls: :meth:`BoardStore.rebuild_search_index` for a
  full rebuild, and the per-card / per-feature hooks
  (:meth:`_index_card`, :meth:`_unindex_card`,
  :meth:`refresh_card_search`, :meth:`_index_feature`,
  :meth:`_unindex_feature`) invoked from create/update/delete and
  goal-text writes. A one-time bootstrap rebuilds the index on first
  store construction when it is empty but cards exist.
* Pipeline indexing cut (goal 26): only the searchable text of a
  feature's pipeline is indexed — the ``error`` text of each
  ``pipeline_steps`` row and the ``title``/``body`` of each
  ``goal_proposals`` row (source ``pipeline``, feature id in
  ``card_id``). The full ``pipeline_events`` transcript is
  deliberately NOT indexed: it is a high-volume machine event stream
  whose payloads would drown real matches in noise. The index rows
  are keyed by feature id, so they are rebuilt whenever the feature
  text changes (:meth:`refresh_feature_search`) and removed with the
  feature (:meth:`delete_feature`); pipeline writes themselves do not
  refresh the index — the next feature edit or full rebuild picks
  them up.
* Features (goal 10) are the feature-level work entities: a
  ``features`` table in the board database plus a nullable
  ``cards.feature_id`` scoping column. Feature status changes are
  recorded in ``card_history`` with the feature id as ``card_id``
  (``from_column``/``to_column`` hold the feature status; ``reason``
  is ``create`` or ``status``) — the table is append-only and
  survives deletion by design, so feature history outlives the
  feature row just like card history outlives cards.
* Feature deletion policy (settled decision 14): cascade for
  non-done child cards. Deleting a feature deletes its goal cards
  that are not in ``done`` (and their goal database files), keeps
  done cards (their history/events survive), and removes the
  feature's ``card_search`` index rows. When a child card is
  currently running (in ``wip``), the deletion path first signals the
  in-server scheduler's cancel event via the optional ``stop_hook``
  (wired to the scheduler's ``stop_current`` by ``paths``) so the
  loop observes the cancellation before its rows are removed.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import time
import uuid

try:
    from ralphman.migrations import board_migrations
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # ``board_migrations`` lives in the migrations package, not directly on
    # sys.path, so import the package (which aliases the schema modules
    # under their bare names) and pull the module out of it.
    import migrations
    board_migrations = migrations.board_migrations

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BOARD_DB = os.path.join(DATA_DIR, "board.db")

#: The five allowed columns, in board order.
COLUMNS = ("backlog", "todo", "wip", "done", "failed")

#: The allowed movement reasons recorded in card_history.
REASONS = ("create", "user", "scheduler", "recovery", "stop")

#: The allowed card-link kinds recorded in card_links.
LINK_KINDS = ("depends_on", "related_to", "blocks")

#: The allowed feature statuses recorded in features.status.
FEATURE_STATUSES = ("draft", "running", "reviewing", "complete",
                    "attention")

#: The allowed feature history reasons recorded in card_history for
#: feature rows (the feature id in ``card_id``).
FEATURE_REASONS = ("create", "status")

_CARD_FIELDS = (
    "id", "title", "description", "column", "position",
    "workspace", "instance", "goal_db", "feature_id",
    "created", "updated", "started_at", "finished_at",
    "exit_status", "error",
)

_HISTORY_FIELDS = (
    "id", "card_id", "from_column", "to_column",
    "reason", "exit_status", "error", "created",
)

_FEATURE_FIELDS = (
    "id", "title", "description", "status", "position",
    "needs_attention", "worktree_path", "created", "updated",
)


def _read_goal_row(goal_db) -> tuple | None:
    """Return the goal row's (title, body) or None when unavailable.

    Used by the search-index rebuild/refresh paths: a missing goal
    database file or a missing goal row simply contributes no ``goal``
    index row.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return None
    try:
        with sqlite_conn.connection(goal_db, mode="reader") as conn:
            row = conn.execute(
                "SELECT title, body FROM goal WHERE id = 1").fetchone()
    except sqlite3.Error:
        return None
    return tuple(row) if row is not None else None


def _normalise_tag_names(names) -> list[str]:
    """Normalise tag names: trim, lowercase, drop empties, dedupe.

    A single string is treated as one name; an iterable of strings is
    normalised element-wise. The result keeps first-seen order.
    """
    if names is None:
        return []
    if isinstance(names, str):
        names = [names]
    seen: dict = {}
    for name in names:
        normalised = str(name or "").strip().lower()
        if normalised and normalised not in seen:
            seen[normalised] = None
    return list(seen)


def goal_db_path(card_id: str, directory: str = None) -> str:
    """Return the per-goal database path for a card id.

    Per-goal databases live in a ``goals`` subfolder of the data folder.
    """
    directory = directory or os.path.join(DATA_DIR, "goals")
    return os.path.join(directory, "goal-%s.db" % card_id)


class CardNotFoundError(Exception):
    """Raised when a card id does not exist in the catalogue."""


class FeatureNotFoundError(Exception):
    """Raised when a feature id does not exist in the catalogue."""


class BoardStore:
    """Abstraction over Kanban board persistence.

    The public surface (create/get/update/delete/move/reorder/history) is
    the contract the server relies on; alternative backends can implement
    the same methods and be dropped in.
    """

    def __init__(self, board_path: str = None, directory: str = None,
                 loop_prompt: str = None, stop_hook=None,
                 journal_mode: str = None):
        self.board_path = board_path or BOARD_DB
        self.directory = directory or os.path.join(
            os.path.dirname(self.board_path), "goals")
        # Test-only seam (see tools/sqlite_conn.py): ``None`` — the
        # production default — keeps WAL everywhere. Tests may pass an
        # explicit journal mode (e.g. "OFF") so throwaway databases skip
        # the WAL close-time checkpoint. Production never passes it.
        self.journal_mode = journal_mode
        # Optional callable invoked before a feature deletion removes a
        # currently-running (wip) child card: it must signal the
        # scheduler's cancel event (``Scheduler.stop_current``) so the
        # loop observes the cancellation before its rows are removed.
        # ``paths`` wires it to the in-server scheduler; tests may pass
        # a fake. None means no scheduler is reachable (deletion still
        # proceeds — the wip card is simply removed).
        self.stop_hook = stop_hook
        os.makedirs(os.path.dirname(self.board_path), exist_ok=True)
        os.makedirs(self.directory, exist_ok=True)
        self._migrate_board()
        self._bootstrap_search_index()
        self._seed_loop_config(loop_prompt)

    # -- catalogue ---------------------------------------------------------

    def _board(self):
        """Context manager yielding a board connection, always closed.

        Delegates to :func:`tools.sqlite_conn.connection`, the shared
        factory: WAL + synchronous=NORMAL (the scheduler writes on every
        card lifecycle event and the API reads on every request, so both
        paths benefit), commit on success, rollback on exception, always
        close (otherwise the handle stays open until garbage collection
        and triggers ``ResourceWarning: unclosed database``).

        ``self.journal_mode`` is the test-only override (default None =
        WAL, unchanged); see :meth:`__init__`.
        """
        return sqlite_conn.connection(self.board_path,
                                      journal_mode=self.journal_mode)

    def _migrate_board(self) -> None:
        """Bring the board database up to date via migrations."""
        conn = board_migrations.migrations.connect(
            self.board_path, journal_mode=self.journal_mode)
        try:
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def _seed_loop_config(self, loop_prompt: str = None) -> None:
        """Ensure the ``loop_config`` row exists, seeded from the prompt.

        The workspace DB must always have a prompt row once the board
        exists. The seed value is ``loop_prompt`` when given, otherwise
        the global ``loopPrompt`` setting (via ``paths`` when available,
        falling back to the module default). An existing row is never
        overwritten — except when it still holds the verbatim pre-goal-18
        default (``settings.LEGACY_LOOP_PROMPT``): such a row is not
        user-customised, so the seed replaces it with the current default.
        """
        if loop_prompt is None:
            loop_prompt = self._default_loop_prompt()
        loop_prompt = str(loop_prompt or "").strip()
        with self._board() as conn:
            row = conn.execute(
                "SELECT id, prompt FROM loop_config WHERE id = 1").fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO loop_config (id, prompt, updated) "
                    "VALUES (1, ?, ?)",
                    (loop_prompt, time.time()),
                )
            elif str(row[1] or "").strip() == self._legacy_loop_prompt().strip():
                conn.execute(
                    "UPDATE loop_config SET prompt = ?, updated = ? "
                    "WHERE id = 1",
                    (loop_prompt, time.time()),
                )

    @staticmethod
    def _legacy_loop_prompt() -> str:
        """The verbatim pre-goal-18 default prompt, or ``None``.

        ``None`` when the settings module is unreachable: without the
        legacy text no row can be recognised as un-customised, so the
        seed simply leaves every existing row alone.
        """
        try:
            try:
                import settings as loop_settings
            except ImportError:
                import ralphman.settings as loop_settings
            return str(loop_settings.LEGACY_LOOP_PROMPT).strip()
        except Exception:  # noqa: BLE001 - seeding must never fail
            return None

    @staticmethod
    def _default_loop_prompt() -> str:
        """The global ``loopPrompt`` setting, or the module default.

        Reads through ``paths`` (attribute access, so ``configure()`` is
        honoured); any failure falls back to the loop's default prompt
        text so the seed is never empty.
        """
        try:
            try:
                import paths
                return str(paths.get_settings_store().load()
                           .get("loopPrompt") or "").strip()
            except ImportError:
                import settings as loop_settings
                return str(loop_settings.default_settings()
                           .get("loopPrompt") or "").strip()
        except Exception:  # noqa: BLE001 - seeding must never fail
            try:
                from shared.prompts import DEFAULT_PROMPT
                return DEFAULT_PROMPT.strip()
            except Exception:  # noqa: BLE001
                return ""

    # -- card CRUD ----------------------------------------------------------

    def create_card(self, title: str, description: str = "",
                    column: str = "backlog", position: float = None,
                    workspace: str = None, instance: str = None,
                    feature_id: str = None) -> dict:
        """Create a new card, its per-goal database, and a history row.

        When ``position`` is None the card is appended to the end of the
        target column; otherwise it is inserted at the given position
        (midpoint between neighbours). The card's goal database is
        created eagerly and its path recorded in ``goal_db``. When
        ``feature_id`` is given the card is scoped to that feature (the
        feature must exist).
        """
        column = self._validate_column(column)
        title = (title or "").strip()
        if not title:
            raise ValueError("Card title must not be empty.")
        if feature_id is not None:
            self.get_feature(feature_id)  # existence check
        card_id = uuid.uuid4().hex
        now = time.time()
        if position is None:
            position = self._next_position(column)
        else:
            position = self._position_at(column, position)
        goal_db = goal_db_path(card_id, self.directory)
        with self._board() as conn:
            conn.execute(
                "INSERT INTO cards (id, title, description, column, position, "
                "workspace, instance, goal_db, feature_id, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (card_id, title, description or "", column, position,
                 workspace, instance, goal_db, feature_id, now, now),
            )
            self._record_history(conn, card_id, None, column, "create",
                                 exit_status=None, error=None, when=now)
            self._index_card(conn, {"id": card_id, "title": title,
                                   "description": description or "",
                                   "goal_db": goal_db})
        # Create and migrate the per-goal database eagerly so the file
        # exists right after card creation, as the goal_db path promises.
        self._migrate_goal_db(goal_db)
        return self.get_card(card_id)

    def get_card(self, card_id: str) -> dict:
        """Return the catalogue record for a card or raise CardNotFoundError."""
        with self._board() as conn:
            row = conn.execute(
                "SELECT %s FROM cards WHERE id = ?" % ", ".join(_CARD_FIELDS),
                (card_id,),
            ).fetchone()
        if row is None:
            raise CardNotFoundError("Card not found: %s" % card_id)
        return dict(row)

    def update_card(self, card_id: str, title: str = None,
                    description: str = None) -> dict:
        """Update a card's editable fields. Returns the updated record."""
        self.get_card(card_id)  # existence check
        sets = []
        params = []
        if title is not None:
            title = title.strip()
            if not title:
                raise ValueError("Card title must not be empty.")
            sets.append("title = ?")
            params.append(title)
        if description is not None:
            sets.append("description = ?")
            params.append(description)
        if sets:
            sets.append("updated = ?")
            params.append(time.time())
            params.append(card_id)
            with self._board() as conn:
                conn.execute("UPDATE cards SET %s WHERE id = ?"
                             % ", ".join(sets), params)
            # Keep the search index in step with the edited text.
            self.refresh_card_search(card_id)
        return self.get_card(card_id)

    def delete_card(self, card_id: str) -> None:
        """Delete a card and its goal database.

        ``card_history`` rows for the card are deliberately kept: the
        movement log is append-only and survives card deletion. The
        card's ``card_search`` index rows, its ``card_tags`` rows, its
        ``card_links`` rows (in either direction), and its
        ``card_comments`` rows are removed with it; orphan tag names
        may remain in ``tags``.
        """
        card = self.get_card(card_id)  # existence check
        with self._board() as conn:
            conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
            conn.execute("DELETE FROM card_tags WHERE card_id = ?",
                         (card_id,))
            conn.execute("DELETE FROM card_links WHERE from_id = ? "
                         "OR to_id = ?", (card_id, card_id))
            conn.execute("DELETE FROM card_comments WHERE card_id = ?",
                         (card_id,))
            self._unindex_card(conn, card_id)
        path = card.get("goal_db") or goal_db_path(card_id, self.directory)
        self._remove_file(path)

    # -- features -------------------------------------------------------------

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
        """Scope a card to a feature (or unscope it with ``None``).

        ``feature_id`` must name an existing feature (or be None to
        clear the scoping). Returns the updated card record.
        """
        self.get_card(card_id)  # existence check
        if feature_id is not None:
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

    # -- review pipeline storage (goal 13/14) ----------------------------------
    #
    # The pipeline tables (``pipeline_runs`` / ``pipeline_steps`` /
    # ``pipeline_events`` / ``goal_proposals``, board schema migration 11)
    # are written by the feature coordinator (goal 14): the run/step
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

    # -- movement and ordering ----------------------------------------------

    def move_card(self, card_id: str, column: str, position: float = None,
                  reason: str = "user", exit_status: str = None,
                  error: str = None) -> dict:
        """Move a card to ``column``, optionally at ``position``.

        When ``position`` is None the card is appended to the end of the
        target column; otherwise it is inserted at the given position
        (midpoint between neighbours). Every successful move appends a
        ``card_history`` row recording from/to column, reason, exit
        status, and error.
        """
        column = self._validate_column(column)
        if reason not in REASONS:
            raise ValueError("Invalid move reason: %r" % reason)
        card = self.get_card(card_id)
        now = time.time()
        if position is None:
            new_position = self._next_position(column)
        else:
            new_position = self._position_at(column, position)
        with self._board() as conn:
            conn.execute(
                "UPDATE cards SET column = ?, position = ?, updated = ? "
                "WHERE id = ?",
                (column, new_position, now, card_id),
            )
            self._record_history(conn, card_id, card["column"], column,
                                 reason, exit_status=exit_status,
                                 error=error, when=now)
        return self.get_card(card_id)

    def reorder(self, card_id: str, position: float) -> dict:
        """Set a card's position within its current column.

        Pure reordering within the same column does NOT write history:
        it is not a movement, just a re-sequencing of cards already in
        the same column.
        """
        self.get_card(card_id)  # existence check
        new_position = self._position_at(None, position)
        with self._board() as conn:
            conn.execute(
                "UPDATE cards SET position = ?, updated = ? WHERE id = ?",
                (new_position, time.time(), card_id),
            )
        return self.get_card(card_id)

    # -- history ------------------------------------------------------------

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

    # -- listing ------------------------------------------------------------

    def list_cards(self) -> list[dict]:
        """Return all cards, ordered by column (board order) then position."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM cards" % ", ".join(_CARD_FIELDS)
            ).fetchall()
        cards = [dict(row) for row in rows]
        order = {name: i for i, name in enumerate(COLUMNS)}
        cards.sort(key=lambda c: (order[c["column"]], c["position"], c["id"]))
        return cards

    def list_cards_by_column(self) -> dict:
        """Return cards grouped by column, each list ordered by position.

        Every allowed column is present (possibly empty), in board order.
        """
        grouped = {name: [] for name in COLUMNS}
        for card in self.list_cards():
            grouped[card["column"]].append(card)
        return grouped

    # -- tags ----------------------------------------------------------------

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

    # -- links ----------------------------------------------------------------

    def add_link(self, card_id: str, link_to: str, kind: str) -> list[dict]:
        """Add a directed link from ``card_id`` to ``link_to``.

        ``kind`` is one of ``depends_on``, ``related_to``, ``blocks``.
        Adding the same ``(from_id, to_id, kind)`` triple twice is a
        no-op (the UNIQUE constraint makes it idempotent). Self-links
        are refused for every kind; ``depends_on`` and ``blocks`` links
        that would create a cycle are refused with a ValueError naming
        the cycle. Returns the card's link list after the operation.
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
        if kind in ("depends_on", "blocks"):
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
        """Refuse a ``depends_on``/``blocks`` link that would close a cycle.

        The new link ``card_id -> link_to`` closes a cycle exactly when
        ``card_id`` is already reachable from ``link_to`` through
        existing ``depends_on``/``blocks`` links. ``related_to`` links
        are symmetric and exempt (never traversed here).
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT from_id, to_id FROM card_links WHERE kind IN "
                "('depends_on', 'blocks')").fetchall()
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

    # -- comments -------------------------------------------------------------

    def add_comment(self, card_id: str, author: str, text: str) -> dict:
        """Append one comment to a card; return the stored comment row.

        Comments are append-only: there is no update or delete of
        individual comments. ``author`` defaults to ``assistant`` when
        empty; ``text`` must not be empty.
        """
        self.get_card(card_id)  # existence check
        author = str(author or "").strip() or "assistant"
        text = str(text or "").strip()
        if not text:
            raise ValueError("Comment text must not be empty.")
        now = time.time()
        with self._board() as conn:
            cursor = conn.execute(
                "INSERT INTO card_comments (card_id, author, text, "
                "created) VALUES (?, ?, ?, ?)",
                (card_id, author, text, now))
            row = conn.execute(
                "SELECT id, card_id, author, text, created "
                "FROM card_comments WHERE id = ?",
                (cursor.lastrowid,)).fetchone()
            # Keep the search index in step with the new comment: the
            # joined comment row is replaced wholesale (comments are
            # append-only, so the row only ever grows).
            conn.execute(
                "DELETE FROM card_search WHERE card_id = ? "
                "AND source = 'comment'", (card_id,))
            self._index_comments(conn, card_id)
        return dict(row)

    def comments_for_card(self, card_id: str) -> list[dict]:
        """Return the card's comments, oldest first."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT id, card_id, author, text, created "
                "FROM card_comments WHERE card_id = ? ORDER BY id ASC",
                (card_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    # -- full-text search index (card_search FTS5) ---------------------------

    def rebuild_search_index(self) -> int:
        """Rebuild the whole ``card_search`` index; return the row count.

        Every card contributes one ``card`` row (title + description)
        and, when its goal database exists and holds a goal row, one
        ``goal`` row (goal title + body), plus one ``comment`` row when
        the card has comments; every feature contributes one ``feature``
        row (title + description) and one ``pipeline`` row when its
        pipeline holds step errors or proposals. The rebuild is a single
        transaction: delete all index rows, then re-insert from the
        catalogue, the features table, the per-card goal databases, and
        the pipeline tables.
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
                self._index_pipeline(conn, feature)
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
        from the current feature record and pipeline data. A no-op for
        an unknown feature id (the feature may have just been deleted).
        """
        try:
            feature = self.get_feature(feature_id)
        except FeatureNotFoundError:
            return
        with self._board() as conn:
            self._unindex_feature(conn, feature_id)
            self._index_feature(conn, feature)
            self._index_pipeline(conn, feature)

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
        goal = _read_goal_row(card.get("goal_db"))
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
    def _index_pipeline(conn: sqlite3.Connection, feature: dict) -> None:
        """Insert one feature's ``pipeline`` index row inside the transaction.

        The row joins the searchable text of the feature's pipeline:
        the ``error`` text of every ``pipeline_steps`` row of every run
        of the feature, plus the ``title``/``body`` of every
        ``goal_proposals`` row. The full ``pipeline_events`` transcript
        is deliberately excluded (high-volume machine noise — see the
        module docstring). A feature whose pipeline holds no errors and
        no proposals contributes no row.
        """
        feature_id = feature["id"]
        errors = conn.execute(
            "SELECT ps.error FROM pipeline_steps AS ps "
            "JOIN pipeline_runs AS pr ON pr.id = ps.run_id "
            "WHERE pr.feature_id = ? AND ps.error IS NOT NULL "
            "AND TRIM(ps.error) != '' ORDER BY ps.id ASC",
            (feature_id,)).fetchall()
        proposals = conn.execute(
            "SELECT title, body FROM goal_proposals "
            "WHERE feature_id = ? ORDER BY id ASC", (feature_id,)).fetchall()
        parts = [row[0] for row in errors]
        for title, body in proposals:
            parts.extend(part for part in (title, body)
                         if part and part.strip())
        text = " ".join(part for part in parts if part and part.strip())
        if text:
            conn.execute(
                "INSERT INTO card_search (card_id, source, text) "
                "VALUES (?, 'pipeline', ?)",
                (feature_id, text))

    @staticmethod
    def _unindex_feature(conn: sqlite3.Connection, feature_id: str) -> None:
        """Delete one feature's index rows inside the caller's transaction."""
        conn.execute(
            "DELETE FROM card_search WHERE card_id = ? "
            "AND source IN ('feature', 'pipeline')",
            (feature_id,))

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _validate_column(column: str) -> str:
        if column not in COLUMNS:
            raise ValueError(
                "Invalid column: %r (allowed: %s)"
                % (column, ", ".join(COLUMNS)))
        return column

    @staticmethod
    def _validate_feature_status(status: str) -> str:
        if status not in FEATURE_STATUSES:
            raise ValueError(
                "Invalid feature status: %r (allowed: %s)"
                % (status, ", ".join(FEATURE_STATUSES)))
        return status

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

    def _record_feature_history(self, conn: sqlite3.Connection,
                                feature_id: str, from_status, to_status: str,
                                reason: str, when: float = None):
        """Append one feature status row to card_history.

        Feature rows reuse the card-keyed ``card_history`` table with
        the feature id as ``card_id``: ``from_column``/``to_column``
        hold the feature status, ``reason`` is ``create`` or ``status``.
        The table is append-only and survives deletion by design.
        """
        conn.execute(
            "INSERT INTO card_history (card_id, from_column, to_column, "
            "reason, exit_status, error, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (feature_id, from_status, to_status, reason, None, None,
             when if when is not None else time.time()),
        )

    def _next_position(self, column: str) -> float:
        """Return a position after the last card in ``column``."""
        with self._board() as conn:
            row = conn.execute(
                "SELECT MAX(position) FROM cards WHERE column = ?",
                (column,),
            ).fetchone()
        return (row[0] or 0.0) + 1.0

    def _position_at(self, column, position: float) -> float:
        """Return the position for inserting at ``position``.

        When ``column`` is given, the position is the midpoint between
        the card currently at that position and its predecessor (or the
        column's last position when the slot is past the end). When
        ``column`` is None (reorder within the current column), the
        position is used as-is.
        """
        position = float(position)
        if column is None:
            return position
        with self._board() as conn:
            row = conn.execute(
                "SELECT position FROM cards WHERE column = ? AND position >= ? "
                "ORDER BY position ASC LIMIT 1",
                (column, position),
            ).fetchone()
        if row is None:
            return self._next_position(column)
        at = row[0]
        if at <= position:
            # No card sits exactly at the requested slot; append after it.
            return at + 1.0
        with self._board() as conn:
            prev = conn.execute(
                "SELECT position FROM cards WHERE column = ? AND position < ? "
                "ORDER BY position DESC LIMIT 1",
                (column, position),
            ).fetchone()
        if prev is None:
            return position / 2.0
        return (prev[0] + at) / 2.0

    def _record_history(self, conn: sqlite3.Connection, card_id: str,
                        from_column, to_column: str, reason: str,
                        exit_status=None, error=None, when: float = None):
        """Append one card_history row inside the caller's transaction."""
        conn.execute(
            "INSERT INTO card_history (card_id, from_column, to_column, "
            "reason, exit_status, error, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (card_id, from_column, to_column, reason, exit_status, error,
             when if when is not None else time.time()),
        )

    def _migrate_goal_db(self, path: str) -> None:
        """Bring a goal database up to date via migrations."""
        conn = board_migrations.migrations.connect(
            path, journal_mode=self.journal_mode)
        try:
            board_migrations.GOAL_SCHEMA.migrate(conn)
        finally:
            conn.close()

    @staticmethod
    def _remove_file(path: str, attempts: int = 20,
                     delay: float = 0.05) -> None:
        """Remove a file, retrying briefly while it is still locked.

        On Windows the OS may take a moment to release a file handle, so
        a single ``os.remove`` can fail with a spurious "used by another
        process" error. Retrying for a short while makes deletion robust
        without changing behaviour on other platforms.
        """
        last_error: OSError = None
        for attempt in range(attempts):
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except OSError as exc:
                last_error = exc
                time.sleep(delay)
        raise last_error
