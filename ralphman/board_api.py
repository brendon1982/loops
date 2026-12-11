"""Board API helpers (goal 04).

Section extracted from ``server.py`` (goal 11 refactor): card CRUD
wrappers, movement, history, the card-event poller, and the goal-DB
text/event readers. Path/store access goes through ``paths``; board
events are published on the shared event bus.
"""

from __future__ import annotations

import json
import os
import queue
import re
import sqlite3
import threading
import time
from urllib.parse import unquote

import events as event_bus_module
import events_log
import paths

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

# ``board`` may already be imported under its plain name (the server runs
# with ralphman/ itself on sys.path); prefer that module object so the
# exception classes raised by the store are the ones caught here.
if board_module is not globals().get("board"):
    try:
        import board as _plain_board
        if _plain_board is not board_module:
            board_module = _plain_board
    except ImportError:
        pass

#: Card ids are uuid4 hex (see board.create_card); anything else is a 404.
_CARD_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: Feature ids are uuid4 hex too (see board.create_feature).
_FEATURE_ID_RE = _CARD_ID_RE

#: SSE channel names: the board channel, per-card channels, and the
#: per-feature pipeline channel (goal 16).
BOARD_CHANNEL = "board"
CARD_CHANNEL_PREFIX = "card-"
FEATURE_CHANNEL_PREFIX = "feature-"

#: How often the card-event poller checks watched goal databases.
CARD_POLL_INTERVAL = 0.5


def validate_card_id(card_id: str) -> str:
    """Validate a card id; raises ValueError (mapped to 404) if invalid."""
    card_id = (card_id or "").strip()
    if not _CARD_ID_RE.match(card_id):
        raise ValueError("Card not found: %s" % card_id)
    return card_id


def validate_feature_id(feature_id: str) -> str:
    """Validate a feature id; raises ValueError (mapped to 404) if invalid."""
    feature_id = (feature_id or "").strip()
    if not _FEATURE_ID_RE.match(feature_id):
        raise ValueError("Feature not found: %s" % feature_id)
    return feature_id


def _publish_board(event_type: str, payload: dict) -> None:
    """Publish one event on the board-scoped SSE channel.

    Durable (goal 27): the event is also written to the ``events_log``
    table in the board database (one step: row committed, then bus
    fan-out), so the watch machinery can consume it at-least-once.
    """
    events_log.publish(BOARD_CHANNEL, event_type, payload)


def _card_channel(card_id: str) -> str:
    return CARD_CHANNEL_PREFIX + card_id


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
# Future work (noted during goal 34, deliberately out of scope there):
# this DB polling could become a consumer of the durable queue
# (goal 27) instead — the engine would publish card events on a topic
# and the server would consume them. The poller works and the payoff
# is smallest, so it stays as-is for now.

_card_poll_lock = threading.Lock()
_card_poll_thread: threading.Thread | None = None
_card_poll_stop = threading.Event()
_card_watch: dict[str, float] = {}   # card_id -> last published seq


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
    """Poll watched goal DBs and publish new event rows on the bus."""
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


# -- board endpoints ---------------------------------------------------------

def board_snapshot() -> dict:
    """All cards grouped by column, each list ordered by position."""
    return paths.get_board_store().list_cards_by_column()


def create_board_card(title: str, description: str = "",
                      goal_text: str = "", feature_id: str = None) -> dict:
    """Create a backlog card, its goal DB, and its goal text row.

    The goal text is split into the goal table's title/body/prompt
    columns: the first line becomes ``title``, the rest ``body``. When
    ``feature_id`` is given the card is scoped to that feature (the
    feature must exist; the store raises FeatureNotFoundError -> 404).
    """
    title = (title or "").strip()
    if not title:
        raise ValueError("Card title must not be empty.")
    store = paths.get_board_store()
    card = store.create_card(title, description=description or "",
                             feature_id=feature_id)
    _write_goal_text(card["goal_db"], title, goal_text or "",
                     card_id=card["id"])
    _publish_board("card_created", {"card": card})
    return card


def get_board_card(card_id: str) -> dict:
    """Card metadata plus its goal text and progress record."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    card["goal"] = _read_goal_text(card["goal_db"])
    card["progress"] = _read_goal_progress(card["goal_db"])
    return card


def update_board_card(card_id: str, title: str = None,
                      description: str = None,
                      goal_text: str = None) -> dict:
    """Edit a card. Only backlog cards are editable (409 otherwise)."""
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
        # title; the goal text supplies the body.
        _write_goal_text(card["goal_db"], card["title"], goal_text,
                         card_id=card_id)
        card["goal"] = _read_goal_text(card["goal_db"])
    _publish_board("card_updated", {"card": card})
    return card


def delete_board_card(card_id: str) -> None:
    """Delete a card and its goal DB. Wip cards are refused (409)."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)
    if card["column"] == "wip":
        raise ValueError("Cannot delete a card while it is in wip.")
    store.delete_card(card_id)
    _publish_board("card_deleted", {"cardId": card_id})
    # Internal topic (goal 27 taxonomy): the watch machinery's hook
    # path for goal transitions (the dispatcher re-reads the state;
    # a deleted card expires its pending subscriptions).
    _publish_goal_transition(card_id)


