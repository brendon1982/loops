"""Fail-fast guardrail for leaked ChatStore flush-timer threads.

Every ``ChatStore`` starts a daemon thread (``chat-store-flush``) whose
loop sleeps until the store is closed. A test that constructs a store
and never closes it leaves that thread ticking for the rest of the
process lifetime: it pins sqlite connections and temp dirs, and it
corrupts any later test that patches the global ``time`` module.

The parallel test runner isolates modules into separate processes, so
a cross-module tripwire cannot catch leaks — the guard must be
installed per module (same rule as ``shared/network_guard.py``). Each
store-constructing test module installs it next to the network guard::

    from ralphman.shared.chat_store_guard import setUpModule, tearDownModule

How it works
------------

``setUpModule`` wraps ``chats.ChatStore.__init__`` and
``chats.ChatStore.close``. Every store constructed while the guard is
installed is recorded together with the test that constructed it (the
test is resolved from the unittest stack when the store's flush timer
takes its first tick, via a hook in the timer loop). ``tearDownModule``
checks every recorded store:

* a store whose ``close()`` was never called is a leak — a failure is
  reported *by the leaking test*: unittest exposes the running result
  as a private global inside ``tearDownModule``'s frame, and the guard
  injects a synthetic failing test into it, so the module fails with a
  message naming the leaking test and store path;
* a closed store whose flush thread is somehow still alive is also a
  leak.

Stragglers are closed during the check so the process can exit
cleanly. The guard never weakens its own check: there is no
environment-variable escape hatch.

Rollout: installed in the chats test modules and the store-constructing
bases/helpers under ``ralphman/tests/`` (modules sharing a helper base
inherit the installation); see ``docs/chat-store-flush-guard.md``.
"""

import sys
import threading
import unittest

#: The wrapped class (resolved lazily in ``setUpModule``: the guard
#: module must import cleanly even where ``chats`` is not on sys.path
#: yet — the test module's sys.path setup runs before the import).
_StoreClass = None
_OrigInit = None
_OrigClose = None
_Active = False

#: store -> [test description, started event, closed flag].
#: The event is set when the flush timer's first tick runs, proving
#: the thread actually started; a store whose timer never started is
#: not a live-thread leak (close() on a never-started thread would
#: raise, and nothing is ticking).
_Records = {}
_RecordsLock = threading.Lock()

#: Saved originals of the patched ``unittest.case`` helpers while the
#: guard is installed (restored in ``tearDownModule``).
_OrigRun = None
_OrigOutcomeTest = None
_PatchedRun = None
_PatchedOutcomeTest = None
def _resolve_current_test():
    """Best-effort description of the test currently running.

    Walks the unittest machinery stack looking for the frame of
    ``TestCase.run``: it carries the running test case as ``self``
    and the bound test method as ``testMethod``. ``TestCase.run``
    also stashes the running case on the worker thread
    (``unittest_current_test``); a store constructed on a worker
    thread (off the stack) is attributed through that.
    """
    frame = sys._getframe(1)
    while frame is not None:
        if frame.f_code.co_name == "run" and frame.f_globals.get(
                "__name__") == "unittest.case":
            test_case = frame.f_locals.get("self")
            if isinstance(test_case, unittest.TestCase):
                method = frame.f_locals.get("testMethod")
                if method is not None:
                    return "%s.%s" % (test_case.__class__.__name__,
                                      test_case._testMethodName)
                return getattr(test_case, "id", lambda tc=test_case: repr(tc))()
        frame = frame.f_back
    current = getattr(threading.current_thread(), "unittest_current_test", None)
    if isinstance(current, unittest.TestCase):
        method = getattr(current, "_testMethodName", None)
        if method is not None:
            return "%s.%s" % (current.__class__.__name__, method)
        return getattr(current, "id", lambda: repr(current))()
    return "<unknown test>"


def _record_start(store):
    """Mark that the store's flush timer has started ticking."""
    with _RecordsLock:
        record = _Records.get(store)
    if record is not None:
        record[1].set()


class _GuardLeak:
    """One recorded guardrail violation (liveness read at report time)."""

    def __init__(self, test_desc, store, closed, note):
        self.test_desc = test_desc
        self.store = store
        self.closed = closed
        self.note = note

    def thread_alive(self):
        thread = getattr(self.store, "_flush_timer", None)
        return thread is not None and thread.is_alive()


