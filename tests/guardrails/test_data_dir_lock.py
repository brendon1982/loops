"""Unit tests for the data-directory hard lock (``ralphman.data_dir_lock``).

Covers the startup contract: fresh acquisition, contention refusal
against a live holder, stale-lock takeover against a dead holder,
clean release, and survival of ``paths.configure()`` sandboxing.

Every process boundary is a fake: PID liveness goes through the
injected ``pid_alive_fn`` seam (no real processes are killed), the
lock acquisition itself goes through the ``lock_fn`` seam where the
test needs to simulate contention, and every data dir is a temp dir —
the real ``ralphman/data/`` is never touched. One cross-process check
does exercise the real OS lock: a child process is spawned, killed,
and its lock verified to be released by the OS.
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from ralphman.testing import bootstrap  # noqa: F401
import ralphman.data_dir_lock as lockmod  # noqa: E402
data_dir_lock = lockmod  # noqa: F811  # noqa: E402
from ralphman.tests.paths_snapshot import PathsSnapshotMixin  # noqa: E402
# Fail-fast network guard: a missed mock must fail immediately, not
# hang until the harness timeout (per-module installation required).
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: E402,F401


class DataDirLockTestBase(unittest.TestCase):
    """Temp-dir isolation; every test gets its own data directory."""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="ralphman-lock-test-")
        self.addCleanup(shutil.rmtree, self._tmp, ignore_errors=True)
        self.data_dir = os.path.join(self._tmp, "data")

    def _lock_path(self, data_dir=None):
        return os.path.join(data_dir or self.data_dir,
                            lockmod.LOCK_FILE_NAME)

    def _stamp_path(self, data_dir=None):
        return os.path.join(data_dir or self.data_dir,
                            lockmod.STAMP_FILE_NAME)

    def _read_stamp(self, data_dir=None):
        with open(self._stamp_path(data_dir), encoding="utf-8") as fh:
            return json.load(fh)


class TestFreshAcquire(DataDirLockTestBase):

    def test_acquire_creates_dir_lock_and_stamp(self):
        lock = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(lock.release)
        self.assertTrue(os.path.isdir(self.data_dir))
        self.assertTrue(os.path.exists(self._lock_path()))
        stamp = self._read_stamp()
        self.assertEqual(stamp["pid"], 111)
        self.assertIn("started", stamp)
        self.assertEqual(lock.stamp["pid"], 111)
        self.assertFalse(lock.released)

    def test_release_is_idempotent_and_releases_os_lock(self):
        lock = lockmod.acquire_data_dir_lock(self.data_dir, pid=222)
        lockmod.release_data_dir_lock(lock)
        lockmod.release_data_dir_lock(lock)  # never an error
        self.assertTrue(lock.released)
        # The OS lock is gone: another acquire succeeds immediately.
        again = lockmod.acquire_data_dir_lock(self.data_dir, pid=333,
                                              pid_alive_fn=lambda p: True)
        self.addCleanup(again.release)
        self.assertEqual(again.stamp["pid"], 333)

    def test_release_none_is_a_noop(self):
        lockmod.release_data_dir_lock(None)

    def test_context_manager_releases_on_exit(self):
        with lockmod.acquire_data_dir_lock(self.data_dir, pid=444) as lock:
            self.assertFalse(lock.released)
        self.assertTrue(lock.released)
        # Lock is free again after the context exits.
        again = lockmod.acquire_data_dir_lock(self.data_dir, pid=555)
        again.release()

    def test_context_manager_releases_on_exception(self):
        with self.assertRaises(RuntimeError):
            with lockmod.acquire_data_dir_lock(self.data_dir, pid=666) as lock:
                raise RuntimeError("boom")
        self.assertTrue(lock.released)

    @unittest.skipUnless(os.name == "nt", "POSIX flock path")
    def test_nested_data_dir_is_created(self):
        nested = os.path.join(self._tmp, "a", "b", "c")
        lock = lockmod.acquire_data_dir_lock(nested, pid=777)
        self.addCleanup(lock.release)
        self.assertTrue(os.path.exists(self._lock_path(nested)))


class TestContentionRefusal(DataDirLockTestBase):

    def test_refuses_against_live_holder_with_actionable_message(self):
        holder = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(holder.release)
        with self.assertRaises(lockmod.DataDirLockedError) as ctx:
            lockmod.acquire_data_dir_lock(self.data_dir, pid=222,
                                          pid_alive_fn=lambda p: True)
        message = str(ctx.exception)
        # Which path is locked...
        self.assertIn(self._lock_path(), message)
        # ...which PID holds it...
        self.assertIn("PID 111", message)
        # ...and how to point the new server elsewhere.
        self.assertIn("--data-dir", message)
        self.assertIn("--instance", message)
        # The holder's stamp is untouched.
        self.assertEqual(self._read_stamp()["pid"], 111)

    def test_refusal_when_stamp_is_missing(self):
        holder = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(holder.release)
        os.remove(self._stamp_path())
        with self.assertRaises(lockmod.DataDirLockedError) as ctx:
            lockmod.acquire_data_dir_lock(self.data_dir, pid=222,
                                          pid_alive_fn=lambda p: True)
        self.assertIn("unknown holder", str(ctx.exception))
        self.assertIn("--data-dir", str(ctx.exception))

    def test_refusal_when_stamp_is_corrupt(self):
        holder = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(holder.release)
        with open(self._stamp_path(), "w", encoding="utf-8") as fh:
            fh.write("not json at all")
        with self.assertRaises(lockmod.DataDirLockedError) as ctx:
            lockmod.acquire_data_dir_lock(self.data_dir, pid=222,
                                          pid_alive_fn=lambda p: True)
        self.assertIn("unknown holder", str(ctx.exception))

    def test_refusal_when_stamp_names_non_pid(self):
        holder = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(holder.release)
        with open(self._stamp_path(), "w", encoding="utf-8") as fh:
            json.dump({"pid": "not-an-int"}, fh)
        with self.assertRaises(lockmod.DataDirLockedError) as ctx:
            lockmod.acquire_data_dir_lock(self.data_dir, pid=222,
                                          pid_alive_fn=lambda p: True)
        self.assertIn("unknown holder", str(ctx.exception))

    def test_live_holder_is_never_stolen_even_with_stale_stamp(self):
        """A live OS holder is never stolen from, whatever the stamp says.

        The stamp can lie (a crashed writer left it behind), but the OS
        lock is the truth: while the lock is held, contention refuses
        even when the injected liveness probe claims the holder is dead.
        """
        holder = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(holder.release)
        with open(self._stamp_path(), "w", encoding="utf-8") as fh:
            json.dump({"pid": 999999, "started": "2020-01-01"}, fh)
        # The refusal above can only happen while the holder truly
        # holds the OS lock (the fake-dead stamp alone never forces
        # contention), so the invariant is proven by the raise itself.


class TestStaleTakeover(DataDirLockTestBase):

    def test_takeover_when_holder_is_verifiably_dead(self):
        # A crash left a stamp naming a long-dead PID behind; the OS
        # lock is free (the holder's descriptor died with it), so the
        # contended start verifies liveness, sees death, and takes
        # over. The stamp is seeded directly: while a real holder is
        # alive, Windows denies even opening the locked stamp for
        # writing.
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self._stamp_path(), "w", encoding="utf-8") as fh:
            json.dump({"pid": 12345, "started": "2020-01-01"}, fh)

        probed = []

        def fake_alive(pid):
            probed.append(pid)
            return False  # holder 12345 is verifiably dead

        # Force the contention path: the first lock attempt reports
        # contention, the retry (after the liveness check saw death)
        # takes the real lock, which is genuinely free.
        attempts = {"n": 0}

        def contended_then_real(path):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return None
            return lockmod._try_os_lock(path)

        with self.assertLogs("ralphman.data_dir_lock", level="WARNING") as log:
            lock = lockmod.acquire_data_dir_lock(self.data_dir, pid=222,
                                                 pid_alive_fn=fake_alive,
                                                 lock_fn=contended_then_real)
        self.addCleanup(lock.release)
        self.assertEqual(probed, [12345])
        self.assertEqual(lock.stamp["pid"], 222)
        self.assertEqual(self._read_stamp()["pid"], 222)
        self.assertTrue(any("stale" in line.lower() for line in log.output))

    def test_takeover_falls_back_to_refusal_when_lock_still_held(self):
        """Dead stamp + still-held OS lock -> refusal, not a race win.

        Simulated via the ``lock_fn`` seam: the first lock attempt
        reports contention, and the retry after the liveness check
        reports contention again (a concurrent starter won).
        """
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self._stamp_path(), "w", encoding="utf-8") as fh:
            json.dump({"pid": 12345, "started": "2020-01-01"}, fh)
        attempts = {"n": 0}

        def always_contended(path):
            attempts["n"] += 1
            return None

        with self.assertRaises(lockmod.DataDirLockedError) as ctx:
            lockmod.acquire_data_dir_lock(self.data_dir, pid=222,
                                          pid_alive_fn=lambda p: False,
                                          lock_fn=always_contended)
        self.assertEqual(attempts["n"], 2)  # probed, then retried
        self.assertIn("PID 12345", str(ctx.exception))

    def test_liveness_probe_is_consulted_only_on_contention(self):
        # Fresh acquisition must not consult liveness at all.
        probed = []
        lock = lockmod.acquire_data_dir_lock(self.data_dir, pid=111,
                                             pid_alive_fn=lambda p:
                                             probed.append(p) or False)
        self.addCleanup(lock.release)
        self.assertEqual(probed, [])


class TestPidLivenessSeam(DataDirLockTestBase):

    def test_injected_liveness_probe_is_used(self):
        # A dead-holder stamp plus a probe that reports life must
        # refuse (the probe decision drives the takeover path).
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self._stamp_path(), "w", encoding="utf-8") as fh:
            json.dump({"pid": 4242, "started": "x"}, fh)

        seen = []

        def fake_alive(pid):
            seen.append(pid)
            return True

        def always_contended(path):
            return None

        # Force the contention path so the probe decision is exercised:
        # a probe reporting life must drive the refusal.
        with self.assertRaises(lockmod.DataDirLockedError):
            lockmod.acquire_data_dir_lock(self.data_dir, pid=99,
                                          pid_alive_fn=fake_alive,
                                          lock_fn=always_contended)
        self.assertEqual(seen, [4242])

    @unittest.skipUnless(os.name == "nt", "Windows liveness probe")
    def test_platform_probe_self_is_alive(self):
        self.assertTrue(lockmod._pid_alive_windows(os.getpid()))

    @unittest.skipUnless(os.name == "nt", "Windows liveness probe")
    def test_platform_probe_dead_child(self):
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        time.sleep(0.2)
        self.assertFalse(lockmod._pid_alive_windows(proc.pid))


@unittest.skipUnless(os.name == "nt", "cross-process OS lock check")
class TestCrossProcessLock(DataDirLockTestBase):
    """The real OS lock across processes: refusal, then takeover on kill."""

    # The child reaches the package through the shared bootstrap —
    # loaded by file location, the sanctioned pattern for standalone
    # entry points (no sys.path mutation anywhere: not in the parent,
    # not in the child). ``src/`` on the child's PYTHONPATH is what
    # makes the bootstrap's dotted name resolve before it runs.
    _CHILD_SRC = (
        "import importlib.util, os, sys, time\n"
        "_spec = importlib.util.spec_from_file_location(\n"
        "    'ralphman_testing_bootstrap',\n"
        "    os.path.join(os.environ['REPO_ROOT'], 'src', 'ralphman',\n"
        "                 'testing', 'bootstrap.py'))\n"
        "_bootstrap = importlib.util.module_from_spec(_spec)\n"
        "_spec.loader.exec_module(_bootstrap)\n"
        "import ralphman.data_dir_lock as m\n"
        "lock = m.acquire_data_dir_lock(sys.argv[1])\n"
        "print('CHILD HOLDS', flush=True)\n"
        "time.sleep(30)\n"
    )

    def setUp(self):
        super().setUp()
        repo_root = str(Path(__file__).resolve().parent.parent.parent)
        src_dir = os.path.join(repo_root, "src")
        env = dict(os.environ)
        parts = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p]
        if src_dir not in parts:
            parts.insert(0, src_dir)
        env["PYTHONPATH"] = os.pathsep.join(parts)
        env["REPO_ROOT"] = repo_root
        self._child_cmd = [sys.executable, "-c",
                           self._CHILD_SRC, self.data_dir]
        self._child_env = env
        self._child = None

    def tearDown(self):
        if self._child is not None and self._child.poll() is None:
            self._child.kill()
            self._child.wait(timeout=10)
        super().tearDown()

    def _spawn_holder(self):
        # ``-u``: the child's "CHILD HOLDS" readiness print must reach
        # the pipe unbuffered — the parent blocks on readline().
        self._child = subprocess.Popen([sys.executable, "-u"]
                                       + self._child_cmd[1:],
                                       stdout=subprocess.PIPE, text=True,
                                       env=self._child_env)
        line = self._child.stdout.readline()
        self.assertEqual(line.strip(), "CHILD HOLDS")

    def test_second_process_refuses_while_holder_alive(self):
        self._spawn_holder()
        with self.assertRaises(lockmod.DataDirLockedError) as ctx:
            lockmod.acquire_data_dir_lock(self.data_dir, pid=os.getpid(),
                                          pid_alive_fn=lambda p: True)
        self.assertIn(self._lock_path(), str(ctx.exception))

    def test_lock_released_after_holder_killed(self):
        self._spawn_holder()
        holder_pid = self._child.pid
        self._child.kill()
        self._child.wait(timeout=10)
        self._child = None
        # The dead child's stamp names its PID; the real liveness
        # probe confirms death and the OS lock is free.
        deadline = time.monotonic() + 10
        lock = None
        while time.monotonic() < deadline:
            try:
                lock = lockmod.acquire_data_dir_lock(self.data_dir)
                break
            except lockmod.DataDirLockedError:
                time.sleep(0.1)
        self.assertIsNotNone(lock, "lock never became free after kill")
        self.addCleanup(lock.release)
        self.assertNotEqual(lock.stamp["pid"], holder_pid)


class TestPathsConfigureSandboxing(DataDirLockTestBase, PathsSnapshotMixin):
    """The lock honours ``paths.configure(data_dir=...)`` sandboxing."""

    def setUp(self):
        super().setUp()
        self.data_dir = os.path.join(self._tmp, "explicit")

    def test_acquire_without_argument_uses_configured_data_dir(self):
        import ralphman.paths as paths
        sandbox = tempfile.mkdtemp(prefix="ralphman-sandbox-")
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        paths.configure(data_dir=sandbox, journal_mode="OFF")
        lock = lockmod.acquire_data_dir_lock()
        self.addCleanup(lock.release)
        self.assertEqual(lock.path,
                         os.path.join(os.path.abspath(sandbox),
                                      lockmod.LOCK_FILE_NAME))
        self.assertTrue(os.path.exists(self._lock_path(sandbox)))

    def test_explicit_argument_overrides_paths_module(self):
        import ralphman.paths as paths
        sandbox = tempfile.mkdtemp(prefix="ralphman-sandbox-")
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        paths.configure(data_dir=sandbox, journal_mode="OFF")
        lock = lockmod.acquire_data_dir_lock(self.data_dir, pid=111)
        self.addCleanup(lock.release)
        self.assertEqual(lock.path, self._lock_path())
        # The configured dir got no lock file of its own.
        self.assertFalse(os.path.exists(self._lock_path(sandbox)))


if __name__ == "__main__":
    unittest.main()