def move_board_card(card_id: str, column: str = None,
                    position: float = None) -> dict:
    """Move a card to another column and/or position.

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
        card = store.move_card(card_id, column, reason="user")
    else:
        position = float(position)
        if column == card["column"]:
            # Pure reordering within the same column: no history row.
            card = store.reorder(card_id, position)
        else:
            card = store.move_card(card_id, column, position=position,
                                   reason="user")
    _publish_board("card_moved", {"card": card})
    # Internal topic (goal 27 taxonomy): the watch machinery's hook
    # path for goal transitions (the dispatcher re-reads the column
    # from the DB — the payload is only a hint).
    _publish_goal_transition(card["id"])
    return card


def _publish_goal_transition(card_id: str) -> None:
    """Publish the durable ``goal.transition`` topic for one card.

    Best-effort: the watch dispatcher's sweep backstop (goal 29)
    re-evaluates pending subscriptions periodically, so a failed
    publish never loses a notification — the hook path is just faster.
    """
    try:
        events_log.publish_transition(
            events_log.GOAL_TRANSITION_TOPIC, {"cardId": card_id})
    except Exception:  # noqa: BLE001 - publishing is best-effort
        pass


def _publish_feature_transition(feature_id: str) -> None:
    """Publish the durable ``feature.transition`` topic for one feature.

    Same best-effort contract as :func:`_publish_goal_transition`.
    """
    try:
        events_log.publish_transition(
            events_log.FEATURE_TRANSITION_TOPIC, {"featureId": feature_id})
    except Exception:  # noqa: BLE001 - publishing is best-effort
        pass


def stop_board_card(card_id: str) -> tuple[bool, str]:
    """Stop the running loop for a wip card (the scheduler keeps running)."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)
    if card["column"] != "wip":
        return False, "Only wip cards can be stopped."
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if sched.current_card_id != card_id:
        return False, "No loop is running for this card."
    if not sched.stop_current():
        return False, "No loop is running."
    _publish_board("card_stop_requested", {"cardId": card_id})
    return True, "Loop stop requested."


def card_events(card_id: str, after_seq: int = 0, limit: int = 200) -> dict:
    """Paged event stream from the card's goal DB, oldest first."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)
    events = _read_goal_events(card_id, after_seq=after_seq, limit=limit)
    last_seq = events[-1]["seq"] if events else after_seq
    return {"cardId": card_id, "afterSeq": after_seq,
            "lastSeq": last_seq, "events": events}


def pipeline_step_events(run_id: int, step_id: int, after_seq: int = 0,
                         limit: int = 200) -> dict:
    """One pipeline step's event transcript, paged (same shape as goal events).

    The rows live in board.db's ``pipeline_events`` table (goal 13);
    ``seq`` is the table's global autoincrement key, so paging by
    ``after_seq`` works exactly like the goal-DB event endpoint. A
    missing run or step is a 404 (ValueError -> 404 in the router).
    """
    store = paths.get_board_store()
    run = store.get_pipeline_run(int(run_id))
    if run is None:
        raise ValueError("Pipeline run not found: %s" % run_id)
    steps = store.list_pipeline_steps(int(run_id))
    if not any(step["id"] == int(step_id) for step in steps):
        raise ValueError("Pipeline step not found: %s" % step_id)
    conn = sqlite_conn.connect(paths.BOARD_DB_FILE, mode="reader")
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM pipeline_events WHERE step_id = ? AND seq > ? "
                "ORDER BY seq",
                (int(step_id), after_seq)).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM pipeline_events WHERE step_id = ? AND seq > ? "
                "ORDER BY seq LIMIT ?",
                (int(step_id), after_seq, limit)).fetchall()
    finally:
        conn.close()
    events = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except ValueError:
            payload = {"raw": row["payload"]}
        events.append({
            "seq": row["seq"],
            "iteration": row["iteration"],
            "kind": row["kind"],
            "step": row["step"],
            "payload": payload,
            "created": row["created"],
        })
    last_seq = events[-1]["seq"] if events else after_seq
    return {"runId": int(run_id), "stepId": int(step_id),
            "afterSeq": after_seq, "lastSeq": last_seq, "events": events}


def card_iterations(card_id: str) -> list[dict]:
    """The goal DB's ``iterations`` rows, oldest first.

    Each row is ``{number, status, started, finished, steps, tokens}``.
    ``tokens`` is the iteration's summed token usage (prompt +
    completion across every model call), recorded by the loop engine;
    it is NULL when no model call in the iteration reported usage.
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    return _read_goal_iterations(card.get("goal_db"))