def _patched_init(self, *args, **kwargs):
    """Recording wrapper for ``ChatStore.__init__``."""
    # Resolve the attribution HERE (a clean stack: __init__ frames,
    # never the flush timer's). Off-stack constructions (worker
    # threads) fall back to the thread attribute the ``run`` /
    # ``testPartExecutor`` patches stamp.
    test_desc = _resolve_current_test()
    with _RecordsLock:
        _Records[self] = [test_desc, threading.Event(), False]
    # The hook the flush-timer loop calls on its first tick (see
    # ``ralphman/chats/messages.py``). Setting it before the wrapped
    # __init__ starts the thread is race-free by construction.
    self._flush_timer_started_hook = lambda s=self: _record_start(s)
    _OrigInit(self, *args, **kwargs)


def _make_patched_close(orig_close):
    """Recording wrapper for ``ChatStore.close``.

    A miss recorded at construction time is never cleared: closing a
    store late (including through :func:`close_leaked_stores`) does not
    erase the fact that the test never closed it on its own.
    """
    def close(self):
        with _RecordsLock:
            record = _Records.get(self)
            if record is not None:
                record[2] = True
        return orig_close(self)
    return close


def _find_module_result():
    """Locate the running module's ``TestResult``.

    ``unittest.case._Outcome.testPartExecutor`` invokes the module
    ``tearDownModule`` hook from inside a ``with result:`` context, so
    while the hook runs every frame's ``result`` local on the way up
    the stack is the module's real ``TestResult`` (the synthetic leak
    test the guard injects carries a dummy one — those frames are
    skipped by starting the walk above this function's own frame).
    ``None`` when no result is on the stack (the guard was used
    outside unittest; the caller raises instead).
    """
    frame = sys._getframe(2)
    while frame is not None:
        result = frame.f_locals.get("result")
        if isinstance(result, unittest.TestResult):
            return result
        frame = frame.f_back
    return None


def _make_patched_run(orig_run):
    """``TestCase.run`` wrapper that tags worker threads with the case.

    ``unittest.case.TestCase.run`` already sets
    ``unittest_current_test`` on the current thread for subtests; the
    guard extends that to the running test method so a store
    constructed on a worker thread spawned during the test (consumer
    drain threads, turn workers) is attributed to the test, not to
    ``<unknown test>``.
    """
    def run(self, result=None):
        thread = threading.current_thread()
        prev = getattr(thread, "unittest_current_test", None)
        thread.unittest_current_test = self
        try:
            return orig_run(self, result)
        finally:
            thread.unittest_current_test = prev
    return run


def _make_patched_outcome_test(orig):
    """``_Outcome.testPartExecutor`` wrapper: enter/exit with the run patch.

    ``orig`` is the *undecorated* generator function (``__wrapped__``
    of the ``@contextmanager`` method): the wrapper calls it directly
    and re-decorates its own generator, so the context manager is
    entered exactly once per call.
    """
    import contextlib

    def testPartExecutor(self, test_case, *args, **kwargs):
        thread = threading.current_thread()
        if kwargs.get("subTest"):
            yield from orig(self, test_case, *args, **kwargs)
            return
        prev = getattr(thread, "unittest_current_test", None)
        thread.unittest_current_test = test_case
        try:
            yield from orig(self, test_case, *args, **kwargs)
        finally:
            thread.unittest_current_test = prev
    return contextlib.contextmanager(testPartExecutor)


def setUpModule():
    """Install the construction-recording wrappers (idempotent)."""
    global _StoreClass, _OrigInit, _OrigClose, _Active
    global _OrigRun, _OrigOutcomeTest, _PatchedRun, _PatchedOutcomeTest
    if _Active:
        return
    # Attribute worker-thread store constructions (off the unittest
    # stack) to the test that spawned them.
    import unittest.case as _case
    _OrigRun = _case.TestCase.run
    _PatchedRun = _make_patched_run(_OrigRun)
    _case.TestCase.run = _PatchedRun
    _OrigOutcomeTest = _case._Outcome.testPartExecutor
    _PatchedOutcomeTest = _make_patched_outcome_test(
        getattr(_OrigOutcomeTest, "__wrapped__", _OrigOutcomeTest))
    _case._Outcome.testPartExecutor = _PatchedOutcomeTest
    from ralphman.chats import ChatStore
    _StoreClass = ChatStore
    _OrigInit = ChatStore.__init__
    _OrigClose = ChatStore.close
    ChatStore.__init__ = _patched_init
    ChatStore.close = _make_patched_close(_OrigClose)
    _Active = True


