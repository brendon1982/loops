"""Card endpoints for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith: card CRUD,
movement, stop, the paged event/iteration readers, and the card-event
poll-and-publish machinery feeding the ``card-<id>`` SSE channels.
"""

from __future__ import annotations

import logging
import queue
import sqlite3
import threading

import ralphman.events as event_bus_module
import ralphman.paths as paths
from ralphman.events_log import contract

from ._common import (
    CARD_CHANNEL_PREFIX,
    _card_channel,
    _publish_board,
    _publish_goal_transition,
    board_module,
    validate_card_id,
)
from .goal_db import (
    _read_goal_events,
    _read_goal_iterations,
    _read_goal_progress,
    _read_goal_text,
    _write_goal_text,
)

#: How often the card-event poller checks watched goal databases.
CARD_POLL_INTERVAL = 0.5

# -- card-event poller -------------------------------------------------------
#
# Design decision (documented per the goal): the ``card-<id>`` SSE channel
# is fed by **poll-and-publish from the server**, not by the engine.
# The v2 loop engine writes events straight into the goal database and
# stays free of any server dependency; a daemon thread in the server
# polls each watched goal DB for rows past a high-water mark and
# publishes them on the bus. The poller starts lazily on the first
# ``card-<id>`` subscription and stops when the last one unsubscribes.
#
# Future work (deliberately out of scope there):
# this DB polling could become a consumer of the durable queue
# instead — the engine would publish card events on a topic
# and the server would consume them. The poller works and the payoff
# is smallest, so it stays as-is for now.

_card_poll_lock = threading.Lock()
_card_poll_thread: threading.Thread | None = None
_card_poll_stop = threading.Event()
_card_watch: dict[str, float] = {}   # card_id -> last published seq

logger = logging.getLogger("ralphman.card-poller")


def _ensure_card_poller() -> None:
    """Start the card-event poller thread if it is not running."""
    global _card_poll_thread
    with _card_poll_lock:
        if _card_poll_thread is not None and _card_poll_thread.is_alive():
            return
        _card_poll_stop.clear()
        _card_poll_thread = threading.Thread(
            target=_card_poll_loop, name="ralphman-card-poller",
            daemon=True)
        _card_poll_thread.start()


def _stop_card_poller() -> None:
    """Signal the poller to stop (called when no card channels remain)."""
    _card_poll_stop.set()


def _card_poll_loop() -> None:
    """Poll watched goal DBs and publish new event rows on the bus.

    Crash policy: the per-card read keeps its existing
    swallow (a transient DB error must not wedge the poller), but a
    ``BaseException`` escaping the loop kills the thread after a
    critical record naming the subsystem — the death is visible
    instead of silent (the excepthook records it globally too).
    """
    try:
        while not _card_poll_stop.is_set():
            with _card_poll_lock:
                watched = list(_card_watch.items())
            for card_id, last_seq in watched:
                try:
                    events = _read_goal_events(card_id, after_seq=last_seq,
                                               limit=None)
                except (OSError, sqlite3.Error):
                    continue
                if not events:
                    continue
                new_seq = events[-1]["seq"]
                with _card_poll_lock:
                    current = _card_watch.get(card_id)
                    if current is not None and current < new_seq:
                        _card_watch[card_id] = new_seq
                for event in events:
                    event_bus_module.bus.publish(
                        _card_channel(card_id), "card_event", event)
            if _card_poll_stop.wait(CARD_POLL_INTERVAL):
                break
    except BaseException:
        logger.critical("card poller thread died", exc_info=True)
        raise


def _subscribe_card_channel(card_id: str) -> queue.Queue:
    """Subscribe to a card channel, starting the poller if needed."""
    q = event_bus_module.bus.subscribe(_card_channel(card_id))
    with _card_poll_lock:
        if card_id not in _card_watch:
            # Start from the current high-water mark: the client is
            # expected to fetch older events via the paged endpoint.
            try:
                events = _read_goal_events(card_id, after_seq=0, limit=None)
                _card_watch[card_id] = events[-1]["seq"] if events else 0
            except (OSError, sqlite3.Error):
                _card_watch[card_id] = 0
    _ensure_card_poller()
    return q