def card_tags(card_id: str) -> list[str]:
    """The card's tag names, alphabetically (empty when none)."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    return store.tags_for_card(card_id)


def card_links(card_id: str) -> list[dict]:
    """The card's links, oldest first, with the other card resolved.

    Each entry is the store's link row (``{id, from_id, to_id, kind,
    created, direction}``) plus a ``card`` field naming the *other*
    card: ``{id, title, column}`` when that card still exists, or the
    bare id string when it has been deleted (the link rows outlive
    cards).
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    links = store.links_for_card(card_id)
    for entry in links:
        other_id = entry["to_id"] if entry["direction"] == "out" \
            else entry["from_id"]
        try:
            other = store.get_card(other_id)
            entry["card"] = {"id": other["id"], "title": other["title"],
                             "column": other["column"]}
        except board_module.CardNotFoundError:
            entry["card"] = other_id
    return links


def card_comments(card_id: str) -> list[dict]:
    """The card's comments, oldest first."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    return store.comments_for_card(card_id)


def update_card_tags(card_id: str, add=None, remove=None) -> dict:
    """Add and/or remove tags on a card; return the full tag list.

    ``add`` and ``remove`` are lists of tag names (either or both may
    be given; at least one is required -> 400 otherwise). Names are
    normalised (trimmed, lowercased) by the store, which is kept as the
    single source of tag semantics. The result carries the card id and
    the card's full tag list after the operation.
    """
    validate_card_id(card_id)
    if add is None and remove is None:
        raise ValueError("At least one of 'add' or 'remove' is required.")
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    if add is not None:
        tags = store.add_tags(card_id, add)
    if remove is not None:
        tags = store.remove_tags(card_id, remove)
    _publish_board("card_tags_updated",
                   {"cardId": card_id, "tags": tags})
    return {"cardId": card_id, "tags": tags}


def add_card_comment(card_id: str, text: str, author: str = None) -> dict:
    """Append one comment to a card; return the created comment row.

    ``text`` is required and must be non-empty after trimming (400
    otherwise). ``author`` defaults to ``"user"`` for UI-originated
    comments (the chat-bot tools keep their own default). Comments are
    append-only: there is no update or delete endpoint.
    """
    validate_card_id(card_id)
    text = (text or "").strip()
    if not text:
        raise ValueError("Comment text must not be empty.")
    author = (author or "").strip() or "user"
    store = paths.get_board_store()
    comment = store.add_comment(card_id, author, text)
    _publish_board("card_comment_added",
                   {"cardId": card_id, "comment": comment})
    return comment


def card_history(card_id: str) -> list[dict]:
    """Full movement history for one card, oldest first."""
    validate_card_id(card_id)
    paths.get_board_store()  # existence of the store; history survives deletion
    return paths.get_board_store().card_history(card_id)


# -- feature endpoints (goal 11) ----------------------------------------------
#
# Features mirror the card endpoints: CRUD + move + stop + history, with
# SSE publishes on the shared ``board`` channel (``feature_created``,
# ``feature_updated``, ``feature_moved``, ``feature_deleted``,
# ``feature_stop_requested``) so the board view re-renders live.

def _feature_cards_payload(store, feature_id: str) -> list[dict]:
    """The feature's cards as {id, title, column} dicts, board order."""
    return [
        {"id": card["id"], "title": card["title"], "column": card["column"]}
        for card in store.cards_for_feature(feature_id)
    ]


def _feature_pipeline_payload(store, feature_id: str) -> dict:
    """The feature's pipeline runs and proposals (board view, goal 15).

    Read-only summary data for the feature dialog: runs (round, status,
    timestamps, outcome) and proposals (title, status, materialized card
    id). The rich per-step rendering (goal 16) reads the dedicated
    ``/pipeline`` endpoint; this summary stays cheap so the board list
    does not pay for step data.
    """
    runs = [
        {"id": run["id"], "round": run["round"], "status": run["status"],
         "started": run["started"], "finished": run["finished"],
         "outcome": run["outcome"]}
        for run in store.list_pipeline_runs(feature_id)
    ]
    proposals = [
        {"id": proposal["id"], "run_id": proposal["run_id"],
         "title": proposal["title"], "status": proposal["status"],
         "materialized_card_id": proposal["materialized_card_id"]}
        for proposal in store.list_proposals(feature_id)
    ]
    return {"runs": runs, "proposals": proposals}


# -- pipeline endpoints (goal 16) ----------------------------------------------
#
# Read-only views over the pipeline storage (goal 13): the feature's
# runs with their steps and proposals, and one step's event transcript.
# Live updates ride the ``feature-<id>`` SSE channel (see
# ``_publish_pipeline`` and the coordinator's publish hooks).


