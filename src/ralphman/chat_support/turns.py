#!/usr/bin/env python3
"""Turn manager: at most one running chat turn per chat.

A turn runs on its own worker thread so the HTTP request that started it
can return immediately (202). Each turn owns a :class:`threading.Event`
cancel flag; :func:`stop_turn` sets it and the engine checks it between
steps (loop top, between tool calls) and kills in-flight tool
subprocesses.

Turn states: ``running | completed | cancelled | error``.

Shutdown drain (goal: drain chat turns before closing the chat store):
``shutdown_all()`` sets the module-level :data:`shutdown_event` before
cancelling turns, and every worker's cancel check is
``turn.cancel.is_set() or shutdown_event.is_set()`` (wired in
``chat_api.send_chat_message``), so a turn in flight is treated exactly
like a cancelled one. The drain itself stays bounded: ``wait_all`` gets
a few seconds, and if workers are still alive afterwards
``ChatStore.close()`` marks the store closed so any late write raises a
clear :class:`chats.ChatStoreClosedError` instead of hitting a closed
database (the worker catches it and logs).

Stdlib only.

Logging discipline: no exception is swallowed without a log
record — best-effort paths log at debug, unexpected failures log at
warning/error with ``exc_info=True``.
"""

from __future__ import annotations

import logging
import threading

from ralphman.shared.clock import get_clock

logger = logging.getLogger("ralphman.turns")

#: Set by ``processes.shutdown_all()`` before cancelling turns. Turn
#: workers treat it like cancellation (checked alongside ``turn.cancel``)
#: so no worker is mid-write when the chat store is closed.
shutdown_event = threading.Event()


class TurnBusyError(Exception):
    """Raised when a turn is already running for the chat."""


class Turn:
    """One chat turn: worker thread, cancel flag and state."""

    def __init__(self, chat_id: str):
        self.chat_id = chat_id
        self.cancel = threading.Event()
        self.state = "running"
        # The turn's in-flight mode ("thinking" / "executing"): the
        # engine reports the phase through the manager's
        # ``set_turn_mode`` seam so a chat opened mid-turn can show
        # the CURRENT mode from the getChat record. Display state:
        # reads/writes go through the manager's lock, and a
        # momentarily stale read is acceptable (the next phase event
        # corrects it).
        self.current_mode = "thinking"
        self.thread: threading.Thread | None = None
        self.error: str | None = None


