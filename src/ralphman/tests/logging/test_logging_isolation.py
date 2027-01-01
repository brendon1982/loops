#!/usr/bin/env python3
"""Tests for test-suite logging isolation.

The production log (``data/server.log``) must never receive records
emitted by the test suite. Mechanism chosen: **redirect, don't
suppress** — tests that need logging configured point ``paths`` at a
temp data dir first, so ``paths.SERVER_LOG`` resolves inside the
throwaway dir; tests that need no logging simply never call
``setup_logging()``, and Python's ``logging.lastResort`` handler keeps
WARNING+ records visible on stderr so deliberate crash injections stay
diagnosable.

Covers:
* A deliberate-crash-style ``logger.error`` with no logging configured
  does not touch the production ``server.log``.
* ``logging.lastResort`` still emits WARNING+ to stderr when the root
  logger has no handlers (tests stay diagnosable).
* ``server.main()`` (as invoked by ``MainArgsTest``) leaves no root
  file handler pointing at the production log.

Run with:  python -m unittest ralphman.tests.logging.test_logging_isolation -v

DB-template classification (per test):
* ``ProductionLogUntouchedTest`` — ``configure()`` is incidental setup
  (the subject is that the production log stays untouched), so it runs
  on ``PathsTemplateMixin`` (the existing ``journal_mode="OFF"`` seam
  is the mixin default).
* ``ProductionLogUntouchedTest.test_unconfigured_logging_...``,
  ``LastResortVisibilityTest`` — no ``configure()`` at all; nothing to
  template (no databases built).
* ``ServerMainIsolationTest`` — the ``configure()`` happens *inside*
  ``server.main()``, which the test drives with real argv; the subject
  is precisely where main()'s own configure() lands its handlers, so
  the template seam cannot be injected there. Kept un-templated.
"""

import io
import logging
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.logging_setup  # noqa: E402
logging_setup = ralphman.logging_setup  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import PathsTemplateMixin  # noqa: E402

#: The production log path, captured at import time before any test
#: reconfigures ``paths``. This is the file the isolation protects.
PRODUCTION_SERVER_LOG = paths.SERVER_LOG


class _LoggingStateMixin:
    """Snapshot/restore the root logger, ``_configured`` flag, paths and
    ``threading.excepthook`` so no test leaks state into another."""

    def setUp(self):
        # ``PathsTemplateMixin`` sits earlier in the MRO of the
        # converting subclass and creates the per-test board copy that
        # its ``configure_paths()`` call needs; the other classes here
        # never call ``configure_paths()`` and never touch the copy.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        saved = {name: getattr(paths, name) for name in
                 ("DATA_DIR", "SERVER_LOG", "CHAT_DB_FILE",
                  "BOARD_DB_FILE",
                  "chat_store", "board_store", "settings_store")}
        saved_handlers = list(logging.getLogger().handlers)
        saved_level = logging.getLogger().level
        saved_flag = logging_setup._configured
        saved_excepthook = threading.excepthook

        def restore():
            # Close handlers installed during the test first so any
            # temp-dir log file is released before the dir is removed.
            for handler in list(logging.getLogger().handlers):
                if handler not in saved_handlers:
                    try:
                        handler.close()
                    except Exception:  # noqa: BLE001 - best-effort cleanup
                        pass
            for name, value in saved.items():
                setattr(paths, name, value)
            root = logging.getLogger()
            for handler in list(root.handlers):
                root.removeHandler(handler)
            for handler in saved_handlers:
                root.addHandler(handler)
            root.setLevel(saved_level)
            logging_setup._configured = saved_flag
            threading.excepthook = saved_excepthook
        self.addCleanup(restore)