def _feature_channel(feature_id: str) -> str:
    return FEATURE_CHANNEL_PREFIX + feature_id


def _publish_pipeline(feature_id: str, event_type: str, payload: dict) -> None:
    """Publish one pipeline event on the feature's SSE channel.

    The board channel also gets the event (wrapped as ``{type, data}``,
    the ``scheduler_status`` convention) so the board view reconciles
    without a second subscription.
    """
    events_log.publish(_feature_channel(feature_id), event_type, payload)
    _publish_board(event_type, {"type": event_type, "data": payload})
    if event_type == "pipeline_run_finished":
        # Internal topic (goal 27 taxonomy): "any pipeline finished",
        # so the watch machinery need not know feature ids.
        events_log.publish_transition(
            events_log.PIPELINE_FINISHED_TOPIC,
            {"featureId": feature_id, "data": payload})


def _pipeline_step_payload(store, step: dict) -> dict:
    """One ``pipeline_steps`` row as the API's step shape.

    ``tokens`` is the step's agent run's summed token usage (prompt +
    completion across every model call), or ``None`` when the endpoint
    reported no usage (goal 65). It is never an iteration count.
    """
    return {
        "id": step["id"],
        "name": step["name"],
        "status": step["status"],
        "started": step["started"],
        "finished": step["finished"],
        "tokens": step["tokens"],
        "steps": step["steps"],
        "error": step["error"],
    }


def _pipeline_proposal_payload(proposal: dict) -> dict:
    """One ``goal_proposals`` row as the API's proposal shape."""
    return {
        "id": proposal["id"],
        "run_id": proposal["run_id"],
        "title": proposal["title"],
        "body": proposal["body"],
        "rationale": proposal["rationale"],
        "status": proposal["status"],
        "created": proposal["created"],
        "materialized_card_id": proposal["materialized_card_id"],
    }


def feature_pipeline(feature_id: str) -> dict:
    """The feature's pipeline: runs (newest first) with steps + proposals.

    Each run carries its steps in execution order (name, status,
    timestamps, tokens, steps, error) and the proposals recorded for
    that run (title, body, rationale, status, materialized card id).
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    store.get_feature(feature_id)  # FeatureNotFoundError -> 404
    proposals = store.list_proposals(feature_id=feature_id)
    runs = []
    for run in reversed(store.list_pipeline_runs(feature_id)):
        entry = {
            "id": run["id"],
            "round": run["round"],
            "status": run["status"],
            "started": run["started"],
            "finished": run["finished"],
            "outcome": run["outcome"],
            "steps": [_pipeline_step_payload(store, step)
                      for step in store.list_pipeline_steps(run["id"])],
            "proposals": [_pipeline_proposal_payload(proposal)
                          for proposal in proposals
                          if proposal["run_id"] == run["id"]],
        }
        runs.append(entry)
    return {"featureId": feature_id, "runs": runs}


def list_features() -> list[dict]:
    """All features with status, position, needs_attention, and their cards.

    Each entry also carries a ``pipeline`` summary (runs + proposals) so
    the features-first board can render the goal-count summary, the
    round counter, and the feature dialog's pipeline section without a
    second round trip.
    """
    store = paths.get_board_store()
    features = []
    for feature in store.list_features():
        entry = dict(feature)
        entry["cards"] = _feature_cards_payload(store, feature["id"])
        entry["pipeline"] = _feature_pipeline_payload(store, feature["id"])
        features.append(entry)
    return features


def create_feature(title: str, description: str = "",
                   status: str = None) -> dict:
    """Create a feature (default status ``draft``) and publish the event."""
    title = (title or "").strip()
    if not title:
        raise ValueError("Feature title must not be empty.")
    store = paths.get_board_store()
    kwargs = {}
    if status is not None:
        kwargs["status"] = status
    feature = store.create_feature(title, description=description or "",
                                   **kwargs)
    _publish_board("feature_created", {"feature": feature})
    return feature


def get_feature(feature_id: str) -> dict:
    """The feature record plus its cards and pipeline summary."""
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.get_feature(feature_id)  # FeatureNotFoundError -> 404
    feature["cards"] = _feature_cards_payload(store, feature_id)
    feature["pipeline"] = _feature_pipeline_payload(store, feature_id)
    return feature


def update_feature(feature_id: str, title: str = None,
                   description: str = None, status: str = None) -> dict:
    """Edit a feature's title/description/status and publish the event.

    A status change is a movement: it publishes ``feature_moved`` (the
    board view re-renders the feature in its new column); text-only
    edits publish ``feature_updated``.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    if status == "complete":
        _guard_completion(store, feature_id)
    feature = store.update_feature(feature_id, title=title,
                                   description=description, status=status)
    if status is not None:
        _publish_board("feature_moved", {"feature": feature})
        # Internal topic (goal 27 taxonomy): the watch machinery's hook
        # path for feature status transitions.
        _publish_feature_transition(feature_id)
    else:
        _publish_board("feature_updated", {"feature": feature})
    return feature