def _unsubscribe_card_channel(card_id: str, q: queue.Queue) -> None:
    """Unsubscribe from a card channel; stop the poller when idle."""
    event_bus_module.bus.unsubscribe(_card_channel(card_id), q)
    with _card_poll_lock:
        if not any(name.startswith(CARD_CHANNEL_PREFIX)
                   for name in event_bus_module.bus.channels()):
            _card_watch.clear()
            _stop_card_poller()


# -- card endpoints -----------------------------------------------------------

def board_snapshot() -> dict:
    """All cards grouped by column, each list ordered by position."""
    return paths.get_board_store().list_cards_by_column()


def create_board_card(title: str, description: str = "",
                      goal_text: str = "",
                      feature_id: str | None = None) -> dict:
    """Create a backlog card, its goal DB, and its goal text row.

    ``goal_text`` is the goal body alone: it is stored
    verbatim in the goal table's ``body`` column, while the goal row's
    ``title`` follows the card's title. ``feature_id`` is required:
    the card is always scoped to that feature (the store raises
    FeatureNotFoundError -> 404 for an unknown id, ValueError -> 400
    for a missing one).
    """
    title = (title or "").strip()
    if not title:
        raise ValueError("Card title must not be empty.")
    store = paths.get_board_store()
    card = store.create_card(title, description=description or "",
                             feature_id=feature_id)
    _write_goal_text(card["goal_db"], title, goal_text or "",
                     card_id=card["id"])
    # The card_created event is published by the store itself
    # (BoardStore.create_card) — the HTTP layer must not publish it
    # again or every create would emit two events.
    return card


def get_board_card(card_id: str) -> dict:
    """Card metadata plus its goal text and progress record."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    goal_db = board_module.resolve_goal_db(
        card.get("goal_db"), card_id) or board_module.goal_db_path(card_id)
    card["goal"] = _read_goal_text(goal_db)
    card["progress"] = _read_goal_progress(goal_db)
    return card


def update_board_card(card_id: str, title: str | None = None,
                      description: str | None = None,
                      goal_text: str | None = None) -> dict:
    """Edit a card. Only backlog cards are editable (409 otherwise).

    ``goal_text`` is the goal body alone: it is stored
    verbatim in the goal row's ``body`` column; the goal row's title
    follows the card's (possibly just edited) title.
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)
    if card["column"] != "backlog":
        raise ValueError("Only backlog cards can be edited.")
    if title is not None or description is not None:
        card = store.update_card(card_id, title=title,
                                 description=description)
    if goal_text is not None:
        # The goal row's title follows the card's (possibly just edited)
        # title; the goal text is the body, stored verbatim.
        goal_db = board_module.resolve_goal_db(
            card.get("goal_db"), card_id) or board_module.goal_db_path(card_id)
        _write_goal_text(goal_db, card["title"], goal_text,
                         card_id=card_id)
        card["goal"] = _read_goal_text(goal_db)
    _publish_board("card_updated", contract.make_card_event(
        "card_updated", card))
    return card


def delete_board_card(card_id: str) -> None:
    """Delete a card and its goal DB.

    Deleting a card whose loop is running is refused (409): the goal
    DB must not vanish under the running loop. The guard message is
    shared with the ``goal_delete`` chat tool through
    ``tools/feature_board/goal_stop_support.py``; the scheduler boundary is
    ``paths.scheduler`` (the same slot the stop endpoint reads).
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)
    from tools.feature_board.goal_stop_support import check_delete_guards
    error = check_delete_guards(card, paths.scheduler)
    if error:
        raise ValueError(error)
    store.delete_card(card_id)
    _publish_board("card_deleted", contract.make_card_id_event(
        "card_deleted", card_id))
    # Internal topic: the watch machinery's hook
    # path for goal transitions (the dispatcher re-reads the state;
    # a deleted card expires its pending subscriptions).
    _publish_goal_transition(card_id)


def move_board_card(card_id: str, column: str | None = None,
                    position: float | None = None) -> dict:
    """Move a card to another column and/or position.

    Every move through this endpoint is recorded with reason
    ``"agent"``: the endpoint is the path agent tool calls take
    (``goal_move``), so the history names the agent, not a human.
    ``"user"`` is reserved for genuinely human-originated moves
    made directly through the store.

    Validation: unknown card -> 404 (CardNotFoundError); invalid column
    -> 400 (ValueError from the store); moving a wip card manually is
    refused -> 409 (only the scheduler moves cards in/out of wip).
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)
    if card["column"] == "wip":
        raise ValueError("A wip card cannot be moved manually; "
                         "only the scheduler moves cards in/out of wip.")
    if column is None:
        column = card["column"]
    if position is None:
        card = store.move_card(card_id, column, reason="agent")
    else:
        position = float(position)
        if column == card["column"]:
            # Pure reordering within the same column: no history row.
            card = store.reorder(card_id, position)
        else:
            card = store.move_card(card_id, column, position=position,
                                   reason="agent")
    _publish_board("card_moved", contract.make_card_moved(card))
    # Internal topic: the watch machinery's hook
    # path for goal transitions (the dispatcher re-reads the column
    # from the DB — the payload is only a hint).
    _publish_goal_transition(card["id"])
    return card


