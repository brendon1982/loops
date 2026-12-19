#!/usr/bin/env python3
"""Drain mixin: delivering a chat's queued watch notifications.

:class:`DrainMixin` delivers the per-chat pending notification queues
that :class:`~ralphman.watch_dispatcher.delivery.DeliveryMixin` fills
when the chat has a turn in flight. The drain runs on the completing
worker thread (the turn-completion hook): while it runs, the chat is
marked as draining so no resume turn starts from that thread (it would
deadlock the worker on its own join). When the drain cannot start a
turn yet — the completing worker has not exited — the queue is handed
to a short-lived drain thread that waits for the worker to exit and
then delivers; the drain must not give up, or the queue would only
drain on the *next* completion hook (which may never come).

The drain state (``_draining`` / ``_drain_wait`` / ``_drain_threads``)
is owned by this mixin: :meth:`init_drain_state` sets it up (called by
``WatchDispatcher.__init__``) and :meth:`_join_drain_threads` is
invoked from ``stop()`` to bound-join the spawned threads before the
caller tears down the chat store.
"""

from __future__ import annotations

import threading


class DrainMixin:
    """Per-chat notification-queue draining (see module docstring)."""

    def init_drain_state(self) -> None:
        """Initialize the drain state (called by the dispatcher's init).

        ``_draining`` maps a draining chat to the drain's thread id
        (a drain must never start a turn for the chat it is draining);
        ``_drain_wait`` marks chats whose drain is waiting for the
        completing worker to exit; ``_drain_threads`` records the
        spawned wait-drain threads so ``stop()`` can bound-join them.
        """
        self._draining: dict = {}
        self._drain_wait: set = set()
        self._drain_threads: set = set()

    def _drain(self, chat_id: str) -> None:
        """Deliver every queued notification for one chat, in order.

        Runs on the completing worker thread (the ``on_complete``
        hook): while the drain is in progress the chat is marked as
        draining so no resume turn is started from this thread (that
        would deadlock the worker on its own join). Queued
        notifications that cannot be delivered now are re-queued and
        left for the next completion hook.

        When the drain cannot start a turn (the completing worker has
        not exited yet), the queue is handed to a short-lived drain
        thread that waits for the worker to exit and then delivers —
        the drain must not simply give up, or the queue would only
        drain on the *next* completion hook (which may never come).
        """
        with self._lock:
            self._draining[chat_id] = threading.get_ident()
        try:
            while True:
                with self._lock:
                    queue = self._pending.get(chat_id) or []
                    if not queue:
                        self._pending.pop(chat_id, None)
                        return
                    sub, target = queue.pop(0)
                try:
                    self.chat_store.get_chat(sub["chat_id"])
                except Exception:  # noqa: BLE001 - the chat is gone
                    self._log_drop(sub, "chat deleted before delivery")
                    continue
                # Chat-level stop: the user stopped the chat
                # while notifications were queued — drop the queue.
                # The subscriptions stay ``fired``; the sweep's replay
                # re-delivers them once the flag is cleared.
                if self.turn_manager.is_stop_set(chat_id):
                    self._log_drop(sub, "chat stopped by user before delivery")
                    continue
                if not self._can_start(chat_id):
                    # A new turn started between the drain and the
                    # start (or the completing worker has not exited
                    # yet): re-queue at the front and stop draining.
                    with self._lock:
                        self._pending.setdefault(chat_id, []).insert(
                            0, (sub, target))
                        waiting = chat_id in self._drain_wait
                    if waiting:
                        # The completing worker is still exiting on
                        # this thread: hand the queue to a drain thread
                        # that waits for the worker to exit, then
                        # delivers (the queue must not wait for a
                        # completion hook that may never come).
                        self._spawn_wait_drain(chat_id)
                    return
                self._start_delivery(sub, target)
                # After a delivery the worker may still be exiting
                # (the drain runs on its thread): keep looping only
                # while a turn can actually be started.
                if not self._can_start(chat_id):
                    continue
        finally:
            with self._lock:
                self._draining.pop(chat_id, None)

    def _spawn_wait_drain(self, chat_id: str) -> None:
        """Start a thread that drains ``chat_id`` once its worker exits.

        Used when the drain ran on the completing worker's own thread:
        the worker has not exited yet, so starting a turn now would
        deadlock (the new worker's ``thread.start()`` joins the dying
        worker). The drain thread waits for the worker to exit and then
        drains the queue.
        """
        def wait_and_drain():
            # Wait for the completing worker thread to exit — the
            # authoritative liveness signal. The ``_drain_wait`` flag
            # is only a marker that a wait-drain is pending; it is
            # cleared here once the worker is gone (the worker itself
            # never clears it: it is still inside the completion hook
            # while the drain runs).
            deadline = self.clock.now() + 5.0
            while self.clock.now() < deadline:
                if not self._worker_alive(chat_id):
                    break
                self.clock.sleep(0.01)
            with self._lock:
                self._drain_wait.discard(chat_id)
            # The worker has exited (or the wait timed out): the queue
            # can be delivered now.
            self._drain(chat_id)

        thread = threading.Thread(target=wait_and_drain,
                                  name="ralphman-watch-drain-%s" % chat_id,
                                  daemon=True)
        # Test seam: ``drain_thread_factory`` (set by a test base)
        # replaces the thread object so shutdown can join the drain.
        factory = getattr(self, "drain_thread_factory", None)
        if factory is not None:
            thread = factory(wait_and_drain, thread.name, thread.daemon)
        with self._lock:
            self._drain_threads.add(thread)
        thread.start()

    def _join_drain_threads(self, timeout: float = 0.0) -> int:
        """Best-effort join of the spawned drain threads.

        Returns the number of drain threads still alive after the
        (bounded) joins. ``stop()`` calls this after the consumer
        thread's bounded drain: a drain thread outliving shutdown
        would keep writing to the chat store while the caller tears
        it down. A drain still alive is logged, never raised —
        shutdown must never block on it.
        """
        with self._lock:
            threads = list(self._drain_threads)
            self._drain_threads.clear()
        still_alive = 0
        for thread in threads:
            if thread.is_alive():  # a never-started thread cannot be joined
                thread.join(timeout)
                if thread.is_alive():
                    still_alive += 1
        if still_alive:
            log = self._log()
            if log is not None:
                log.warning(
                    "watch dispatcher: %d drain thread(s) still running "
                    "after shutdown; abandoning them (daemon threads, "
                    "they exit on their own)", still_alive)
        return still_alive
