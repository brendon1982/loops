#!/usr/bin/env python3
"""Failure-logging tests for the chat classifier.

The three ``print(..., file=sys.stderr)`` sites in ``chat_classifier``
were converted to module-logger records (the server does not capture
stderr, so the errors vanished from ``server.log``). These tests use
the handler-capture pattern (see
``test_chat_classifier.test_vanished_chat_logs_debug_and_returns_false``)
to assert each site emits the right record — and that the control flow
is unchanged: same return values, same retry behaviour, same claim
semantics (logging never changes control flow).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_classifier_logging -v
"""

import logging
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

# Per-module guards (network + chat-store flush + client tripwire),
# installed below. The tripwire is the invariant "nothing in a
# service-layer test reaches a real model call": the classifier runs
# against the ``_test_chat_fn`` seam, so a seam miss must fail loudly
# instead of issuing an HTTP call to a real inference engine.
from ralphman.shared import (  # noqa: E402
    chat_store_guard,
    client_tripwire,
    network_guard,
)


def setUpModule():
    """Install every per-module guard (see the comment above the import)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()
    client_tripwire.setUpModule()


def tearDownModule():
    """Uninstall every per-module guard; the store guard reports leaks."""
    client_tripwire.tearDownModule()
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811

from ralphman.consumers import chat as chat_consumer  # noqa: E402
# ``consumers.chat`` imports the package-qualified
# ``ralphman.chat_support.chat_classifier``
# (the same dual-import pattern ``test_chat_classifier.py`` documents);
# alias it so the ``_test_chat_fn`` seam below reaches the module under
# test.
chat_classifier = chat_consumer.chat_classifier  # noqa: E402

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
from db_template import PathsTemplateMixin  # noqa: E402

# ``chat_classifier`` publishes via the dual-import pattern (prefer the
# package-qualified ``ralphman.events_log``); the two module objects have
# separate ``_default_log`` globals, so the guard must set both.
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402


def _capture_records(fn):
    """Run ``fn`` with a handler attached; return ``(result, records)``.

    The module logger's effective level would filter
    DEBUG before the handler sees it, so drop it to DEBUG for the
    duration and restore afterwards.
    """
    records = []

    class _Collector(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger_obj = logging.getLogger("ralphman.chat-classifier")
    collector = _Collector()
    logger_obj.addHandler(collector)
    original_level = logger_obj.level
    logger_obj.setLevel(logging.DEBUG)
    try:
        result = fn()
    finally:
        logger_obj.removeHandler(collector)
        logger_obj.setLevel(original_level)
    return result, records


class ChatClassifierLoggingTest(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/support/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint. The shared harness
        # (db_template.PathsTemplateMixin) builds one pre-migrated
        # board template per class; ``configure_paths()`` runs
        # ``paths.configure()`` with the same seam and swaps in a
        # store opened over a copy of the template.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None
        # Guard: any durable publish must land in the throwaway board db,
        # never the real data/board.db (GOAL.md test-isolation rule).
        self.log = events_log.EventLog(paths.BOARD_DB_FILE)
        events_log.set_default_log(self.log)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        chat_classifier._test_chat_fn = self._orig_classify_fn
        # Capture the configured store BEFORE the snapshot restore
        # overwrites ``paths``: the restore swaps the temp store out,
        # and an unclosed store leaks its flush timer (the
        # chat-store-flush guard fails the module otherwise).
        store = paths.chat_store
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_classification_failure_logs_error_with_traceback(self):
        """A failing ``chat_fn`` produces an ERROR record with
        the chat id and traceback; ``classify_chat`` still returns False."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")

        def failing_chat(base_url, api_key, model, messages, tools, **kwargs):
            raise RuntimeError("model exploded")

        def run():
            return chat_classifier.classify_chat(store, chat_id, {},
                                                 chat_fn=failing_chat)

        result, records = _capture_records(run)
        self.assertFalse(result)
        errors = [r for r in records if r.levelno == logging.ERROR]
        self.assertEqual(len(errors), 1)
        self.assertIn(chat_id, errors[0].getMessage())
        # The full traceback must reach the log (this is the
        # site that was hiding the real cause).
        self.assertIsNotNone(errors[0].exc_info)
        self.assertTrue(
            "model exploded" in logging.Formatter().format(errors[0]))

    def test_empty_title_logs_warning_and_returns_false(self):
        """An empty-title reply produces a WARNING record and
        returns False (the consumer retries, so not error-level)."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")

        def empty_chat(base_url, api_key, model, messages, tools, **kwargs):
            return {"content": "   "}

        def run():
            return chat_classifier.classify_chat(store, chat_id, {},
                                                 chat_fn=empty_chat)

        result, records = _capture_records(run)
        self.assertFalse(result)
        warnings = [r for r in records if r.levelno == logging.WARNING]
        self.assertEqual(len(warnings), 1)
        self.assertIn(chat_id, warnings[0].getMessage())
        self.assertIn("empty title", warnings[0].getMessage())

    def test_vanished_chat_is_terminal_not_error(self):
        """A chat deleted mid-classification raises the terminal
        ``ChatClassificationGone`` (no ERROR traceback), logs at
        debug, and never reaches the model call."""
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.add_message(chat_id, "user", "hello")
        store.delete_chat(chat_id)
        calls = []

        def failing_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(1)
            return {"content": "Whatever"}

        records = []

        class _Collector(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger_obj = logging.getLogger("ralphman.chat-classifier")
        collector = _Collector()
        logger_obj.addHandler(collector)
        original_level = logger_obj.level
        logger_obj.setLevel(logging.DEBUG)
        try:
            with self.assertRaises(
                    chat_classifier.ChatClassificationGone):
                chat_classifier.classify_chat(store, chat_id, {},
                                              chat_fn=failing_chat)
        finally:
            logger_obj.removeHandler(collector)
            logger_obj.setLevel(original_level)
        # The model call is never made: the store's existence check
        # fails before the one-shot call.
        self.assertEqual(calls, [])
        errors = [r for r in records if r.levelno == logging.ERROR]
        self.assertEqual(errors, [])
        debugs = [r for r in records if r.levelno == logging.DEBUG]
        self.assertTrue(any(chat_id in r.getMessage() for r in debugs))

    def test_missing_chat_detection_survives_dual_import(self):
        """``is_chat_missing_error`` matches by class name so the
        package-qualified and top-level copies of the exception are
        both recognised (the dual-import pattern)."""
        from ralphman.chats.base import ChatNotFoundError as TopLevel
        self.assertTrue(
            chat_classifier.is_chat_missing_error(TopLevel("gone")))
        # Any other exception type is not a chat-absence signal.
        self.assertFalse(
            chat_classifier.is_chat_missing_error(RuntimeError("x")))

    def test_failing_claim_release_logs_debug(self):
        """A failing claim release produces a DEBUG record
        (deliberate best-effort fallback, logging discipline)."""
        class _BrokenStore:
            def _catalogue(self):
                raise RuntimeError("catalogue gone")

        def run():
            chat_classifier.release_claim(_BrokenStore(), "chat-42")

        _, records = _capture_records(run)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].levelno, logging.DEBUG)
        self.assertIn("chat-42", records[0].getMessage())
        self.assertIsNotNone(records[0].exc_info)


if __name__ == "__main__":
    unittest.main()
