"""Self-tests for the leaked-ChatStore-flush-timer guardrail.

The guard's job is to fail the test that leaked a store. These tests
exercise its reporting path through real ``unittest`` runs: a
throwaway test module is generated in a temp dir and executed via
``TestLoader.loadTestsFromModule`` + ``TextTestRunner`` in-process.

Run with:  python -m unittest ralphman.shared.tests.test_chat_store_guard -v
"""

import importlib.util
import io
import os
import sys
import tempfile
import threading
import unittest

from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import network_guard  # noqa: F401 - installs the module guard
from ralphman.shared import chat_store_guard

#: A module that constructs one store per test and closes it (or not).
_MODULE_SRC = '''
import os
import sys
import tempfile
import threading
import unittest

from ralphman.shared import chat_store_guard
from ralphman.chats import ChatStore

setUpModule = chat_store_guard.setUpModule
tearDownModule = chat_store_guard.tearDownModule


class _ParkingClock:
    """A test clock that sleeps a bounded number of times, then parks.

    After the count is reached, every sleep blocks on a never-set
    gate for a short bounded wait, so the flush-timer thread is a
    real live thread (it does not make progress, but it stays alive
    while the store is open). The wait is bounded, not infinite: the
    loop still re-checks ``_closed`` each tick, so once the guard
    closes a straggler store its thread can exit — the guard's join
    then reaps it and no thread survives module teardown.
    """

    _gate = threading.Event()

    def __init__(self, count):
        self._count = count

    def sleep(self, seconds):
        if self._count > 0:
            self._count -= 1
            return
        self._gate.wait(0.02)


def _make_store(flush_interval=0.05):
    d = tempfile.mkdtemp()
    return ChatStore(catalogue_path=os.path.join(d, "cat.db"),
                     flush_interval=flush_interval)


class TestLeaker(unittest.TestCase):
    def test_leaks(self):
        # Block the flush timer's first tick so the guard's "started"
        # event never fires: the store stays a live-thread leak even
        # though its thread object exists (see the guard's docstring:
        # a store whose timer never started must still be reported).
        # Let the timer take a couple of real ticks, then park it on
        # the never-returning sleep: a live thread that never flushes.
        # A handful of real ticks, then the clock parks the timer
        # forever: a live thread no join can reap.
        store = _make_store()
        store._clock = _ParkingClock(5)  #__LEAK__

    def test_clean(self):
        _make_store().close()

    def test_also_leaks(self):
        store = _make_store()
        store._clock = _ParkingClock(5)  #__LEAK__


if __name__ == "__main__":
    unittest.main()
'''


def _run_guard_module(src, module_name):
    """Materialize ``src`` as a module and run it under a TextTestRunner.

    Returns ``(result, leaked_threads)`` where ``result`` is the
    runner's TestResult and ``leaked_threads`` is the list of
    ``chat-store-flush`` threads still alive afterwards.
    """
    d = tempfile.mkdtemp()
    path = os.path.join(d, module_name + ".py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(src)

    # Load the generated module by file location (importlib) instead of
    # a sys.path insert: the module is found without mutating the path.
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        suite = unittest.defaultTestLoader.loadTestsFromModule(module)
        before = {t.name + "#" + str(t.ident)
                  for t in threading.enumerate()}
        result = unittest.TextTestRunner(
            stream=io.StringIO()).run(suite)
        after = {t.name + "#" + str(t.ident)
                 for t in threading.enumerate() if t.name == "chat-store-flush"}
        return result, sorted(after - before)
    finally:
        sys.modules.pop(module_name, None)


class LeakIsReportedTest(unittest.TestCase):
    """A leaking module fails, with a message naming the leaker."""

    def test_leaks_fail_the_module(self):
        result, stragglers = _run_guard_module(
            _MODULE_SRC, "_chat_store_guard_demo_leak")
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(len(result.failures), 1,
                         "expected one synthetic failure naming all leaks")
        blob = "\n".join(tb for _, tb in result.failures)
        self.assertIn("ChatStore instance(s) leaked", blob)
        self.assertIn("test_leaks", blob)
        self.assertIn("test_also_leaks", blob)
        self.assertNotIn("test_clean", blob)
        # The guard closes stragglers so the process can exit.
        self.assertEqual(stragglers, [])


class CleanModulePassesTest(unittest.TestCase):
    """A module that closes every store passes untouched."""

    def test_clean_module_is_ok(self):
        # Rewrite every marked leak line into a proper close(); str
        # .replace hits both demo leakers, so the variant is clean.
        src = _MODULE_SRC.replace(
            "store._clock = _ParkingClock(5)  #__LEAK__",
            "store.close()")
        assert "#__LEAK__" not in src, "leak marker must exist to rewrite"
        result, stragglers = _run_guard_module(
            src, "_chat_store_guard_demo_clean")
        self.assertTrue(result.wasSuccessful(),
                        "clean module must not fail: %r" % (result.failures,))
        self.assertEqual(result.failures, [])
        self.assertEqual(stragglers, [])


class ClosedButAliveTest(unittest.TestCase):
    """A store whose flush thread outlived close() is still reported."""

    def test_closed_but_alive_store_is_a_leak(self):
        import ralphman.shared.chat_store_guard as g
        from ralphman.chats import ChatStore

        class _StubThread:
            """A flush thread that never exits, however it is joined."""

            def is_alive(self):
                return True

            def join(self, timeout=None):
                pass

        d = tempfile.mkdtemp()
        store = ChatStore(catalogue_path=os.path.join(d, "cat.db"))
        real_timer = store._flush_timer
        store._flush_timer = _StubThread()
        store.close()
        # A TestResult we control: the guard injects the synthetic
        # leak failure into it instead of the self-test's own result.
        result = unittest.TestResult()
        orig_find = g._find_module_result
        g._find_module_result = lambda: result
        try:
            with g._RecordsLock:
                g._Records[store] = ["some.test", threading.Event(), True]
            g.setUpModule()
            g.tearDownModule()
        finally:
            g._find_module_result = orig_find
            store._flush_timer = real_timer
            store.close()
            with g._RecordsLock:
                g._Records.clear()
            g._Active = False
            g._StoreClass = None
        self.assertFalse(result.wasSuccessful())
        blob = "\n".join(tb for _, tb in result.failures)
        self.assertIn("outlived close()", blob)
        self.assertIn("some.test", blob)


if __name__ == "__main__":
    unittest.main()