def delete_feature(feature_id: str) -> None:
    """Delete a feature (cascade policy lives in the store) + publish."""
    validate_feature_id(feature_id)
    paths.get_board_store().delete_feature(feature_id)
    _publish_board("feature_deleted", {"featureId": feature_id})


def _feature_in_flight(store, feature_id: str) -> bool:
    """True when one of the feature's goal loops is in flight.

    A loop is in flight when the in-server scheduler is running and its
    current card belongs to the feature (the scheduler's current card is
    the feature's wip card while its loop runs).
    """
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False
    current = sched.current_card_id
    if not current:
        return False
    try:
        card = store.get_card(current)
    except board_module.CardNotFoundError:
        return False
    return card.get("feature_id") == feature_id


def move_feature(feature_id: str, status: str = None,
                 position: float = None) -> dict:
    """Move a feature to another status and/or position (user-driven).

    Settled policy: a feature may be moved between any statuses except
    out of ``running`` while one of its goal loops is in flight; the
    user stops the feature first (``stop_feature``), then may move it.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    feature = store.get_feature(feature_id)
    if status is None:
        status = feature["status"]
    if feature["status"] == "running" and status != "running" \
            and _feature_in_flight(store, feature_id):
        raise ValueError(
            "Cannot move a feature out of running while one of its goal "
            "loops is in flight; stop the feature first.")
    if status == "complete":
        _guard_completion(store, feature_id)
    if status != feature["status"]:
        feature = store.update_feature(feature_id, status=status)
    if position is not None:
        _set_feature_position(store, feature_id, float(position))
        feature = store.get_feature(feature_id)
    _publish_board("feature_moved", {"feature": feature})
    # Internal topic (goal 27 taxonomy): the watch machinery's hook
    # path for feature status transitions (user-driven moves).
    _publish_feature_transition(feature_id)
    return feature


def _guard_completion(store, feature_id: str) -> None:
    """Refuse to complete a feature whose latest pipeline run is bad.

    Goal 24: a feature may only move to ``complete`` when its latest
    pipeline run finished with status ``complete``. A latest run that
    is ``failed`` or ``stopped`` (or still ``running``) blocks the
    transition — a failed pipeline must never be papered over by a
    completion, whether the move comes from the coordinator, a rollup
    re-evaluation, or a manual status change.
    """
    runs = store.list_pipeline_runs(feature_id)
    if not runs:
        return
    latest = runs[-1]
    if latest["status"] in ("failed", "stopped", "running"):
        raise ValueError(
            "Cannot complete feature %s: its latest pipeline run is %s."
            % (feature_id, latest["status"]))


def _set_feature_position(store, feature_id: str, position: float) -> None:
    """Set a feature's position directly (the store has no reorder API).

    Positions are REAL midpoint slots (see ``board.BoardStore``); a pure
    reposition is not a status change, so no history row is written —
    the same convention as card reordering within a column.
    """
    with store._board() as conn:
        conn.execute("UPDATE features SET position = ?, updated = ? "
                     "WHERE id = ?", (position, time.time(), feature_id))


def stop_feature(feature_id: str) -> tuple[bool, str]:
    """Stop the feature's currently running goal loop.

    Same mechanism as the per-card stop (the scheduler's cancel event),
    scoped to the feature's wip card: the request is refused unless the
    scheduler is running a loop for one of the feature's cards. After
    the stop lands (the goal card leaves ``wip``), the feature becomes
    movable again.
    """
    validate_feature_id(feature_id)
    store = paths.get_board_store()
    store.get_feature(feature_id)  # existence check -> 404
    sched = paths.scheduler
    if sched is None or not sched.is_running:
        return False, "Scheduler is not running."
    if not _feature_in_flight(store, feature_id):
        return False, "No loop is running for this feature."
    if not sched.stop_current():
        return False, "No loop is running."
    _publish_board("feature_stop_requested", {"featureId": feature_id})
    return True, "Loop stop requested."


def feature_history(feature_id: str) -> list[dict]:
    """The feature's status history, oldest first.

    Feature history rows live in ``card_history`` (the feature id as
    ``card_id``) and survive feature deletion by design.
    """
    validate_feature_id(feature_id)
    return paths.get_board_store().feature_history(feature_id)


def board_history(limit: int = 50, offset: int = 0) -> list[dict]:
    """Board-wide movement history, newest first, for paging."""
    return paths.get_board_store().board_history(limit=limit, offset=offset)


# -- goal text helpers (the goal table in each card's goal DB) ---------------

def _connect_goal_db(path: str) -> sqlite3.Connection:
    # WAL + synchronous=NORMAL (set by the factory): journal_mode is
    # persistent per database file, so this is a cheap no-op once the
    # goal DB has been switched to WAL.
    return sqlite_conn.connect(path)


def _write_goal_text(goal_db: str, title: str, goal_text: str,
                     card_id: str = None) -> None:
    """Write the goal row: first line -> title, the rest -> body.

    When ``card_id`` is given, the card's ``card_search`` index rows are
    refreshed afterwards (the goal text is part of the full-text index;
    FTS5 triggers cannot reach across databases, so the refresh is an
    explicit call).
    """
    goal_text = goal_text or ""
    lines = goal_text.split("\n", 1)
    body = lines[1] if len(lines) > 1 else ""
    conn = _connect_goal_db(goal_db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO goal (id, title, body, prompt) "
            "VALUES (1, ?, ?, '')",
            (title, body))
        conn.commit()
    finally:
        conn.close()
    if card_id:
        paths.get_board_store().refresh_card_search(card_id)


def _read_goal_text(goal_db: str) -> dict:
    """Return the goal row as {title, body, prompt} (empty when absent)."""
    if not goal_db or not os.path.isfile(goal_db):
        return {"title": "", "body": "", "prompt": ""}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT title, body, prompt FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row is None:
        return {"title": "", "body": "", "prompt": ""}
    return {"title": row["title"], "body": row["body"],
            "prompt": row["prompt"]}


def _read_goal_iterations(goal_db: str) -> list[dict]:
    """Return the goal DB's ``iterations`` rows, oldest first.

    Empty when the goal DB (or the table) is absent. ``tokens`` is the
    iteration's summed token usage (prompt + completion across every
    model call), recorded by the loop engine; it is NULL when no model
    call in the iteration reported usage.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        rows = conn.execute(
            "SELECT number, status, started, finished, steps, tokens "
            "FROM iterations ORDER BY number").fetchall()
    finally:
        conn.close()
    return [{"number": row["number"], "status": row["status"],
             "started": row["started"], "finished": row["finished"],
             "steps": row["steps"], "tokens": row["tokens"]}
            for row in rows]


