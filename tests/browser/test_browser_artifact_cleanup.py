"""Artifact-cleanup lifecycle tests for browser lease teardown.

Proves the session layer deletes a lease's artifact directory on
every teardown path: explicit release, the TTL reaper, and the
lapsed-lease discard inside ``acquire``. The artifact base is a temp
dir (no real-data paths, no Playwright); the pool, context, and clock
are the same fakes ``tests/browser/test_browser_session.py`` uses. Cleanup
failures are proven to be swallowed and logged -- they never change
the release/reap outcome.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.browser.artifacts import lease_artifact_dir  # noqa: E402
from ralphman.browser.session import SessionManager  # noqa: E402
from ralphman.shared.testing import FakeClock  # noqa: E402
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: E402
from tests.browser.browser_tools_helpers import FakePool  # noqa: E402


class FakePage:
    """Stand-in page whose screenshot writes a real PNG file."""

    def screenshot(self, path: str, **kwargs) -> None:
        Path(path).write_bytes(b"\x89PNG fake capture")

    def close(self) -> None:
        pass


class FakeContextWithPage:
    """Context whose ``new_page`` returns a fake page."""

    def __init__(self, index: int) -> None:
        self.index = index
        self.pages: list = []
        self.closed = False

    def new_page(self) -> FakePage:
        page = FakePage()
        self.pages.append(page)
        return page

    def set_cookie(self, name: str, value: str) -> None:
        pass

    def get_cookie(self, name: str):
        return None

    def close(self) -> None:
        self.closed = True


class CleanupTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = os.path.join(self._tmp.name, "browser-artifacts")

    def make_manager(self, ttl_seconds: float = 100.0, clock=None):
        """Manager wired to fakes, cleaning artifacts under the temp base."""
        clock = clock if clock is not None else FakeClock(start=1000.0)
        pool = FakePool(3)
        manager = SessionManager(
            pool,
            clock=clock,
            ttl_seconds=ttl_seconds,
            lease_id_factory=_counter_id_factory(),
            artifact_base=self.base,
        )
        return manager, pool, clock


class ReleaseCleanupTests(CleanupTestCase):
    def test_release_deletes_the_leases_artifact_dir(self):
        manager, pool, clock = self.make_manager()
        lease = manager.acquire("chat-a")
        path = _capture_into(self.base, lease.lease_id)
        self.assertTrue(os.path.isfile(path))
        lease_dir = lease_artifact_dir(self.base, lease.lease_id)
        self.assertTrue(os.path.isdir(lease_dir))

        self.assertTrue(manager.release("chat-a"))
        # The ending lease's directory is gone; the base survives.
        self.assertFalse(os.path.exists(lease_dir))
        self.assertTrue(os.path.isdir(self.base))

    def test_release_leaves_other_leases_dirs_alone(self):
        manager, pool, clock = self.make_manager()
        lease_a = manager.acquire("chat-a")
        lease_b = manager.acquire("chat-b")
        dir_a = lease_artifact_dir(self.base, lease_a.lease_id)
        dir_b = lease_artifact_dir(self.base, lease_b.lease_id)
        os.makedirs(dir_b, exist_ok=True)

        self.assertTrue(manager.release("chat-a"))
        self.assertFalse(os.path.exists(dir_a))
        self.assertTrue(os.path.isdir(dir_b))

    def test_release_with_no_lease_is_still_noop_success(self):
        manager, pool, clock = self.make_manager()
        os.makedirs(self.base, exist_ok=True)
        self.assertFalse(manager.release("chat-a"))
        self.assertFalse(manager.release("chat-never-existed"))


class ReaperCleanupTests(CleanupTestCase):
    def test_reap_deletes_reaped_lease_dir_but_spares_live_one(self):
        manager, pool, clock = self.make_manager(ttl_seconds=30.0)
        lease_a = manager.acquire("chat-a")
        clock.advance(30.0)  # lease_a lapses; b does not exist yet
        lease_b = manager.acquire("chat-b")  # fresh TTL on the same clock
        dir_a = lease_artifact_dir(self.base, lease_a.lease_id)
        dir_b = lease_artifact_dir(self.base, lease_b.lease_id)
        os.makedirs(dir_a, exist_ok=True)
        os.makedirs(dir_b, exist_ok=True)
        Path(dir_a, "screenshot-1.png").write_bytes(b"x")

        self.assertEqual(manager.reap_expired(), 1)
        self.assertFalse(os.path.exists(dir_a))
        self.assertTrue(os.path.isdir(dir_b))
        self.assertTrue(os.path.isdir(self.base))


class LapsedAcquireCleanupTests(CleanupTestCase):
    def test_lapsed_lease_discarded_by_acquire_cleans_its_dir(self):
        manager, pool, clock = self.make_manager(ttl_seconds=50.0)
        first = manager.acquire("chat-a")
        first_dir = lease_artifact_dir(self.base, first.lease_id)
        os.makedirs(first_dir, exist_ok=True)

        clock.advance(50.0)  # first lease lapses
        second = manager.acquire("chat-a")  # discards the lapsed lease
        self.assertFalse(os.path.exists(first_dir))
        # The replacement lease's dir does not exist yet (no captures).
        second_dir = os.path.join(self.base, second.lease_id)
        self.assertFalse(os.path.exists(second_dir))


class CleanupFailureTests(CleanupTestCase):
    def test_failing_removal_does_not_break_release_and_is_logged(self):
        manager, pool, clock = self.make_manager()
        lease = manager.acquire("chat-a")
        proc = lease.extra["process"]

        def boom(*args, **kwargs):
            raise RuntimeError("artifact removal exploded")

        real_rmtree = shutil.rmtree
        shutil.rmtree = boom
        try:
            with self.assertLogs(
                "ralphman.browser.artifact_cleanup", level="DEBUG"
            ) as logs:
                self.assertTrue(manager.release("chat-a"))
        finally:
            shutil.rmtree = real_rmtree
        self.assertEqual(len(logs.records), 1)
        self.assertTrue(logs.records[0].exc_info)
        # Release outcome unchanged: process freed, lease gone.
        self.assertNotIn(proc, pool.leased)
        self.assertEqual(pool.active_leases, 0)
        self.assertIsNone(manager.get("chat-a"))

    def test_removal_failure_inside_reap_does_not_break_the_tick(self):
        manager, pool, clock = self.make_manager(ttl_seconds=30.0)
        manager.acquire("chat-a")
        clock.advance(30.0)

        def boom(*args, **kwargs):
            raise RuntimeError("artifact removal exploded")

        real_rmtree = shutil.rmtree
        shutil.rmtree = boom
        try:
            with self.assertLogs(
                "ralphman.browser.artifact_cleanup", level="DEBUG"
            ) as logs:
                reaped = manager.reap_expired()
        finally:
            shutil.rmtree = real_rmtree
        self.assertEqual(reaped, 1)
        self.assertEqual(manager.active_chats(), [])
        self.assertEqual(len(logs.records), 1)
        self.assertTrue(logs.records[0].exc_info)

    def test_shutil_failure_is_swallowed_by_the_helper(self):
        from ralphman.browser.artifact_cleanup import remove_lease_artifacts
        import ralphman.browser.artifact_cleanup as cleanup_mod

        dir_a = lease_artifact_dir(self.base, "lease-x")
        os.makedirs(dir_a, exist_ok=True)

        real_rmtree = shutil.rmtree
        shutil.rmtree = lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("locked file")
        )
        try:
            with self.assertLogs(
                "ralphman.browser.artifact_cleanup", level="DEBUG"
            ) as logs:
                remove_lease_artifacts(self.base, "lease-x")
        finally:
            shutil.rmtree = real_rmtree
        self.assertEqual(len(logs.records), 1)
        self.assertTrue(logs.records[0].exc_info)


class DisabledCleanupTests(CleanupTestCase):
    def test_no_artifact_base_means_no_cleanup_and_no_side_effects(self):
        clock = FakeClock(start=1000.0)
        manager = SessionManager(
            FakePool(3),
            clock=clock,
            lease_id_factory=_counter_id_factory(),
            # artifact_base intentionally unset
        )
        manager.acquire("chat-a")
        self.assertTrue(manager.release("chat-a"))
        # Nothing was created or deleted anywhere under a temp base.
        self.assertFalse(os.path.exists(self.base))


def _capture_into(base: str, lease_id: str) -> str:
    """Write a screenshot into the lease dir via the real capture path."""
    from ralphman.browser.artifacts import capture_screenshot

    return capture_screenshot(FakePage(), base, lease_id)


def _counter_id_factory():
    counter = {"n": 0}

    def factory() -> str:
        counter["n"] += 1
        return "lease-%d" % counter["n"]

    return factory


if __name__ == "__main__":
    unittest.main()