class ProductionLogUntouchedTest(_LoggingStateMixin,
                                 PathsTemplateMixin, unittest.TestCase):
    """Deliberate-crash-style records must not reach the production log.

    ``configure()`` is incidental setup here (the subject is the log
    isolation), so the first test runs on the template harness; the
    second test never configures at all.
    """

    def test_error_record_does_not_touch_production_log(self):
        # Snapshot the production log before the test runs.
        before = None
        if os.path.exists(PRODUCTION_SERVER_LOG):
            with open(PRODUCTION_SERVER_LOG, "rb") as fh:
                before = fh.read()
        # Redirect logging into a temp data dir (the isolation mechanism):
        # even if a test configures logging, the file handler lands in
        # the throwaway dir, never the production one.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        logging_setup.reset_logging()
        logging_setup.setup_logging()
        # A deliberate crash injection, exactly like the ones in
        # test_subsystem_crash_logging.py / test_turns.py.
        logger = logging.getLogger("ralphman.test.isolation.boom")
        try:
            raise RuntimeError("worker exploded")
        except RuntimeError:
            logger.error("worker exploded", exc_info=True)
        for handler in logging.getLogger().handlers:
            handler.flush()
        # The record went to the temp-dir log, not the production one.
        with open(paths.SERVER_LOG, encoding="utf-8") as fh:
            self.assertIn("worker exploded", fh.read())
        # The production log is byte-for-byte unchanged.
        if before is None:
            self.assertFalse(os.path.exists(PRODUCTION_SERVER_LOG))
        else:
            with open(PRODUCTION_SERVER_LOG, "rb") as fh:
                self.assertEqual(fh.read(), before)

    def test_unconfigured_logging_writes_nothing_to_production_log(self):
        # With no logging configured at all (the normal test-suite
        # state), an error record must not create or grow the
        # production log.
        before = None
        if os.path.exists(PRODUCTION_SERVER_LOG):
            with open(PRODUCTION_SERVER_LOG, "rb") as fh:
                before = fh.read()
        logging_setup.reset_logging()
        logging.getLogger("ralphman.test.isolation.unconfigured").error(
            "deliberate crash injection")
        if before is None:
            self.assertFalse(os.path.exists(PRODUCTION_SERVER_LOG))
        else:
            with open(PRODUCTION_SERVER_LOG, "rb") as fh:
                self.assertEqual(fh.read(), before)


class LastResortVisibilityTest(_LoggingStateMixin, unittest.TestCase):
    """WARNING+ records must still reach stderr without a file handler."""

    def test_warning_reaches_stderr_via_last_resort(self):
        # Zero root handlers: logging.lastResort (a _StderrHandler at
        # WARNING) is the fallback, so deliberate crash injections stay
        # visible in test output even though nothing is configured.
        logging_setup.reset_logging()
        self.assertEqual(logging.getLogger().handlers, [])
        stderr = io.StringIO()
        with mock.patch.object(sys, "stderr", stderr):
            logging.getLogger("ralphman.test.isolation.lastresort").error(
                "hard crash")
        self.assertIn("hard crash", stderr.getvalue())

    def test_info_is_dropped_without_handlers(self):
        # INFO/DEBUG fall below lastResort's WARNING threshold: fine for
        # tests, and it proves the record was not silently routed to a
        # file handler.
        logging_setup.reset_logging()
        stderr = io.StringIO()
        with mock.patch.object(sys, "stderr", stderr):
            logging.getLogger("ralphman.test.isolation.quiet").info(
                "quiet info record")
        self.assertNotIn("quiet info record", stderr.getvalue())


class ServerMainIsolationTest(_LoggingStateMixin, unittest.TestCase):
    """server.main() must not leave a root handler on the production log.

    Mirrors what ``MainArgsTest`` does (it neutralizes setup_logging
    for the default-path test); this guards the invariant directly:
    after ``server.main()`` runs, no root handler may point at
    ``PRODUCTION_SERVER_LOG``.
    """

    def test_main_with_temp_data_dir_keeps_handler_off_production_log(self):
        import ralphman.processes as processes
        import ralphman.server as server

        saved_serve = server.RalphManServer
        saved_shutdown = processes.shutdown_all
        saved_sigterm = __import__("signal").getsignal(
            __import__("signal").SIGTERM)

        def restore():
            server.RalphManServer = saved_serve
            processes.shutdown_all = saved_shutdown
            __import__("signal").signal(__import__("signal").SIGTERM,
                                        saved_sigterm)
        self.addCleanup(restore)

        class FakeServer:
            def __init__(self, address, handler):
                pass

            def serve_forever(self):
                raise KeyboardInterrupt

        server.RalphManServer = FakeServer
        processes.shutdown_all = lambda: None
        old_argv = sys.argv
        sys.argv = ["server.py", "--root", self.tmpdir,
                    "--data-dir", os.path.join(self.tmpdir, "data")]
        try:
            server.main()
        finally:
            sys.argv = old_argv
        # Every root handler must point inside the temp dir, never at
        # the production log.
        for handler in logging.getLogger().handlers:
            base = getattr(handler, "baseFilename", None)
            if base is not None:
                self.assertNotEqual(os.path.abspath(base),
                                    os.path.abspath(PRODUCTION_SERVER_LOG))


if __name__ == "__main__":
    unittest.main()
