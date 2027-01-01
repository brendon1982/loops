#!/usr/bin/env python3
"""``threading.excepthook`` recorder for tests with deliberately
crashing service threads.

Some subsystem threads follow the *log-and-reraise* crash policy: a
``BaseException`` escape from the loop is logged at critical level and
then re-raised, so the thread dies (the scheduler's top-level guard and
the coordinator's housekeeping loop both do this on purpose — the
death is the visibility mechanism; see the ``ralphman/scheduler`` package and
``ralphman/coordinator/core.py``). In production the server installs
``logging_setup.install_excepthook()``, which records every escape on
the ``ralphman.excepthook`` logger. The tests never install a hook, so
the escape reaches Python's default ``threading.excepthook`` — which
pytest turns into a ``PytestUnhandledThreadExceptionWarning``,
misattributed to whatever test happens to be running when the thread
dies.

This helper gives the crashing-service tests the production contract's
test-side equivalent: install a recorder hook that captures the escape
*and* verifies the critical record naming the crash was emitted, so
the intended crash path stays fully verified while the default hook
never fires.

Usage::

    with recording_excepthook(test_case, "ralphman.scheduler",
                              "scheduler thread died"):
        scheduler.start()
        self.assertTrue(_wait_until(lambda: not scheduler.is_running))

How the record check works: ``assertLogs`` detaches the logger's
handlers and attaches its own capture, so a hook-side check cannot see
those records. Instead the helper wraps the logger's ``handle`` method
for the duration of the block and collects every record it sees; on
exit it asserts (a) at least one escape reached the hook and (b) the
expected logger emitted a CRITICAL record containing the fragment.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
class RecordedThreadException:
    """One escape captured by :func:`recording_excepthook`."""

    def __init__(self, thread, exc_type, exc_value, exc_traceback):
        self.thread = thread
        self.exc_type = exc_type
        self.exc_value = exc_value
        self.exc_traceback = exc_traceback


class ExcepthookRecorder:
    """Records every exception that escapes a thread target.

    Mirrors the production hook's shape: each escape is captured and
    logged at critical level on ``record_logger`` (default
    ``"ralphman.excepthook"`` — the logger
    ``ralphman/logging_setup.install_excepthook`` uses in production).
    The hook never raises.
    """

    def __init__(self, record_logger="ralphman.excepthook"):
        self.records = []
        self.record_logger = record_logger
        self._previous = None

    def __call__(self, args):
        record = RecordedThreadException(
            getattr(args, "thread", None),
            args.exc_type, args.exc_value, args.exc_traceback)
        self.records.append(record)
        logger = logging.getLogger(self.record_logger)
        logger.critical(
            "unhandled exception in thread %s",
            getattr(record.thread, "name", "?"),
            exc_info=(record.exc_type, record.exc_value,
                      record.exc_traceback))

    def install(self):
        self._previous = threading.excepthook
        threading.excepthook = self

    def uninstall(self):
        if self._previous is not None:
            threading.excepthook = self._previous
            self._previous = None


class _RecordTap:
    """Wraps ``logger.handle`` and collects emitted record messages.

    ``assertLogs`` swaps the logger's handlers, so a handler-side
    capture would miss the records; wrapping ``handle`` sees every
    record the logger processes, including the ones ``assertLogs``
    captures.
    """

    def __init__(self, logger):
        self._logger = logger
        self._original = logger.handle
        self.messages = []

    def _handle(self, record):
        self.messages.append(record.getMessage())
        return self._original(record)

    def install(self):
        self._logger.handle = self._handle

    def uninstall(self):
        self._logger.handle = self._original

    def saw_critical(self, fragment):
        """True if any collected record text contains ``fragment``.

        Message text only: the callers pair this with level-specific
        ``assertLogs`` blocks that already prove the level.
        """
        return any(fragment in m for m in self.messages)


@contextmanager
def recording_excepthook(test_case, expected_logger=None,
                         expected_fragment=None):
    """Install the recorder; on exit assert escape + critical record.

    ``test_case`` is the owning ``unittest.TestCase`` (the assertions
    run against it). When ``expected_logger`` and ``expected_fragment``
    are given, the exit check additionally asserts that logger emitted
    a record containing the fragment — the production contract is that
    the critical record names the crash before the thread dies.
    """
    recorder = ExcepthookRecorder()
    recorder.install()
    tap = None
    if expected_logger is not None:
        tap = _RecordTap(logging.getLogger(expected_logger))
        tap.install()
    try:
        yield recorder
    finally:
        try:
            test_case.assertTrue(
                recorder.records, "expected a thread escape to be recorded")
            if tap is not None:
                test_case.assertTrue(
                    tap.saw_critical(expected_fragment),
                    "expected %s to log a record containing %r"
                    % (expected_logger, expected_fragment))
        finally:
            if tap is not None:
                tap.uninstall()
            recorder.uninstall()
