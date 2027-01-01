"""Shared fakes and pool harness for the browser resilience tests.

The resilience suite covers the connection-dead exception family
classifier, driver/pool healing, slot reaping, the session-level
retry seam, and the tool-boundary envelope. The fakes here are
intentionally shaped like the real Playwright objects: the dead
exception classes carry names from Playwright's family so the real
classifier path is exercised without importing Playwright (which is
optional at import time).
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "src" / "ralphman") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src" / "ralphman"))

from ralphman.shared.testing import FakeClock

from ralphman.browser.connhealth import is_connection_dead_error
from ralphman.browser.pool import BrowserPool


class TargetClosedError(Exception):
    """A stand-in named after Playwright's dead-connection family.

    The classifier matches by class name anywhere in the MRO, so a
    fake named like the real thing exercises the same code path.
    """


class ConnectionClosedError(Exception):
    """Stand-in for the driver-level connection-closed family."""


# -- fakes -----------------------------------------------------------------


class FakeProcess:
    """Warm Chromium stand-in with an advisory liveness hook."""

    def __init__(self, index: int) -> None:
        self.index = index
        self.closed = False
        self.connected = True
        self.contexts: list = []
        #: When set, new_context raises this exception instead.
        self.new_context_raises: Exception | None = None

    def is_connected(self) -> bool:
        return self.connected and not self.closed

    def new_context(self) -> "FakeContext":
        if self.new_context_raises is not None:
            raise self.new_context_raises
        if self.closed:
            raise RuntimeError("process is closed")
        context = FakeContext(len(self.contexts) + 1)
        self.contexts.append(context)
        return context

    def close(self) -> None:
        self.closed = True


class FakeContext:
    def __init__(self, index: int) -> None:
        self.index = index
        self.closed = False


class FakePlaywright:
    """Playwright driver stand-in; ``connected`` simulates the death."""

    def __init__(self, connected: bool = True) -> None:
        self.stop_calls = 0
        self.connected = connected

    def is_connected(self) -> bool:
        return self.connected

    def stop(self) -> None:
        self.stop_calls += 1


class FakeProcessFactory:
    def __init__(self) -> None:
        self.created: list = []
        self.launch_calls = 0

    def __call__(self, playwright) -> FakeProcess:
        self.launch_calls += 1
        proc = FakeProcess(self.launch_calls)
        self.created.append(proc)
        return proc


def make_pool(clock=None, **kwargs) -> tuple:
    """Build a pooled :class:`BrowserPool` wired entirely to fakes.

    Returns ``(pool, factory, clock, default_driver)``. An explicit
    ``playwright_factory`` kwarg (e.g. a heal-queue) wins; otherwise a
    fresh connected :class:`FakePlaywright` stands in for the driver.
    """
    clock = clock if clock is not None else FakeClock(start=1000.0)
    factory = FakeProcessFactory()
    driver_factory = kwargs.pop("playwright_factory", None)
    default_driver = FakePlaywright()
    if driver_factory is None:
        def driver_factory():
            return default_driver
    pool = BrowserPool(
        process_factory=factory,
        playwright_factory=driver_factory,
        clock=clock,
        **kwargs,
    )
    return pool, factory, clock, default_driver


def _counter_id_factory():
    counter = {"n": 0}

    def factory() -> str:
        counter["n"] += 1
        return "lease-%d" % counter["n"]

    return factory
