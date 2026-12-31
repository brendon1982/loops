"""The pool's blocking-wait primitive: ``Waiter``.

Wraps a condition over the pool's lock so acquire's deadline loop can
park BETWEEN rounds without holding the lock. Waits are sliced in
real time (at most ``_WAIT_SLICE_SECONDS`` per round), so the
caller's deadline stays authoritative even if a wake is missed --
the waiter only ever makes progress *visible*, never extended.

Tests inject a ``wake`` callable (typically ``FakeClock.wake``) so
``advance()`` releases parked rounds deterministically.
"""

from __future__ import annotations

import threading

__all__ = ["Waiter"]

#: Upper bound on a single ``Waiter.wait`` round; the caller's
#: deadline loop re-checks the bound after each round, so a missed or
#: empty wake costs at most one slice.
WAIT_SLICE_SECONDS = 0.25


class Waiter:
    """Bounded blocking wait for the pool's acquire/release handshake.

    Wraps a private condition over the pool's lock; rounds park
    WITHOUT holding it and wait at most ``WAIT_SLICE_SECONDS``, so
    the caller's deadline loop stays authoritative. Tests inject a
    ``wake`` callable (typically ``FakeClock.wake``) so ``advance()``
    releases parked rounds deterministically.
    """

    def __init__(
        self,
        wake=None,
        lock: threading.Lock | None = None,
    ) -> None:
        self._wake = wake
        self._cond = threading.Condition(lock)

    def wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        slice_seconds = min(float(seconds), WAIT_SLICE_SECONDS)
        with self._cond:
            self._cond.wait(slice_seconds)
        if self._wake is not None:
            self._wake()

    def notify_waiters(self) -> None:
        """Wake every parked wait round. Idempotent; safe from any thread."""
        with self._cond:
            self._cond.notify_all()
