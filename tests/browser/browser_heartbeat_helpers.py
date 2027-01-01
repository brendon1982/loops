"""Shared fakes for the browser heartbeat ticker tests.

Both ``test_browser_resilience.py`` and ``test_browser_health.py``
drive ``BrowserHeartbeatTicker`` and need the same stand-ins for the
liveness surface it reads:

* ``NullContext`` — a minimal connection stand-in (no-op context
  manager);
* ``BlockingLoopScheduler`` — a real ``Scheduler`` whose loop runner
  blocks until released, parked in the worker join for the whole
  duration of a fake goal loop. Starting one with a todo card is the
  exact condition that starved the old per-pass maintenance hook: the
  scheduler thread never returns to its pass loop, so a heartbeat
  published from it would go stale.

No Playwright, browser, network, or filesystem access happens here.
"""

import sys
import threading
from pathlib import Path

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)
_RALPHMAN_DIR = str(Path(__file__).resolve().parent.parent.parent
                 / "src" / "ralphman")
if _RALPHMAN_DIR not in sys.path:
    sys.path.insert(0, _RALPHMAN_DIR)


class NullContext:
    """A minimal connection stand-in: no-op context manager."""

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *exc):
        return False


class BlockingLoopScheduler:
    """A real Scheduler whose loop runner blocks until released.

    Starting it with one todo card parks the scheduler thread in the
    worker join for the whole duration of the "goal loop" — the exact
    condition that starved the old per-pass maintenance hook.
    """

    def __init__(self, release):
        try:
            from ralphman import scheduler as scheduler_module
        except ImportError:  # running with ralphman/ itself on sys.path
            import ralphman.scheduler as scheduler_module
        self._module = scheduler_module
        self._release = release
        self.store = self
        self._card = {"id": "card-1", "position": 1}
        self._ran = threading.Event()

    # -- the fake board store surface the scheduler touches ----------------

    def todo_pick_snapshot(self):
        return {"cards": [dict(self._card)], "blocked_ids": set(),
                "queue_blocked": False}

    def move_card(self, *args, **kwargs):
        return None

    def _board(self):
        # The lifecycle helper writes started_at/finished_at through
        # the store's connection; the test only needs the update to
        # land somewhere, not a real database.
        outer = self

        class _Conn:
            def execute(self, sql, params):
                if sql.startswith("UPDATE cards SET"):
                    outer._card["updated_at"] = params[-2]
                return None

        return NullContext(_Conn())

    def get_card(self, card_id):
        return dict(self._card)

    # -- drive it -------------------------------------------------------------

    def start(self):
        sched = self._module.Scheduler(
            self.store, self._run_card, poll_interval=0.01)
        self._sched = sched
        sched.start()
        # Wait until the scheduler thread is actually inside the loop.
        self._ran.wait(timeout=2.0)

    def _run_card(self, card, cancel_event):
        self._ran.set()
        self._release.wait(timeout=5.0)

        class _Done:
            status = "complete"
            error = None

        return _Done()

    def stop(self, timeout=None):
        self._sched.stop(timeout=timeout)

    # -- the public liveness surface the heartbeat reads -------------------

    @property
    def loop_busy(self):
        return self._sched.loop_busy

    @property
    def current_card_id(self):
        return self._sched.current_card_id
