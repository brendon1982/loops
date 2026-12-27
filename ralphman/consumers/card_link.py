#!/usr/bin/env python3
"""The card-link consumer: turns board creation events into chat links.

The consumer side of the board store's creation publish. When a card or
feature is created with a ``chat_id``, the board store publishes a
``card_created`` / ``feature_created`` event whose payload carries the
``chatId``. This module's dedicated daemon thread reads the durable
log, filters for those events, and persists the chat-card link
(:meth:`chats.ChatStore.add_link`) so repeated "ask agent" actions and
future flows find the chat the card was created from.

Design (mirrors :mod:`consumers.chat`)
-------------------------------------

* **Whole-log read, filtered in the handler** — the events live on the
  ``board`` channel among many other event types (the watch dispatcher
  consumes the same rows), so there is no dedicated channel: the
  consumer reads the whole log under its own cursor
  (``card-link-consumer``) and the handler ignores every row it is not
  asked to link.
* **Idempotency: the store's UNIQUE constraint.** ``add_link`` is
  ``INSERT OR IGNORE`` over ``UNIQUE (chat_id, card_id, card_kind)``,
  so a redelivery after a crash before ack re-adds nothing — the
  existing link row is returned.
* **Chat verification** — the link is pointless for a chat that no
  longer exists (its delete pass already swept its links): a
  ``ChatNotFoundError`` on ``store.get_chat`` is a deliberate skip,
  logged at debug and acked (``ignored``).
* **Failure isolation** — an unexpected error (a store write that
  raised, a malformed record) is logged with ``exc_info=True`` naming
  the chat and card ids and returns ``failed``: the loop retries the
  row with a bound and dead-letters it past the budget.
* **Ack contract** — the handler returns an outcome
  (:mod:`consumers`): ``handled`` / ``ignored`` advance the cursor;
  ``failed`` does not.
"""

from __future__ import annotations

import logging
import os

try:
    from ralphman import events_log
    from ralphman.threaded_service import ThreadedService
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    import events_log
    # Import through the SAME package name the primary path uses, so
    # the base class (and the liveness registry it feeds) is one module
    # object even when both import styles meet in one process.
    from ralphman.threaded_service import ThreadedService

# Sibling import: the shared ack contract is the package facade itself
# (a plain relative import — no circularity: the facade imports nothing).
from . import FAILED, HANDLED, IGNORED, consume_rows  # noqa: F401,E402

#: The durable-queue consumer name for this thread.
CONSUMER_NAME = "card-link-consumer"

logger = logging.getLogger("ralphman.card-link-consumer")

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Event type -> chat-card link kind for the creation events this
#: consumer links. Every other row on the log is ignored.
CARD_KINDS = {
    "card_created": "goal",
    "feature_created": "feature",
}