class TurnManager:
    """Tracks the running turn per chat (at most one each)."""

    def __init__(self, stop_store=None):
        self._lock = threading.Lock()
        self._turns: dict[str, Turn] = {}
        self._completions: dict[str, list] = {}
        # The chat-level stop flag store: an injectable seam
        # exposing ``set_stop_flag`` / ``clear_stop_flag`` /
        # ``is_stop_set`` (the ChatStore surface). ``None`` resolves
        # lazily to the process-wide chat store (``paths.get_chat_store()``)
        # so merely importing this module never constructs the store.
        # The durable store is the single source of truth (an in-memory
        # mirror would go stale across processes sharing the DB).
        self._stop_store = stop_store

    # -- chat-level stop flag -------------------------------------------------

    def _resolve_stop_store(self):
        """The stop-flag store, resolved lazily (see ``__init__``)."""
        if self._stop_store is None:
            import ralphman.paths as paths
            self._stop_store = paths.get_chat_store()
        return self._stop_store

    def set_stop(self, chat_id: str) -> None:
        """Set the chat's durable stop flag (suppresses resume turns).

        Best-effort: a broken store write is logged, never raised —
        delivery suppression degrades to off rather than crashing the
        caller (the stop request itself still cancels the running turn).
        """
        try:
            self._resolve_stop_store().set_stop_flag(chat_id)
        except Exception:  # noqa: BLE001 - the stop must not crash the caller
            logger.warning("chat stop flag write failed for chat %s",
                           chat_id, exc_info=True)

    def clear_stop(self, chat_id: str) -> None:
        """Clear the chat's stop flag (explicit user action only)."""
        try:
            self._resolve_stop_store().clear_stop_flag(chat_id)
        except Exception:  # noqa: BLE001 - the in-memory flag still clears
            logger.warning("chat stop flag clear failed for chat %s",
                           chat_id, exc_info=True)

    def is_stop_set(self, chat_id: str) -> bool:
        """Whether the chat's stop flag is set (durable, restart-safe).

        The durable store is the single source of truth. A broken read
        does not raise: the answer degrades to False (delivery resumes
        rather than the dispatcher crashing on every fired subscription).
        """
        try:
            return bool(self._resolve_stop_store().is_stop_set(chat_id))
        except Exception:  # noqa: BLE001 - a broken read must not raise
            logger.warning("chat stop flag read failed for chat %s",
                           chat_id, exc_info=True)
            return False

    def on_complete(self, chat_id: str, callback) -> None:
        """Register ``callback(chat_id, turn)`` for the chat's next turn end.

        The callback fires when the chat's running worker finishes —
        regardless of the terminal state (``completed`` /
        ``cancelled`` / ``error``) — on the worker thread. Callbacks
        are one-shot: each fires at most once and is then removed.
        """
        with self._lock:
            self._completions.setdefault(chat_id, []).append(callback)

    def _fire_completions(self, chat_id: str, turn: Turn) -> None:
        """Invoke and clear the chat's completion callbacks (worker side)."""
        with self._lock:
            callbacks = self._completions.pop(chat_id, [])
        for callback in callbacks:
            try:
                callback(chat_id, turn)
            except BaseException:  # noqa: BLE001 - never crash the worker
                # The swallow stays, but the failure is logged
                # so a broken callback is diagnosable after the fact.
                logger.warning("turn completion callback failed for chat %s",
                               chat_id, exc_info=True)

    def start_turn(self, chat_id: str, run, on_error=None) -> Turn:
        """Spawn ``run(turn)`` on a worker thread for ``chat_id``.

        ``run`` receives the :class:`Turn` so it can check ``turn.cancel``
        and register in-flight subprocesses. Raises :class:`TurnBusyError`
        when a turn is already running for the chat.

        ``on_error(turn, message)`` is called when the worker catches an
        unexpected exception outside ``run``'s own handling, so the caller
        can publish a terminal event (e.g. ``turn_error`` on the bus) and
        the client is never left waiting for one.
        """
        with self._lock:
            current = self._turns.get(chat_id)
            if current is not None and current.state == "running":
                raise TurnBusyError("A turn is already running for this chat.")
            turn = Turn(chat_id)
            self._turns[chat_id] = turn

        def worker():
            try:
                run(turn)
            except BaseException as exc:  # noqa: BLE001 - reported via state
                # Keep the state/error behavior, but log the
                # full traceback — ``str(exc)`` alone loses it.
                logger.error("turn worker for chat %s crashed", chat_id,
                             exc_info=True)
                turn.error = str(exc) or exc.__class__.__name__
                turn.state = "error"
                # Publish a terminal event so clients are never left
                # waiting for one (the UI would otherwise stay stuck on
                # "Thinking..."). The caller supplies the publisher.
                if on_error is not None:
                    try:
                        on_error(turn, turn.error)
                    except BaseException:  # noqa: BLE001 - never crash worker
                        logger.warning(
                            "turn on_error publisher failed for chat %s",
                            chat_id, exc_info=True)
            finally:
                # Fire the chat's completion callbacks (the
                # watch dispatcher delivers queued notifications here)
                # regardless of the terminal state.
                self._fire_completions(chat_id, turn)

        thread = threading.Thread(target=worker, daemon=True,
                                  name="chat-turn-%s" % chat_id)
        turn.thread = thread
        thread.start()
        return turn

    def stop_turn(self, chat_id: str) -> bool:
        """Request cancellation of the running turn. True if one was running."""
        with self._lock:
            turn = self._turns.get(chat_id)
        if turn is None or turn.state != "running":
            return False
        turn.cancel.set()
        return True

    def is_running(self, chat_id: str) -> bool:
        with self._lock:
            turn = self._turns.get(chat_id)
        return turn is not None and turn.state == "running"

    def set_turn_mode(self, chat_id: str, mode: str) -> None:
        """Record the running turn's in-flight mode (engine worker side).

        The engine calls this next to every ``turn_status`` emit so the
        mode is real manager state, not just an event. The write goes
        under ``self._lock``: it lands on the turn's worker thread and
        :meth:`current_mode` reads it on a request thread — the lock
        makes the handoff explicit rather than relying on
        attribute-assignment atomicity.
        """
        with self._lock:
            turn = self._turns.get(chat_id)
            if turn is not None and turn.state == "running":
                turn.current_mode = mode

    def current_mode(self, chat_id: str) -> str:
        """The running turn's in-flight mode; "thinking" when idle.

        Display state: no turn (or an unknown chat) answers the
        default, because a chat opened while idle shows the default
        mode until the next phase event.
        """
        with self._lock:
            turn = self._turns.get(chat_id)
            if turn is None or turn.state != "running":
                return "thinking"
            return turn.current_mode

    def get_turn(self, chat_id: str) -> Turn | None:
        with self._lock:
            return self._turns.get(chat_id)

    def running_chats(self) -> list[str]:
        with self._lock:
            return [cid for cid, t in self._turns.items() if t.state == "running"]

    def cancel_all(self) -> None:
        """Set the cancel flag on every running turn (server shutdown).

        Also sets the module-level :data:`shutdown_event` so turns that
        start after this call (or whose cancel flag was somehow missed)
        still observe the shutdown and stop at their next check.
        """
        shutdown_event.set()
        with self._lock:
            turns = [t for t in self._turns.values() if t.state == "running"]
        for turn in turns:
            turn.cancel.set()

    def wait_all(self, timeout: float = 10.0) -> int:
        """Join every running worker thread (bounded).

        Returns the number of worker threads that are still alive after
        the (bounded) wait, so the caller can log a warning. The timeout
        is applied per thread but the total is bounded by the number of
        workers times ``timeout``; shutdown passes a small timeout so the
        drain stays a few seconds.
        """
        with self._lock:
            threads = [t.thread for t in self._turns.values()
                       if t.thread is not None]
        # The deadline runs on the clock seam (``shared.clock``) so
        # tests can inject a virtual clock; under ``RealClock`` the
        # timing behaviour is byte-identical to direct ``time`` calls.
        clock = get_clock()
        deadline = clock.monotonic() + max(0.0, timeout)
        remaining = 0
        for thread in threads:
            if thread is threading.current_thread():
                continue
            # Share the timeout across all threads so the total drain
            # stays bounded even with several workers.
            thread.join(timeout=max(0.0, deadline - clock.monotonic()))
            if thread.is_alive():
                remaining += 1
        return remaining


# The process-wide manager used by the server.
manager = TurnManager()
