#!/usr/bin/env python3
"""The chat consumer: runs chat classification off the durable queue.

The consumer side of the handoff. When a chat's first turn
completes, the turn worker's ``chat_classifier.maybe_classify_chat``
publishes a ``chat.classify`` job on the durable queue — then
returns. This module's dedicated daemon thread reads that topic, claims
the chat (``claim_classification``) and runs the one-shot title call, so
a restart mid-classification retries from the durable log instead of
leaving the chat unclassified forever.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** — not the watch dispatcher: a model
  call must never block notification delivery or other consumers. The consumer
  has its own cursor (``chat-consumer``) on the durable log.
* **Idempotency: the claim, not the queue.** The producer never claims;
  the consumer claims with the atomic conditional UPDATE
  (:meth:`chats.ChatStore.claim_classification`) before classifying. A
  replayed job (crash before ack) or a second consumer loses
  the claim and skips — the ``classified`` column is the guard, exactly
  as in the original classifier.
* **Bounded retry** — a failed classification is retried up to
  :data:`MAX_ATTEMPTS` times within one job (the model may be briefly
  down). After the last failure the claim is released
  (``chat_classifier.release_claim``) so a later turn's cheap guard
  passes and re-enqueues the job; the job is acked either way (a
  poisoned job must not wedge the consumer).
* **Terminal outcome: the chat vanished** — a ``ChatNotFoundError``
  from the store (the chat was deleted before or during
  classification) is not retryable: there is nothing to rename. The
  classifier raises :class:`chat_classifier.ChatClassificationGone`
  and the job is acked ``handled`` immediately (logged at debug),
  instead of burning the retry budget on an ERROR traceback.
* **Failure isolation** — the turn already completed before the job was
  enqueued; nothing in this module can touch it. A job that raises is
  logged with the subsystem name and traceback.
* **Ack contract** — the handler returns an outcome
  (:mod:`consumer_loop`): ``handled`` / ``ignored`` advance the cursor;
  ``failed`` does not — the row is re-read on the next pass and
  dead-lettered past the retry bound. A missing ``chatId`` is
  ``ignored`` (a malformed job is never this consumer's work); a
  classification that exhausts its attempts is ``handled`` (the claim
  was released and a later turn re-enqueues — re-reading the same row
  would be a no-op).
* **At-least-once** — the cursor advances only after the job finished
  (or was skipped), so a crash before the ack re-reads the event; a
  re-read for an already-classified chat is a harmless no-op (the claim
  guard).
"""

from __future__ import annotations

import logging
import os

try:
    from ralphman import chat_classifier
    from ralphman import events_log
    from ralphman.consumer_loop import FAILED, HANDLED, IGNORED, consume_rows
    from ralphman.threaded_service import ThreadedService
    from events_log.contract import ContractError, decode_chat_classify
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import chat_classifier
    import events_log
    from consumer_loop import FAILED, HANDLED, IGNORED, consume_rows
    # Import through the SAME package name the primary path uses, so
    # the base class (and the liveness registry it feeds) is one module
    # object even when both import styles meet in one process.
    from ralphman.threaded_service import ThreadedService
    from events_log.contract import ContractError, decode_chat_classify

#: The durable-queue consumer name for this thread.
CONSUMER_NAME = "chat-consumer"

logger = logging.getLogger("ralphman.chat-consumer")

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Bounded retry count per classification job: the model call
#: is attempted this many times before the job gives up and releases the
#: claim (a later turn can re-enqueue).
MAX_ATTEMPTS = 3

#: Bounded drain grace period (seconds): the consumer thread
#: checks the stop event between events, so a well-behaved thread exits
#: within one poll interval. A thread still alive after the grace period
#: is abandoned (logged) instead of blocking shutdown forever.
STOP_GRACE_TIMEOUT = 5.0