def _read_goal_progress(goal_db: str) -> dict:
    """Return the goal DB's progress record as ``{text, updated}``.

    Empty text (and ``None`` timestamp) when no record exists or the
    goal DB is absent.
    """
    if not goal_db or not os.path.isfile(goal_db):
        return {"text": "", "updated": None}
    conn = _connect_goal_db(goal_db)
    try:
        row = conn.execute(
            "SELECT text, updated FROM progress WHERE id = 1").fetchone()
    finally:
        conn.close()
    if row is None:
        return {"text": "", "updated": None}
    return {"text": row["text"] or "", "updated": row["updated"]}


def _read_goal_events(card_id: str, after_seq: int = 0,
                      limit: int = 200) -> list[dict]:
    """Read event rows past ``after_seq`` from the card's goal DB."""
    store = paths.get_board_store()
    card = store.get_card(card_id)
    goal_db = card.get("goal_db")
    if not goal_db or not os.path.isfile(goal_db):
        return []
    conn = _connect_goal_db(goal_db)
    try:
        if limit is None:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq",
                (after_seq,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT seq, iteration, kind, step, payload, created "
                "FROM events WHERE seq > ? ORDER BY seq LIMIT ?",
                (after_seq, limit)).fetchall()
    finally:
        conn.close()
    events = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if row["payload"] else {}
        except ValueError:
            payload = {"raw": row["payload"]}
        events.append({
            "seq": row["seq"],
            "iteration": row["iteration"],
            "kind": row["kind"],
            "step": row["step"],
            "payload": payload,
            "created": row["created"],
        })
    return events


# --------------------------------------------------------------------------
# HTTP route bodies (goal 11 refactor: moved verbatim out of server.py)
# --------------------------------------------------------------------------

def _query_params(query: str) -> dict:
    """Parse a URL query string into a dict (last value wins)."""
    params = {}
    for pair in query.split("&"):
        if "=" in pair:
            key, value = pair.split("=", 1)
            params[key] = value
    return params


