"""Clock abstraction: wall clock, steady clock, and blocking sleep.

Why this module lives in ``shared/``
------------------------------------
Most production modules that call ``time`` today live under
``ralphman/``, with a smaller set under ``shared/``. The dependency
direction is one-way -- ``ralphman`` imports ``shared`` (138 modules)
and ``shared`` never imports ``ralphman`` -- so ``shared`` is the only
location both halves of the codebase can depend on without creating a
cycle. New callers should take a clock and default to :data:`RealClock`
(or construct one); tests inject a :class:`~shared.testing.FakeClock`.

The protocol
------------
Three primitives, nothing more::

    now()          wall-clock seconds since the epoch (time.time)
    monotonic()    steady seconds for measuring durations (time.monotonic)
    sleep(secs)    blocking wait (time.sleep)

The production protocol deliberately contains no ``advance()`` or
virtual-time machinery -- virtual time is a test concern and lives in
:class:`~shared.testing.FakeClock`, not here.

Behaviour is intentionally byte-identical to direct ``time`` calls:
:class:`RealClock` is a thin delegation layer, so migrating a module
from ``time.time()`` to ``clock.now()`` changes no observable
behaviour.
"""

from __future__ import annotations

import abc
import time
from typing import Optional

__all__ = ["Clock", "RealClock", "get_clock", "set_clock"]


class Clock(abc.ABC):
    """Minimal time interface: wall clock, steady clock, blocking sleep.

    Implementations must be safe to share across threads. ``RealClock``
    delegates to the standard library (already thread-safe); test
    doubles provide their own synchronisation.
    """

    @abc.abstractmethod
    def now(self) -> float:
        """Wall-clock seconds since the Unix epoch (like ``time.time``)."""

    @abc.abstractmethod
    def monotonic(self) -> float:
        """Steady clock seconds for measuring elapsed time (like
        ``time.monotonic``). Not related to ``now()``; unaffected by
        wall-clock adjustments."""

    @abc.abstractmethod
    def sleep(self, seconds: float) -> None:
        """Block for at least ``seconds`` (like ``time.sleep``)."""


class RealClock(Clock):
    """Production clock: thin delegation to the ``time`` module."""

    def now(self) -> float:
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


_real_clock: Optional[RealClock] = None


def get_clock() -> Clock:
    """Return the process-wide clock (a :class:`RealClock` by default).

    A single instance is lazily created and cached; ``RealClock``
    delegates straight to the ``time`` module and holds no state, so
    the caching is purely to avoid re-allocating.
    """
    global _real_clock
    if _real_clock is None:
        _real_clock = RealClock()
    return _real_clock


def set_clock(clock: Optional[Clock]) -> None:
    """Override the process-wide clock; pass ``None` to reset to default.

    Intended for tests and future seam-based migration of callers. Not
    thread-safe for concurrent reconfiguration -- call it during setup.
    """
    global _real_clock
    _real_clock = clock if clock is not None else RealClock()