class ChatConsumer(ThreadedService):
    """Consumes ``chat.classify`` events and classifies the chats.

    ``store`` is the :class:`chats.ChatStore` the classification reads
    and renames through; ``event_log`` the durable
    :class:`events_log.EventLog` (the queue the thread reads);
    ``settings_fn`` an injectable seam returning the current loop
    settings (defaults to ``chat_api.get_settings``); ``classify_fn`` an
    injectable seam for tests (defaults to
    ``chat_classifier.classify_chat``).
    """

    def __init__(self, store, event_log=None, settings_fn=None,
                 classify_fn=None, poll_interval: float = POLL_INTERVAL,
                 health_bus=None):
        super().__init__(name="ralphman-chat-consumer",
                         poll_interval=poll_interval,
                         abandon_log="chat consumer",
                         health_bus=health_bus)
        self.store = store
        self.event_log = event_log
        self._settings_fn = settings_fn
        self._classify_fn = classify_fn
        # Last-pass bookkeeping for the health heartbeat (written on
        # the consumer thread, read by the same thread's publish).
        self._last_pass_acked = 0
        self._last_message_id: str | None = None
        self._last_processed_seq: int | None = None

    def _work_once(self) -> None:
        """The thread body: poll the durable queue, classify."""
        self.consume_once()

    # -- the hook path: consume the durable queue ----------------------------

    def consume_once(self) -> int:
        """Read the durable queue and process every classification job.

        Returns the number of events acked. The cursor advances per row
        under the ack contract (:mod:`consumer_loop`): a failed
        job is retried on the next pass and dead-lettered past the
        retry bound (a re-read for an already-classified chat is a
        harmless no-op — the claim guard).
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME,
                               channel=events_log.CHAT_CLASSIFY_TOPIC)
        if not rows:
            self._last_pass_acked = 0
            return 0
        acked = consume_rows(log, CONSUMER_NAME, rows, self._handle_event)
        self._last_pass_acked = acked
        return acked

    def _handle_event(self, row: dict) -> str:
        """Classify one ``chat.classify`` event; return the outcome.

        ``ignored``: the row violates the message contract —
        a malformed job is never this consumer's work; the rejection is
        logged with the row's ids by the decoder). ``handled``: the job
        ran (or was skipped by the claim guard, or exhausted its
        attempts and released the claim — a later turn re-enqueues, or
        the chat no longer exists — a terminal, non-retryable outcome).
        ``failed``: the classification raised — the loop retries the row.
        """
        try:
            # Decode through the contract instead of guessing
            # at the payload shape.
            chat_id = decode_chat_classify(row)
        except ContractError:
            return IGNORED
        try:
            self._classify(chat_id)
        except chat_classifier.ChatClassificationGone:
            # The chat was deleted before it could be classified:
            # terminal, nothing to retry. Deliberate skip, debug level
            # (logging discipline); the row is acked and gone for good.
            logger.debug("chat consumer: chat %s no longer exists; "
                         "job acked", chat_id)
            return HANDLED
        except Exception:  # noqa: BLE001 - the thread must stay alive
            # keep the per-item swallow (a poisoned job must
            # not wedge the consumer) but log with the subsystem name
            # and full traceback; the loop retries the row.
            logger.error("chat consumer: classify for chat %s raised",
                         chat_id, exc_info=True)
            return FAILED
        # Health bookkeeping: the last job this consumer processed.
        self._last_message_id = chat_id
        self._last_processed_seq = row.get("seq")
        return HANDLED

    def _health_data(self) -> dict:
        """The heartbeat payload: cursor position, lag, last job.

        Cheap reads only (the log is local SQLite); a lookup failure
        degrades to ``None`` fields rather than breaking the pass.
        """
        data = {
            "last_message_id": self._last_message_id,
            "last_processed_seq": self._last_processed_seq,
            "jobs_acked": self._last_pass_acked,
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
            logger.debug("chat consumer: health data lookup failed",
                         exc_info=True)
        return data

    def _classify(self, chat_id: str) -> None:
        """Claim, then classify with bounded retries; release on give-up.

        The claim is the idempotency guard: a second consumer
        or a replayed event loses the conditional UPDATE and skips. On
        failure the claim is retried up to :data:`MAX_ATTEMPTS` times;
        after the last failure the claim is released so a later turn's
        cheap guard passes and re-enqueues the job.
        """
        if not self.store.claim_classification(chat_id):
            # Already classified (or vanished): a replay or a duplicate
            # event. Not an error.
            return
        settings = self._settings()
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self._run_classify(chat_id, settings):
                return
            logger.warning("chat consumer: classification attempt %d/%d "
                           "failed for chat %s",
                           attempt, MAX_ATTEMPTS, chat_id)
        # Bounded retries exhausted: release the claim so a later turn
        # can re-enqueue (the retry contract, now via the queue).
        chat_classifier.release_claim(self.store, chat_id)

    def _run_classify(self, chat_id: str, settings: dict) -> bool:
        """The classification seam (defaults to the classifier)."""
        if self._classify_fn is not None:
            return bool(self._classify_fn(self.store, chat_id, settings))
        return chat_classifier.classify_chat(self.store, chat_id, settings)

    def _settings(self) -> dict:
        if self._settings_fn is not None:
            return self._settings_fn() or {}
        try:
            import chat_api
            return chat_api.get_settings()
        except Exception:  # noqa: BLE001 - defaults are fine
            # The fallback stays, but log at debug so a broken
            # settings import is findable.
            logger.debug("chat consumer: settings lookup failed; "
                         "using defaults", exc_info=True)
            return {}

    def _log(self):
        return self.event_log or events_log.get_default_log()