def handle_board_get(handler, path: str, parsed) -> None:
    """Serve GET /api/board, /api/board/history, /api/board/cards/... ."""
    if path == "/api/board":
        return handler._send_json({"columns": board_snapshot()})
    if path == "/api/board/features":
        return handler._send_json({"features": list_features()})
    if path.startswith("/api/board/features/"):
        return handle_feature_get(handler, path, parsed)
    if path == "/api/board/history":
        params = _query_params(parsed.query)
        try:
            limit = int(params.get("limit", "50"))
            offset = int(params.get("offset", "0"))
        except ValueError:
            return handler._send_error_json(
                "limit and offset must be integers.", 400)
        try:
            return handler._send_json({"history": board_history(
                limit=limit, offset=offset)})
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/board/cards/"):
        parts = [p for p in unquote(
            path[len("/api/board/cards/"):]).split("/") if p]
        try:
            card_id = validate_card_id(parts[0])
            if len(parts) == 1:
                return handler._send_json(get_board_card(card_id))
            if len(parts) == 2 and parts[1] == "events":
                after_seq = 0
                limit = 200
                params = _query_params(parsed.query)
                if "after_seq" in params:
                    after_seq = int(params["after_seq"])
                if "limit" in params:
                    limit = int(params["limit"])
                if after_seq < 0 or limit < 0:
                    raise ValueError("after_seq and limit must be >= 0.")
                return handler._send_json(
                    card_events(card_id, after_seq=after_seq, limit=limit))
            if len(parts) == 2 and parts[1] == "history":
                return handler._send_json(
                    {"history": card_history(card_id)})
            if len(parts) == 2 and parts[1] == "iterations":
                return handler._send_json(
                    {"iterations": card_iterations(card_id)})
            if len(parts) == 2 and parts[1] == "tags":
                return handler._send_json({"tags": card_tags(card_id)})
            if len(parts) == 2 and parts[1] == "links":
                return handler._send_json({"links": card_links(card_id)})
            if len(parts) == 2 and parts[1] == "comments":
                return handler._send_json(
                    {"comments": card_comments(card_id)})
            raise ValueError("Not found.")
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message == "Not found.":
                return handler._send_error_json(message, 404)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 400)


def handle_feature_get(handler, path: str, parsed) -> None:
    """Serve GET /api/board/features/<id>, .../history and .../pipeline."""
    parts = [p for p in unquote(
        path[len("/api/board/features/"):]).split("/") if p]
    try:
        feature_id = validate_feature_id(parts[0])
        if len(parts) == 1:
            return handler._send_json(get_feature(feature_id))
        if len(parts) == 2 and parts[1] == "history":
            return handler._send_json(
                {"history": feature_history(feature_id)})
        if len(parts) == 2 and parts[1] == "pipeline":
            return handler._send_json(feature_pipeline(feature_id))
        if len(parts) == 7 and parts[1] == "pipeline" \
                and parts[2] == "runs" and parts[4] == "steps" \
                and parts[6] == "events":
            try:
                run_id = int(parts[3])
                step_id = int(parts[5])
            except ValueError:
                raise ValueError("Pipeline run not found: %s" % parts[3])
            after_seq = 0
            limit = 200
            params = _query_params(parsed.query)
            try:
                if "after_seq" in params:
                    after_seq = int(params["after_seq"])
                if "limit" in params:
                    limit = int(params["limit"])
            except ValueError:
                raise ValueError("after_seq and limit must be integers.")
            if after_seq < 0 or limit < 0:
                raise ValueError("after_seq and limit must be >= 0.")
            return handler._send_json(
                pipeline_step_events(run_id, step_id,
                                     after_seq=after_seq, limit=limit))
        raise ValueError("Not found.")
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message == "Not found.":
            return handler._send_error_json(message, 404)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        if message.startswith("Pipeline run not found") \
                or message.startswith("Pipeline step not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)


def handle_board_post(handler, path: str, parsed) -> None:
    """Serve POST /api/board/cards, .../move, .../stop, .../tags,
    .../comments."""
    if path == "/api/board/features":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            description = body.get("description", "")
            status = body.get("status")
            for name, value in (("title", title),
                                ("description", description),
                                ("status", status)):
                if value is not None and not isinstance(value, str):
                    raise ValueError("%s must be a string." % name)
            return handler._send_json(
                create_feature(title, description=description,
                               status=status), 201)
        except ValueError as exc:
            message = str(exc)
            if "Invalid feature status" in message:
                return handler._send_error_json(message, 400)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/features/") \
            and path.endswith("/move"):
        feature_id = unquote(
            path[len("/api/board/features/"):-len("/move")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            status = body.get("status")
            position = body.get("position")
            if status is not None and not isinstance(status, str):
                raise ValueError("status must be a string.")
            if position is not None:
                position = float(position)
            feature = move_feature(feature_id, status=status,
                                   position=position)
            return handler._send_json(feature)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Feature not found"):
                return handler._send_error_json(message, 404)
            if message.startswith("Cannot move"):
                return handler._send_error_json(message, 409)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/features/") \
            and path.endswith("/stop"):
        feature_id = unquote(
            path[len("/api/board/features/"):-len("/stop")])
        try:
            ok, message = stop_feature(feature_id)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Feature not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 409)
        return handler._send_json({"ok": ok, "message": message},
                                  200 if ok else 409)
    if path == "/api/board/cards":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            description = body.get("description", "")
            goal_text = body.get("goal", "")
            feature_id = body.get("feature_id")
            for name, value in (("title", title),
                                ("description", description),
                                ("goal", goal_text)):
                if not isinstance(value, str):
                    raise ValueError("%s must be a string." % name)
            if feature_id is not None and not isinstance(feature_id, str):
                raise ValueError("feature_id must be a string.")
            return handler._send_json(
                create_board_card(title, description=description,
                                  goal_text=goal_text,
                                  feature_id=feature_id), 201)
        except board_module.FeatureNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            return handler._send_error_json(str(exc), 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/move"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/move")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            column = body.get("column")
            position = body.get("position")
            if column is not None and not isinstance(column, str):
                raise ValueError("column must be a string.")
            if position is not None:
                position = float(position)
            card = move_board_card(card_id, column=column,
                                   position=position)
            return handler._send_json(card)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            if message.startswith("A wip card"):
                return handler._send_error_json(message, 409)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/stop"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/stop")])
        try:
            ok, message = stop_board_card(card_id)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 409)
        return handler._send_json({"ok": ok, "message": message},
                                  200 if ok else 409)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/tags"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/tags")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            add = body.get("add")
            remove = body.get("remove")
            for name, value in (("add", add), ("remove", remove)):
                if value is not None and (not isinstance(value, list)
                                          or any(not isinstance(v, str)
                                                 for v in value)):
                    raise ValueError("%s must be a list of strings." % name)
            result = update_card_tags(card_id, add=add, remove=remove)
            return handler._send_json(result)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 400)
    if path.startswith("/api/board/cards/") \
            and path.endswith("/comments"):
        card_id = unquote(path[len("/api/board/cards/"):-len("/comments")])
        try:
            body = json.loads(handler._read_body() or b"{}")
            text = body.get("text")
            author = body.get("author")
            if text is not None and not isinstance(text, str):
                raise ValueError("text must be a string.")
            if author is not None and not isinstance(author, str):
                raise ValueError("author must be a string.")
            comment = add_card_comment(card_id, text, author=author)
            return handler._send_json(comment, 201)
        except board_module.CardNotFoundError as exc:
            return handler._send_error_json(str(exc), 404)
        except ValueError as exc:
            message = str(exc)
            if message.startswith("Card not found"):
                return handler._send_error_json(message, 404)
            return handler._send_error_json(message, 400)


