#!/usr/bin/env python3
"""The chat consumer: runs chat classification off the durable queue (goal 34).

The consumer side of the goal-34 handoff. When a chat's first turn
completes, the turn worker's ``chat_classifier.maybe_classify_chat``
publishes a ``chat.classify`` job on the durable queue (goal 27) — then
returns. This module's dedicated daemon thread reads that topic, claims
the chat (``claim_classification``) and runs the one-shot title call, so
a restart mid-classification retries from the durable log instead of
leaving the chat unclassified forever.

Design (settled per the goal)
-----------------------------

* **Dedicated consumer thread** — not the pipeline consumer (goal 32)
  or the watch dispatcher (goal 29): classification is a model call and
  must never block pipeline runs or notification delivery. The consumer
  has its own cursor (``chat-consumer``) on the durable log.
* **Idempotency: the claim, not the queue.** The producer never claims;
  the consumer claims with the atomic conditional UPDATE
  (:meth:`chats.ChatStore.claim_classification`) before classifying. A
  replayed job (crash before ack, goal 33) or a second consumer loses
  the claim and skips — the ``classified`` column is the guard, exactly
  as in goal 2.
* **Bounded retry** — a failed classification is retried up to
  :data:`MAX_ATTEMPTS` times within one job (the model may be briefly
  down). After the last failure the claim is released
  (``chat_classifier.release_claim``) so a later turn's cheap guard
  passes and re-enqueues the job; the event is acked either way (a
  poisoned job must not wedge the consumer).
* **Failure isolation** — the turn already completed before the job was
  enqueued; nothing in this module can touch it. A job that raises is
  logged to stderr and acked.
* **At-least-once** — the cursor advances only after the job finished
  (or was skipped), so a crash before the ack re-reads the event; a
  re-read for an already-classified chat is a harmless no-op (the claim
  guard).
"""

from __future__ import annotations

import os
import sys
import threading

try:
    from ralphman import chat_classifier
    from ralphman import events_log
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import chat_classifier
    import events_log

#: The durable-queue consumer name for this thread.
CONSUMER_NAME = "chat-consumer"

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Bounded retry count per classification job (goal 34): the model call
#: is attempted this many times before the job gives up and releases the
#: claim (a later turn can re-enqueue).
MAX_ATTEMPTS = 3

#: Bounded drain grace period (seconds, goal 35): the consumer thread
#: checks the stop event between events, so a well-behaved thread exits
#: within one poll interval. A thread still alive after the grace period
#: is abandoned (logged) instead of blocking shutdown forever.
STOP_GRACE_TIMEOUT = 5.0


class ChatConsumer:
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
                 classify_fn=None, poll_interval: float = POLL_INTERVAL):
        self.store = store
        self.event_log = event_log
        self._settings_fn = settings_fn
        self._classify_fn = classify_fn
        self._poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    # -- lifecycle ----------------------------------------------------------

    @property
    def is_running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Start the consumer thread. No-op when already running."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="ralphman-chat-consumer",
                daemon=True)
            self._thread.start()

    def stop(self, timeout: float = STOP_GRACE_TIMEOUT) -> None:
        """Stop the consumer thread. Safe to call when not running.

        The thread checks the stop event between events, so an
        in-flight classification finishes before the thread exits. The
        join is bounded (goal 35): a thread still alive after the grace
        period is abandoned (logged) — shutdown must never block on a
        consumer that ignores its stop event.
        """
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
            if thread.is_alive():
                print("chat consumer: thread still running after the "
                      "bounded drain (%.1fs); abandoning it (daemon thread, "
                      "it exits on its own)." % (timeout,),
                      file=sys.stderr, flush=True)
        with self._lock:
            self._thread = None

    def _run(self) -> None:
        """The consumer thread body: poll the durable queue, classify."""
        while not self._stop_event.is_set():
            try:
                self.consume_once()
            except Exception:  # noqa: BLE001 - the thread must stay alive
                pass
            if self._stop_event.wait(self._poll_interval):
                break

    # -- the hook path: consume the durable queue ----------------------------

    def consume_once(self) -> int:
        """Read the durable queue and process every classification job.

        Returns the number of events processed. The cursor advances
        only after each event's job finished (at-least-once: a crash
        mid-job re-reads the event; a re-read for an already-classified
        chat is a harmless no-op — the claim guard).
        """
        log = self._log()
        rows = log.read_events(CONSUMER_NAME,
                               channel=events_log.CHAT_CLASSIFY_TOPIC)
        if not rows:
            return 0
        for row in rows:
            self._handle_event(row)
            log.ack(CONSUMER_NAME, row["seq"])
        return len(rows)

    def _handle_event(self, row: dict) -> None:
        """Classify one ``chat.classify`` event.

        A job that raises is logged away and the event is still acked
        (the cursor must advance: a poisoned event must not wedge the
        consumer). The claim guard makes replays harmless.
        """
        payload = row.get("payload") or {}
        chat_id = payload.get("chatId") or payload.get("id")
        if not chat_id:
            return
        try:
            self._classify(chat_id)
        except Exception as exc:  # noqa: BLE001 - the thread must stay alive
            print("chat consumer: classify for chat %s raised (%s)"
                  % (chat_id, exc), file=sys.stderr, flush=True)

    def _classify(self, chat_id: str) -> None:
        """Claim, then classify with bounded retries; release on give-up.

        The claim is the idempotency guard (goal 34): a second consumer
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
            print("chat consumer: classification attempt %d/%d failed "
                  "for chat %s" % (attempt, MAX_ATTEMPTS, chat_id),
                  file=sys.stderr, flush=True)
        # Bounded retries exhausted: release the claim so a later turn
        # can re-enqueue (the goal-2 retry contract, now via the queue).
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
            return {}

    def _log(self):
        return self.event_log or events_log.get_default_log()