def stop_board_card(card_id: str) -> tuple[bool, str]:
    """Stop the running loop for a wip card (the scheduler keeps running).

    The guard sequence and messages are shared with the ``goal_stop``
    chat tool through ``tools/feature_board/goal_stop_support.py`` so both surfaces
    stay in sync; this endpoint adds the HTTP concerns (id validation,
    the board-bus publish).
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    from tools.feature_board.goal_stop_support import stop_goal_loop
    ok, message = stop_goal_loop(store, card_id, paths.scheduler)
    if not ok:
        return False, message
    _publish_board("card_stop_requested", contract.make_card_id_event(
        "card_stop_requested", card_id))
    return True, "Loop stop requested."


def force_progress_board_card(card_id: str) -> tuple[bool, str]:
    """Ask the running loop to produce its progress report early.

    The guard wording is shared with the stop endpoint through
    ``tools/feature_board/goal_stop_support.py`` (same refusals, same phrasing); only
    the effect differs: the loop is *not* cancelled. It observes the
    signal at its next step boundary, runs the dedicated end-of-
    iteration progress phase, and finishes that iteration. In-flight
    tool subprocesses are never killed.

    Unlike stop there is no chat-tool twin, so the guards live here.
    An unknown card raises ``CardNotFoundError`` (the route maps it to
    404); a card that is not the running one gets 409 with the message.
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    from tools.feature_board.goal_stop_support import (MSG_NO_LOOP_FOR_CARD,
                                         MSG_NO_LOOP_RUNNING,
                                         MSG_SCHEDULER_NOT_RUNNING)
    scheduler = paths.scheduler
    if card["column"] != "wip":
        return False, "Only wip cards can be force-progressed."
    if scheduler is None or not scheduler.is_running:
        return False, MSG_SCHEDULER_NOT_RUNNING
    if scheduler.current_card_id != card["id"]:
        return False, MSG_NO_LOOP_FOR_CARD
    if not scheduler.force_progress_current():
        return False, MSG_NO_LOOP_RUNNING
    _publish_board("card_force_progress_requested",
                   contract.make_card_id_event(
                       "card_force_progress_requested", card_id))
    return True, "Forced progress requested."


def card_events(card_id: str, after_seq: int = 0, limit: int = 200) -> dict:
    """Paged event stream from the card's goal DB, oldest first."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # existence validation
    events = _read_goal_events(card_id, after_seq=after_seq, limit=limit)
    last_seq = events[-1]["seq"] if events else after_seq
    return {"cardId": card_id, "afterSeq": after_seq,
            "lastSeq": last_seq, "events": events}


def card_iterations(card_id: str) -> list[dict]:
    """The goal DB's ``iterations`` rows, grouped by run, oldest first.

    Each group is ``{run_id, first_event, iterations}`` (see
    :func:`_read_goal_iterations`); each iteration row is
    ``{number, status, started, finished, steps, tokens}``. ``tokens``
    is the iteration's summed token usage (prompt + completion across
    every model call), recorded by the loop engine; it is NULL when no
    model call in the iteration reported usage.
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    goal_db = board_module.resolve_goal_db(
        card.get("goal_db"), card_id) or board_module.goal_db_path(card_id)
    return _read_goal_iterations(goal_db)


def card_history(card_id: str) -> list[dict]:
    """Full movement history for one card, oldest first."""
    validate_card_id(card_id)
    paths.get_board_store()  # existence of the store; history survives deletion
    return paths.get_board_store().card_history(card_id)