def handle_feature_put(handler, path: str, parsed) -> None:
    """Serve PUT /api/board/features/<id> ."""
    feature_id = unquote(path[len("/api/board/features/"):])
    try:
        body = json.loads(handler._read_body() or b"{}")
        title = body.get("title")
        description = body.get("description")
        status = body.get("status")
        for name, value in (("title", title),
                            ("description", description),
                            ("status", status)):
            if value is not None and not isinstance(value, str):
                raise ValueError("%s must be a string." % name)
        feature = update_feature(feature_id, title=title,
                                 description=description, status=status)
        return handler._send_json(feature)
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)


def handle_feature_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/board/features/<id> ."""
    feature_id = unquote(path[len("/api/board/features/"):])
    try:
        delete_feature(feature_id)
        return handler._send_json({"ok": True})
    except board_module.FeatureNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Feature not found"):
            return handler._send_error_json(message, 404)
        return handler._send_error_json(message, 400)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)


def handle_board_put(handler, path: str, parsed) -> None:
    """Serve PUT /api/board/cards/... ."""
    card_id = unquote(path[len("/api/board/cards/"):])
    try:
        body = json.loads(handler._read_body() or b"{}")
        title = body.get("title")
        description = body.get("description")
        goal_text = body.get("goal")
        for name, value in (("title", title),
                            ("description", description),
                            ("goal", goal_text)):
            if value is not None and not isinstance(value, str):
                raise ValueError("%s must be a string." % name)
        card = update_board_card(card_id, title=title,
                                 description=description,
                                 goal_text=goal_text)
        return handler._send_json(card)
    except board_module.CardNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Card not found"):
            return handler._send_error_json(message, 404)
        if "backlog" in message:
            return handler._send_error_json(message, 409)
        return handler._send_error_json(message, 400)


def handle_board_delete(handler, path: str, parsed) -> None:
    """Serve DELETE /api/board/cards/... ."""
    card_id = unquote(path[len("/api/board/cards/"):])
    try:
        delete_board_card(card_id)
        return handler._send_json({"ok": True})
    except board_module.CardNotFoundError as exc:
        return handler._send_error_json(str(exc), 404)
    except ValueError as exc:
        message = str(exc)
        if message.startswith("Card not found"):
            return handler._send_error_json(message, 404)
        if "wip" in message:
            return handler._send_error_json(message, 409)
        return handler._send_error_json(message, 400)
    except OSError as exc:
        return handler._send_error_json(str(exc), 500)
