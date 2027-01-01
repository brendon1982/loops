#!/usr/bin/env python3
"""Tests for the server logging setup.

Covers:
* ``setup_logging()`` writes a record to ``paths.SERVER_LOG``.
* Calling it twice does not duplicate handlers.
* Every record (INFO and above) also reaches stderr: the console
  mirrors the full log stream, the file is the durable record.

Run with:  python -m unittest ralphman.tests.logging.test_logging_setup -v

DB-template classification: in every test here, ``paths.configure()`` is
incidental setup (the subject is log-file location and handler
behaviour, never the configure() path resolution), so the module runs on
the ``PathsTemplateMixin`` harness with the module's existing
``journal_mode="OFF"`` seam. ``template_journal_mode`` stays at the
mixin default ("OFF") — the same value configure() received before.
"""

import io
import logging
import os
import shutil
import sys
import tempfile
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


class SetupLoggingTest(PathsTemplateMixin, unittest.TestCase):
    # ``journal_mode="OFF"`` seam preserved: the mixin default is "OFF",
    # exactly what configure() received before.

    def setUp(self):
        # Template harness: creates the per-test board copy that
        # ``configure_paths()`` seeds into the configured data dir.
        super().setUp()
        # Fresh temp data dir per test; restore the real paths and the
        # root logger afterwards so no test leaks state into another.
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        saved = {name: getattr(paths, name) for name in
                 ("DATA_DIR", "SERVER_LOG", "CHAT_DB_FILE",
                  "BOARD_DB_FILE",
                  "chat_store", "board_store", "settings_store")}
        saved_handlers = list(logging.getLogger().handlers)
        saved_level = logging.getLogger().level
        saved_flag = logging_setup._configured

        def restore():
            # Close handlers installed by setup_logging first so the
            # temp-dir log file is released before the dir is removed.
            for handler in list(logging.getLogger().handlers):
                if handler not in saved_handlers:
                    try:
                        handler.close()
                    except Exception:  # noqa: BLE001 - best effort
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
        self.addCleanup(restore)

        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        logging_setup.reset_logging()

    def test_setup_writes_record_to_server_log(self):
        logging_setup.setup_logging()
        logging.getLogger("test.logging_setup").info("hello from logging setup")
        for handler in logging.getLogger().handlers:
            handler.flush()
        with open(paths.SERVER_LOG, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("hello from logging setup", content)
        # The record carries timestamp, level and logger name.
        self.assertIn("INFO", content)
        self.assertIn("test.logging_setup", content)

    def test_setup_is_idempotent(self):
        logging_setup.setup_logging()
        handlers_after_first = len(logging.getLogger().handlers)
        logging_setup.setup_logging()
        self.assertEqual(len(logging.getLogger().handlers),
                         handlers_after_first)

    def test_warning_reaches_stderr(self):
        stderr = io.StringIO()
        with mock.patch.object(sys, "stderr", stderr):
            logging_setup.setup_logging()
            logging.getLogger("test.logging_setup.warn").warning("careful")
            for handler in logging.getLogger().handlers:
                handler.flush()
        self.assertIn("careful", stderr.getvalue())

    def test_info_reaches_stderr_too(self):
        # The console mirrors the full stream: INFO records go to the
        # file AND the console, not WARNING+ only.
        stderr = io.StringIO()
        with mock.patch.object(sys, "stderr", stderr):
            logging_setup.setup_logging()
            logging.getLogger("test.logging_setup.info").info("loud on console")
            for handler in logging.getLogger().handlers:
                handler.flush()
        self.assertIn("loud on console", stderr.getvalue())
        # ... and it still reaches the file.
        with open(paths.SERVER_LOG, encoding="utf-8") as fh:
            self.assertIn("loud on console", fh.read())

    def test_server_log_path_follows_configure(self):
        self.assertEqual(
            paths.SERVER_LOG,
            os.path.join(paths.DATA_DIR, "server.log"))


if __name__ == "__main__":
    unittest.main()