class CardLinkConsumer(ThreadedService):
    """Consumes board creation events and persists chat-card links.

    ``store`` is the :class:`chats.ChatStore` the link is verified
    against and written through (injected — production wiring passes
    ``paths.get_chat_store()``); ``event_log`` the durable
    :class:`events_log.EventLog` the thread reads (test seam).
    """

    def __init__(self, store, event_log=None,
                 poll_interval: float = POLL_INTERVAL, health_bus=None):
        super().__init__(name="ralphman-card-link-consumer",
                         poll_interval=poll_interval,
                         abandon_log="card-link consumer",
                         health_bus=health_bus)
        self.store = store
        self.event_log = event_log
        # Last-pass bookkeeping for the health heartbeat (written on
        # the consumer thread, read by the same thread's publish).
        self._last_pass_acked = 0
        self._last_message_id: str | None = None
        self._last_processed_seq: int | None = None

    def _work_once(self) -> None:
        """The thread body: poll the durable log, link cards."""
        self.consume_once()

    # -- the hook path: consume the durable log -----------------------------

    def consume_once(self) -> int:
        """Read the durable log and process every row.

        Returns the number of rows acked. There is no dedicated
        channel (board creation events share the log with everything
        else, like the watch dispatcher's view), so the read is the
        whole log and the handler does the filtering.
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME)
        if not rows:
            self._last_pass_acked = 0
            return 0
        acked = consume_rows(log, CONSUMER_NAME, rows, self._handle_event)
        self._last_pass_acked = acked
        return acked

    def _handle_event(self, row: dict) -> str:
        """Link one creation event's chat-card pair; return the outcome.

        ``ignored``: the row is not a board creation event with a
        ``chatId``, or the chat was deleted before processing (the
        delete pass already swept its links). ``handled``: the link
        was persisted (or redelivered — ``add_link`` is idempotent).
        ``failed``: an unexpected error — the loop retries the row.
        """
        if row.get("channel") != "board":
            return IGNORED
        # The durable ``type`` column is the source of truth; rows
        # written before the column existed fall back to the payload
        # stamp (``read_events`` already resolves that fallback).
        event_type = row.get("type")
        if not event_type:
            event_type = row.get("payload", {}).get("type")
        card_kind = CARD_KINDS.get(event_type)
        if card_kind is None:
            return IGNORED
        payload = row.get("payload") or {}
        chat_id = payload.get("chatId")
        if not chat_id:
            # No chat requested a link for this card: nothing to do.
            return IGNORED
        card_id = _record_id(payload, event_type)
        if not card_id:
            # A creation event without its record id is malformed;
            # the rejection is logged here (the decoder-free shape
            # never reaches add_link).
            logger.debug("card-link consumer: %s event for chat %s has "
                         "no record id; skipping", event_type, chat_id)
            return IGNORED
        try:
            self.store.get_chat(chat_id)
        except Exception as exc:  # noqa: BLE001 - the thread must stay alive
            if _is_chat_missing(exc):
                # The chat was deleted between the create and this
                # pass: the link is pointless (the delete pass already
                # swept its links). A deliberate skip, logged at debug.
                logger.debug("card-link consumer: chat %s no longer "
                             "exists; skipping link for card %s (%s)",
                             chat_id, card_id, event_type)
                return IGNORED
            # Not the expected absence: an unexpected store failure.
            logger.error("card-link consumer: chat lookup for chat %s "
                         "and card %s (%s) raised",
                         chat_id, card_id, event_type, exc_info=True)
            return FAILED
        try:
            self.store.add_link(chat_id, card_id, card_kind)
        except Exception:  # noqa: BLE001 - the thread must stay alive
            logger.error("card-link consumer: add_link for chat %s and "
                         "card %s (%s) raised",
                         chat_id, card_id, event_type, exc_info=True)
            return FAILED
        # Health bookkeeping: the last event this consumer processed.
        self._last_message_id = chat_id
        self._last_processed_seq = row.get("seq")
        return HANDLED

    def _health_data(self) -> dict:
        """The heartbeat payload: cursor position, lag, last event.

        Cheap reads only (the log is local SQLite); a lookup failure
        degrades to ``None`` fields rather than breaking the pass.
        """
        data = {
            "last_message_id": self._last_message_id,
            "last_processed_seq": self._last_processed_seq,
            "rows_acked": self._last_pass_acked,
            "cursor": None,
            "latest_seq": None,
            "lag": None,
        }
        try:
            log = self._log()
            cursor = log.get_cursor(CONSUMER_NAME)
            latest = log.latest_seq()
            data["cursor"] = cursor
            data["latest_seq"] = latest
            data["lag"] = max(0, latest - cursor)
        except Exception:  # noqa: BLE001 - health data is informational
            logger.debug("card-link consumer: health data lookup failed",
                         exc_info=True)
        return data

    def _log(self):
        return self.event_log or events_log.get_default_log()


def _record_id(payload: dict, event_type: str) -> str | None:
    """The created record's id from a creation event payload.

    ``card_created`` carries ``{"card": {...}}``,
    ``feature_created`` carries ``{"feature": {...}}``. A missing or
    id-less record yields ``None`` (the handler skips the row).
    """
    record_key = "card" if event_type == "card_created" else "feature"
    record = payload.get(record_key)
    if not isinstance(record, dict):
        return None
    card_id = record.get("id")
    return card_id if isinstance(card_id, str) and card_id else None


def _is_chat_missing(exc: Exception) -> bool:
    """True when the exception is the store's chat-absence signal.

    Matched by name: the exception class must be recognised across
    the dual-import styles (``chats`` vs ``ralphman.chats`` are
    distinct module objects in one process), so an ``isinstance``
    check would miss one of them.
    """
    return type(exc).__name__ == "ChatNotFoundError"
