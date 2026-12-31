"""Shared test utilities reachable from both ``shared`` and ``ralphman`` test suites.

Location rationale
------------------
``ralphman`` tests import from ``shared`` freely (the dependency is
one-way), and the shared tree already carries a test utility in
``shared/network_guard.py``. ``FakeClock`` is needed by whichever suite
first migrates a module to the clock seam, so it lives here rather than
inside one suite's ``tests/`` folder.

The clock protocol itself (``Clock`` / ``RealClock``) is in
``shared.clock``; this module holds only test doubles.
"""

from __future__ import annotations

import threading

from shared.clock import Clock

__all__ = ["FakeClock"]


class FakeClock(Clock):
    """Virtual clock for tests: time only moves via :meth:`advance`.

    ``sleep()`` returns instantly and records the requested duration so
    tests can assert on "waited at least X" without actually waiting.
    ``now()`` and ``monotonic()`` share the same virtual time base.

    Thread safety
    -------------
    All state is guarded by a lock. Flush/poll threads may call
    ``sleep()`` / ``now()`` / ``monotonic()`` concurrently while the
    test body calls :meth:`advance`; the lock keeps reads and writes
    consistent. ``monotonic()`` and ``now()`` take one snapshot per
    call so a concurrent ``advance`` cannot split a reading.

    Note the protocol is minimal by design: ``advance()`` is part of
    this test double only, never of the production :class:`Clock`.
    """

    def __init__(self, start: float = 0.0) -> None:
        self._lock = threading.Lock()
        self._now = float(start)
        self.sleeps: list[float] = []
        #: Condition signalled (notify_all) whenever virtual time
        #: moves. Waiting code under test should hold this condition
        #: and wait on it with a timeout, so a test's ``advance()``
        #: wakes waiters deterministically instead of them sleeping
        #: in real time. Edge-free by construction: every advance
        #: notifies, so no waiter parks on a missed signal.
        self.changed = threading.Condition()
        with self.changed:
            self.changed.notify_all()

    # -- Clock protocol ------------------------------------------------

    def now(self) -> float:
        with self._lock:
            return self._now

    def monotonic(self) -> float:
        with self._lock:
            return self._now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.sleeps.append(float(seconds))

    def wake(self) -> None:
        """Signal :attr:`changed` to release every parked waiter."""
        with self.changed:
            self.changed.notify_all()

    # -- test helpers ----------------------------------------------------

    def advance(self, seconds: float) -> None:
        """Move the virtual clock forward by ``seconds``."""
        if seconds < 0:
            raise ValueError("FakeClock cannot go back in time")
        with self._lock:
            self._now += float(seconds)
        self.wake()

    def total_slept(self) -> float:
        """Sum of every duration passed to :meth:`sleep` so far."""
        with self._lock:
            return sum(self.sleeps)

    def waited_at_least(self, seconds: float) -> bool:
        """True if the recorded sleeps total at least ``seconds``."""
        with self._lock:
            return sum(self.sleeps) >= seconds
