#!/usr/bin/env python3
"""Tests for the global thread excepthook.

Covers:
* A thread whose target raises produces a CRITICAL log record that
  contains the thread name and the exception type/message.
* The hook does not re-raise: the thread still dies quietly from
  Python's perspective (the hook is a logger, not a rescue).
* The hook never raises itself, even with a broken logger.

Run with:  python -m unittest ralphman.tests.server.test_excepthook -v
"""

import logging
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.logging_setup  # noqa: E402
logging_setup = ralphman.logging_setup  # noqa: F811


class InstallExcepthookTest(unittest.TestCase):
    def setUp(self):
        saved_hook = threading.excepthook
        saved_handlers = list(logging.getLogger().handlers)
        saved_level = logging.getLogger().level

        def restore():
            threading.excepthook = saved_hook
            root = logging.getLogger()
            for handler in list(root.handlers):
                root.removeHandler(handler)
            for handler in saved_handlers:
                root.addHandler(handler)
            root.setLevel(saved_level)
        self.addCleanup(restore)

    def test_crashing_thread_is_logged_with_name_and_exception(self):
        logging_setup.install_excepthook()
        boom = RuntimeError("scheduler exploded")
        done = threading.Event()

        def target():
            try:
                raise boom
            finally:
                done.set()

        with self.assertLogs("ralphman.excepthook", level="CRITICAL") as cap:
            t = threading.Thread(target=target, name="ralphman-scheduler")
            t.start()
            done.wait(timeout=5)
            t.join(timeout=5)
        self.assertTrue(done.is_set())
        self.assertFalse(t.is_alive())
        joined = "\n".join(cap.output)
        self.assertIn("ralphman-scheduler", joined)
        self.assertIn("RuntimeError", joined)
        self.assertIn("scheduler exploded", joined)
        # Full traceback is attached, not just the message.
        self.assertIn("Traceback", joined)

    def test_hook_does_not_reraise(self):
        # The hook is a logger, not a rescue: the thread must die
        # quietly. If the hook re-raised, threading would print the
        # exception again via its fallback path and the test process
        # would show noise; here we assert the thread simply ends.
        logging_setup.install_excepthook()
        finished = threading.Event()

        def target():
            raise ValueError("quiet death")

        def wrapper():
            try:
                target()
            finally:
                finished.set()

        with self.assertLogs("ralphman.excepthook", level="CRITICAL"):
            t = threading.Thread(target=wrapper, name="ralphman-loop")
            t.start()
            t.join(timeout=5)
        self.assertTrue(finished.is_set())
        self.assertFalse(t.is_alive())

    def test_hook_never_raises_with_broken_logger(self):
        logging_setup.install_excepthook()
        hook = threading.excepthook

        class BrokenLogger:
            def critical(self, *args, **kwargs):
                raise OSError("logger is on fire")

        saved = logging.getLogger
        logging.getLogger = lambda name="ROOT": BrokenLogger()
        try:
            # Must not raise, even though the logger itself explodes.
            hook(threading.ExceptHookArgs(
                (ValueError, ValueError("x"), None, None)))
        finally:
            logging.getLogger = saved

    def test_hook_handles_thread_without_name(self):
        logging_setup.install_excepthook()
        hook = threading.excepthook

        class Nameless:
            name = property(lambda self: (_ for _ in ()).throw(AttributeError()))

        with self.assertLogs("ralphman.excepthook", level="CRITICAL") as cap:
            hook(threading.ExceptHookArgs(
                (KeyError, KeyError("missing"), None, Nameless())))
        self.assertIn("?", "\n".join(cap.output))


if __name__ == "__main__":
    unittest.main()
