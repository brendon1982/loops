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
from urllib.parse import unquote

import events as event_bus_module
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

#: SSE channel names: the board channel plus per-card channels.
BOARD_CHANNEL = "board"
CARD_CHANNEL_PREFIX = "card-"

#: How often the card-event poller checks watched goal databases.
CARD_POLL_INTERVAL = 0.5


def validate_card_id(card_id: str) -> str:
    """Validate a card id; raises ValueError (mapped to 404) if invalid."""
    card_id = (card_id or "").strip()
    if not _CARD_ID_RE.match(card_id):
        raise ValueError("Card not found: %s" % card_id)
    return card_id


def _publish_board(event_type: str, payload: dict) -> None:
    """Publish one event on the board-scoped SSE channel."""
    event_bus_module.bus.publish(BOARD_CHANNEL, event_type, payload)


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
                      goal_text: str = "") -> dict:
    """Create a backlog card, its goal DB, and its goal text row.

    The goal text is split into the goal table's title/body/prompt
    columns: the first line becomes ``title``, the rest ``body``.
    """
    title = (title or "").strip()
    if not title:
        raise ValueError("Card title must not be empty.")
    store = paths.get_board_store()
    card = store.create_card(title, description=description or "")
    _write_goal_text(card["goal_db"], title, goal_text or "",
                     card_id=card["id"])
    _publish_board("card_created", {"card": card})
    return card


def get_board_card(card_id: str) -> dict:
    """Card metadata plus its goal text."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    card = store.get_card(card_id)  # raises CardNotFoundError -> 404
    card["goal"] = _read_goal_text(card["goal_db"])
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
    return card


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


def card_history(card_id: str) -> list[dict]:
    """Full movement history for one card, oldest first."""
    validate_card_id(card_id)
    paths.get_board_store()  # existence of the store; history survives deletion
    return paths.get_board_store().card_history(card_id)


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


def handle_board_post(handler, path: str, parsed) -> None:
    """Serve POST /api/board/cards, .../move and .../stop."""
    if path == "/api/board/cards":
        try:
            body = json.loads(handler._read_body() or b"{}")
            title = body.get("title", "")
            description = body.get("description", "")
            goal_text = body.get("goal", "")
            for name, value in (("title", title),
                                ("description", description),
                                ("goal", goal_text)):
                if not isinstance(value, str):
                    raise ValueError("%s must be a string." % name)
            return handler._send_json(
                create_board_card(title, description=description,
                                  goal_text=goal_text), 201)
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
