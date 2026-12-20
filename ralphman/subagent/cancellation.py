#!/usr/bin/env python3
"""Per-run cancellation events for the subagent worker.

The runner observes its ``cancel_event`` at loop and tool boundaries
(a set event kills in-flight ``run_command`` subprocess trees via the
registry's ``cancel_check``). The worker's default event is SHARED
across jobs — right for a whole-worker shutdown, wrong for cancelling
ONE run of a parked batch: a shared set event would also end every
later job the queue hands out.

This module gives the worker a per-run registry of events:
``register(run_id)`` hands out (and remembers) the event for one run,
``cancel(run_id)`` sets just that run's event, ``unregister(run_id)``
drops it when the run ends. A shared fallback event
(``fallback``, ``cancel_all``) covers every run at once and keeps the
whole-worker shutdown semantics; either signal reaches the running
run (the worker polls both and passes a composite event to the runner).

The production singleton (:data:`cancellation`) is what the chat-stop
endpoint reaches through; tests inject their own registry (or plain
events) into the worker so no global state is touched.
"""

from __future__ import annotations

import threading


class SubagentCancellation:
    """A registry of per-run cancel events with a shared fallback."""

    def __init__(self, fallback: threading.Event | None = None):
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._fallback = fallback or threading.Event()

    def register(self, run_id: str) -> threading.Event:
        """Return the event for ``run_id``, creating it when new.

        The worker calls this before executing a job; cancelling
        before the run starts is still honoured — the event stays
        registered until the run ends, and a run whose event is
        already set ends cancelled.
        """
        with self._lock:
            return self._events.setdefault(str(run_id),
                                           threading.Event())

    def unregister(self, run_id: str) -> None:
        """Forget ``run_id`` (the run reached a terminal status)."""
        with self._lock:
            self._events.pop(str(run_id), None)

    def cancel(self, run_id: str) -> None:
        """Signal ONE run's cancel event (registered or pending)."""
        self.register(run_id).set()

    def cancel_all(self) -> None:
        """Signal every registered event AND the shared fallback."""
        with self._lock:
            events = list(self._events.values())
        for event in events:
            event.set()
        self._fallback.set()

    @property
    def fallback(self) -> threading.Event:
        """The shared event: set cancels every run, new or future."""
        return self._fallback


#: The production registry the chat-stop endpoint cancels through.
cancellation = SubagentCancellation()