def tearDownModule():
    """Check every recorded store and report leaks loudly (idempotent).

    Restores the wrappers, closes stragglers, then — when leaks remain
    — injects a synthetic failing test into the module's ``TestResult``
    naming each leaking store and the test that constructed it. When
    no result can be located (the guard was used outside unittest),
    raises ``AssertionError`` instead so the failure is never silent.
    """
    global _Active, _StoreClass
    if not _Active:
        return
    global _OrigRun, _OrigOutcomeTest
    _Active = False
    _StoreClass.__init__ = _OrigInit
    _StoreClass.close = _OrigClose
    _StoreClass = None
    import unittest.case as _case
    _case.TestCase.run = _OrigRun
    _case._Outcome.testPartExecutor = _OrigOutcomeTest
    _OrigRun = _OrigOutcomeTest = None

    with _RecordsLock:
        records = list(_Records.items())
        _Records.clear()

    # Straggler sweep FIRST: every store whose close() was never called
    # is closed now, so its flush thread exits before the verification
    # pass below reads liveness. The violation was already recorded at
    # sweep time (``_GuardLeak`` entries), so the sweep can never mask
    # it.
    leaks = []
    for store, (test_desc, _started, closed) in records:
        thread = getattr(store, "_flush_timer", None)
        if not closed:
            leaks.append(_GuardLeak(
                test_desc, store, closed=False,
                note="close() never called"))
            try:
                store.close()
            except Exception:  # noqa: BLE001 - diagnostic cleanup only
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    # Verification pass: a closed store whose flush thread outlived
    # close() (and every leak recorded by the sweep whose thread
    # somehow still ticks) is reported as a leak.
    for store, (test_desc, _started, closed) in records:
        thread = getattr(store, "_flush_timer", None)
        if thread is not None and thread.is_alive():
            leaks.append(_GuardLeak(
                test_desc, store, closed=closed,
                note=("close() called but the flush thread outlived it"
                      if closed else
                      "close() never called; thread still ticking after "
                      "the straggler sweep")))

    if not leaks:
        return

    lines = []
    for leak in leaks:
        lines.append(
            "  - store at %r constructed by %s; %s; flush thread %s"
            % (getattr(leak.store, "catalogue_path", "?"), leak.test_desc,
               leak.note,
               "STILL ALIVE" if leak.thread_alive() else "exited"))
    message = (
        "%d ChatStore instance(s) leaked: close() was never called (or "
        "the flush thread outlived close()). A leaked chat-store-flush "
        "thread keeps ticking for the rest of the process, pinning "
        "connections and temp dirs and corrupting tests that patch "
        "global time.\n%s"
        % (len(leaks), "\n".join(lines)))

    result = _find_module_result()

    if result is None:
        raise AssertionError(
            "chat-store-flush guard could not locate the unittest "
            "TestResult to report into (guard used outside unittest?).\n"
            + message)

    class _GuardLeakTest(unittest.TestCase):
        def test_chat_store_leak(self):  # noqa: D102 - fail loudly
            self.fail(message)

    # NOTE: pass the module's result explicitly — ``TestCase.run()``
    # without a result argument builds its own throwaway one and the
    # failure would vanish.
    _GuardLeakTest("test_chat_store_leak").run(result)


def leaked_stores():
    """The recorded stores whose ``close()`` has not run yet.

    Test bases that tear down module-level singletons (e.g. the turn
    manager) *after* their own store is closed can lazily construct a
    store through production code; the base calls this in its
    ``tearDown`` and closes the stragglers, keeping the module leak-free
    without weakening the guard. Returns ``(store, test_desc)`` pairs;
    only meaningful while the guard is installed.
    """
    with _RecordsLock:
        return [(store, record[0]) for store, record in _Records.items()
                if not record[2]]


def close_leaked_stores():
    """Close every recorded store whose ``close()`` has not run yet.

    Returns the number of stores closed. The guard's records are not
    cleared (only the sweep in ``tearDownModule`` reports and clears
    them), so a later ``tearDownModule`` still fails the module when a
    store was left unclosed at construction time — this only stops
    *threads* from outliving the test.
    """
    closed = 0
    for store, _ in leaked_stores():
        try:
            store.close()
            closed += 1
        except Exception:  # noqa: BLE001 - diagnostic cleanup only
            pass
    return closed


__all__ = [
    "close_leaked_stores",
    "leaked_stores",
    "setUpModule",
    "tearDownModule",
]
