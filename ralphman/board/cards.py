#!/usr/bin/env python3
"""Card CRUD, movement, listing, and loop-config seeding for BoardStore."""

from __future__ import annotations

import logging
import os
import time
import uuid

from ._common import (
    COLUMNS,
    REASONS,
    _CARD_FIELDS,
    CardNotFoundError,
    goal_db_path,
    publish_created,
    resolve_goal_db,
)


logger = logging.getLogger("ralphman.board")

#: Reasons that may move a card while it is in ``wip``. Only the
#: scheduler's own lifecycle transitions (and startup recovery / stop)
#: may touch a wip card; every other reason is a manual move and is
#: refused.
_SCHEDULER_REASONS = ("scheduler", "recovery", "stop")


class CardsMixin:
    """Card CRUD, movement/ordering, listing, and loop-config seeding."""

    def _seed_loop_config(self, loop_prompt: str = None) -> None:
        """Ensure the ``loop_config`` row exists, seeded from the prompt.

        The workspace DB must always have a prompt row once the board
        exists. The seed value is ``loop_prompt`` when given, otherwise
        the global ``loopPrompt`` setting (via ``paths`` when available,
        falling back to the module default). An existing row is never
        overwritten — except when it still holds a known-stale default
        verbatim (any text in ``settings.STALE_LOOP_PROMPTS``): such a
        row is not user-customised, so the seed replaces it with the
        current default.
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
            elif str(row[1] or "").strip() in self._stale_loop_prompts():
                conn.execute(
                    "UPDATE loop_config SET prompt = ?, updated = ? "
                    "WHERE id = 1",
                    (loop_prompt, time.time()),
                )


    @staticmethod
    def _stale_loop_prompts() -> frozenset:
        """The set of known-stale default prompts (stripped), or empty.

        A ``loop_config`` row whose text matches one of these verbatim
        is a stale default, not user prose, so the seed replaces it.
        An empty set when the settings module is unreachable: without
        the stale texts no row can be recognised as un-customised, so
        the seed simply leaves every existing row alone.
        """
        try:
            try:
                import settings as loop_settings
            except ImportError:
                import ralphman.settings as loop_settings
            return frozenset(
                str(text).strip()
                for text in loop_settings.STALE_LOOP_PROMPTS
            )
        except Exception:  # noqa: BLE001 - seeding must never fail
            # The fallback stays, but log at debug so the
            # skipped stale check is findable.
            logger.debug("board seed: stale loop prompts unavailable",
                         exc_info=True)
            return frozenset()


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
            # The fallback chain stays, but each hop logs at
            # debug so a broken settings path is findable.
            logger.debug("board seed: loopPrompt setting unavailable",
                         exc_info=True)
            try:
                from shared.prompts import DEFAULT_PROMPT
                return DEFAULT_PROMPT.strip()
            except Exception:  # noqa: BLE001
                logger.debug("board seed: default prompt module "
                             "unavailable", exc_info=True)
                return ""

    # -- card CRUD ----------------------------------------------------------

    def create_card(self, title: str, description: str = "",
                    column: str = "backlog", position: float = None,
                    workspace: str = None, instance: str = None,
                    feature_id: str = None, *,
                    chat_id: str = None) -> dict:
        """Create a new card, its per-goal database, and a history row.

        When ``position`` is None the card is appended to the end of the
        target column; otherwise it is inserted at the given position
        (midpoint between neighbours). The card's goal database is
        created eagerly and its path recorded in ``goal_db``.

        Every card is scoped to a feature: ``feature_id`` is required
        and must name an existing feature. A missing or blank
        ``feature_id`` raises ``ValueError``; an unknown id raises
        ``FeatureNotFoundError``.

        After the card row is committed, the durable ``card_created``
        event is published on the board channel (the store is the
        single publisher of card-creation events); ``chatId`` is added
        to the payload when ``chat_id`` is given.
        """
        column = self._validate_column(column)
        title = (title or "").strip()
        if not title:
            raise ValueError("Card title must not be empty.")
        if feature_id is None or not str(feature_id).strip():
            raise ValueError("A goal must have a feature parent; "
                             "pass feature_id.")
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
        card = self.get_card(card_id)
        publish_created("card_created", {"card": card}, chat_id=chat_id)
        return card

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
        # The stored hint may be stale (data dir relocated); resolve it
        # before deleting so the canonical location is removed too.
        path = resolve_goal_db(card.get("goal_db"), card_id)
        if path and os.path.isfile(path):
            self._remove_file(path)

    # -- movement and ordering ----------------------------------------------

    def move_card(self, card_id: str, column: str, position: float = None,
                  reason: str = "user", exit_status: str = None,
                  error: str = None,
                  flag_feature_attention: str = None) -> dict:
        """Move a card to ``column``, optionally at ``position``.

        When ``position`` is None the card is appended to the end of the
        target column; otherwise it is inserted at the given position
        (midpoint between neighbours). Every successful move appends a
        ``card_history`` row recording from/to column, reason, exit
        status, and error.

        A card currently in ``wip`` may only be moved by the
        scheduler's own lifecycle transitions (reason ``scheduler``,
        ``recovery``, or ``stop``); any other reason is a manual move
        and raises ``ValueError``. The card must be stopped first
        (``goal_stop``) before it can be moved manually.

        ``flag_feature_attention`` (a feature id) makes the move
        atomic with the halt: the feature's ``needs_attention`` flag
        is set in the same transaction as the card move. Without it,
        "card failed but flag unset" is observable between the move
        and a separate hook write, and a user move can interleave
        with the pending flag write. When the flag actually flips
        0 -> 1, a feature history row (reason ``attention_set``) is
        written in the same transaction; when the flag was already
        set, no row is written.
        """
        column = self._validate_column(column)
        if reason not in REASONS:
            raise ValueError("Invalid move reason: %r" % reason)
        card = self.get_card(card_id)
        if card["column"] == "wip" and reason not in _SCHEDULER_REASONS:
            raise ValueError("A wip card cannot be moved manually; "
                             "only the scheduler moves cards in/out of "
                             "wip. Stop the goal first (goal_stop) "
                             "before moving it.")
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
            if flag_feature_attention is not None:
                # Only record the flip: reading the flag inside the
                # transaction keeps the history row consistent with
                # the value just written.
                before_flag = conn.execute(
                    "SELECT needs_attention FROM features WHERE id = ?",
                    (flag_feature_attention,),
                ).fetchone()
                if before_flag is not None and not before_flag[0]:
                    conn.execute(
                        "UPDATE features SET needs_attention = 1, "
                        "updated = ? WHERE id = ?",
                        (now, flag_feature_attention),
                    )
                    status = self._feature_status(flag_feature_attention)
                    self._record_feature_history(
                        conn, flag_feature_attention, status, status,
                        "attention_set", when=now)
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

    def todo_pick_snapshot(self) -> dict:
        """Return the scheduler's pick inputs from ONE consistent read.

        The pick path (todo column, dependency gating, feature
        eligibility, feature ordering) used to read each input on a
        separate connection; under concurrent writes the reads can
        observe mixed instants, so a pick can pair a card with a stale
        feature position or miss a card that just became eligible.
        This method reads everything the pick needs in a single
        connection and a single read pass:

        ``{"cards": [...], "blocked_ids": set(), "queue_blocked": bool}``

        * ``cards`` — the todo cards (full card fields) each carrying
          ``feature_position``, ``feature_status``, and
          ``feature_needs_attention``. Every card carries a
          ``feature_id`` (the store requires a feature parent), so the
          LEFT JOIN normally always matches; the join stays LEFT and
          the fields may read None only if a feature row vanished
          underneath a todo card — not reachable through the sanctioned
          paths (a deleted feature's kept cards are done cards, never
          todo), but the snapshot read must not crash if the invariant
          is ever violated externally.
        * ``blocked_ids`` — todo cards whose ``depends_on`` links are
          not all in ``done`` (same rule as :meth:`blocked_cards`).
        * ``queue_blocked`` — True when any feature is in
          ``attention`` or has ``needs_attention`` set:
          the whole queue is halted regardless of the individual
          cards.
        """
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s, f.position AS feature_position, "
                "f.status AS feature_status, "
                "f.needs_attention AS feature_needs_attention "
                "FROM cards AS c LEFT JOIN features AS f "
                "ON f.id = c.feature_id "
                "WHERE c.column = 'todo' "
                "ORDER BY c.position ASC, c.id ASC"
                % ", ".join("c." + name for name in _CARD_FIELDS),
            ).fetchall()
            link_rows = conn.execute(
                "SELECT cl.from_id FROM card_links AS cl "
                "LEFT JOIN cards AS dep ON dep.id = cl.to_id "
                "WHERE cl.kind = 'depends_on' AND cl.from_id IN (%s) "
                "AND (dep.id IS NULL OR dep.column != 'done')"
                % ",".join("?" for _ in rows),
                tuple(row["id"] for row in rows),
            ).fetchall()
            blocker = conn.execute(
                "SELECT 1 FROM features WHERE status = "
                "'attention' OR needs_attention = 1 "
                "LIMIT 1").fetchone()
        cards = []
        for row in rows:
            card = {name: row[name] for name in _CARD_FIELDS}
            card["feature_position"] = row["feature_position"]
            card["feature_status"] = row["feature_status"]
            card["feature_needs_attention"] = row["feature_needs_attention"]
            cards.append(card)
        return {
            "cards": cards,
            "blocked_ids": {row["from_id"] for row in link_rows},
            "queue_blocked": blocker is not None,
        }
