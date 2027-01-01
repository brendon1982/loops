"""Heal-site diagnostics for the browser pool: the log content, not the heal.

The heal event ("driver connection dead during spawn") carries pure
observability fields so an operator can answer -- was the driver
*process* killed, or did the *connection* die inside a live process?
These tests poison the pool (connection-dead spawn failure) and assert
the enriched WARNING contains: the pid liveness verdict, the idle-since
value (measured on the clock seam, never wall clock), and the in-flight
lease count. Heal semantics are asserted unchanged: rebuilt and one
retry, still one heal, still a warm process handed out.

Fakes and the pool harness come from ``browser_resilience_helpers.py``;
no real browser, network, or thread is involved.
"""

import logging
import os
import subprocess
import sys
import unittest
from pathlib import Path

_TESTS_DIR = str(Path(__file__).resolve().parent)
if _TESTS_DIR not in sys.path:
    sys.path.insert(0, _TESTS_DIR)
_RALPHMAN_DIR = str(Path(__file__).resolve().parent.parent.parent
                 / "src" / "ralphman")
if _RALPHMAN_DIR not in sys.path:
    sys.path.insert(0, _RALPHMAN_DIR)

from browser_resilience_helpers import (
    ConnectionClosedError,
    FakePlaywright,
    FakeProcess,
)

from ralphman.shared.testing import FakeClock


def _spawn_then_exit() -> int:
    """Start a process that exits immediately; return its (now dead) pid.

    A pid that has provably terminated is the only honest stand-in for
    the "driver process dead" verdict -- a fake pid guess could belong
    to another live process on the box.
    """
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    pid = proc.pid
    proc.wait()
    return pid


class HealDiagnosticsTests(unittest.TestCase):
    """The enriched heal WARNING on the dead-connection spawn path."""

    def _poison_pool(self, driver=None, fail_on=1):
        """A pool whose ``fail_on``-th launch hits a dead driver connection.

        The process factory raises ``ConnectionClosedError`` on launch
        number ``fail_on`` and succeeds afterwards, so the pool's heal
        path (diagnostics -> rebuild -> retry once) runs
        deterministically. ``fail_on=1`` poisons the very first launch;
        a higher value lets the caller establish load first.
        """
        clock = FakeClock(start=1000.0)
        launches = {"n": 0}
        created = []

        def process_factory(playwright):
            launches["n"] += 1
            if launches["n"] == fail_on:
                raise ConnectionClosedError("connection closed")
            proc = FakeProcess(launches["n"])
            created.append(proc)
            return proc

        driver = driver if driver is not None else FakePlaywright()
        from ralphman.browser.pool import BrowserPool
        pool = BrowserPool(
            process_factory=process_factory,
            playwright_factory=lambda: driver,
            clock=clock,
        )
        return pool, clock, driver, created

    def test_heal_line_has_pid_verdict_idle_since_and_lease_count(self):
        # fail_on=2: the first launch succeeds and is held as a lease,
        # so the second launch (which hits the dead connection) detects
        # a pool with real in-flight load: 1 active lease.
        pool, clock, driver, created = self._poison_pool(fail_on=2)
        leased = pool.acquire_process()
        # Build the driver seam clock runs 40s idle before the failing
        # spawn: the idle-since field must read 40.0s (driver last
        # round-tripped at the first spawn, then sat idle).
        clock.advance(40.0)
        with self.assertLogs("ralphman.browser.pool", level="WARNING") as logs:
            proc = pool.acquire_process()
        self.assertIn(proc, created)

        warn_lines = [r.getMessage() for r in logs.records
                      if r.levelno == logging.WARNING]
        heal = [m for m in warn_lines if "rebuilt and retrying once" in m]
        self.assertEqual(len(heal), 1, "exactly one heal event logged")
        message = heal[0]

        # FakePlaywright exposes no pid -> the honest "unknown" verdict.
        self.assertIn("driver pid unknown (not observable", message)
        # Idle-since: driver started at clock t=1000, detection 40s later.
        clock.advance(40.0)
        self.assertIn("40.0s since last driver roundtrip", message)
        # In-flight state: one active lease at detection.
        self.assertIn("1 active lease(s)", message)
        # Heal semantics unchanged: rebuild + retry once, healed pool.
        self.assertEqual(pool.heal_count, 1)
        self.assertEqual(driver.stop_calls, 1)
        pool.release_process(leased)
        pool.release_process(proc)

    def test_idle_since_tracks_clock_advance(self):
        pool, clock, driver, _ = self._poison_pool()
        # Build the driver, then idle for an hour on the clock seam.
        with pool._state_lock:
            pool._build_driver_locked()
        clock.advance(3600.0)
        with self.assertLogs("ralphman.browser.pool", level="WARNING") as logs:
            pool.acquire_process()
        message = " ".join(r.getMessage() for r in logs.records
                           if r.levelno == logging.WARNING)
        self.assertIn("3600.0s since last driver roundtrip", message)

    def test_driver_start_logs_pid_at_debug(self):
        pid = _spawn_then_exit()

        class PidDriver(FakePlaywright):
            def __init__(self):
                super().__init__(connected=True)
                self.pid = pid

        pool, clock, driver, _ = self._poison_pool(driver=PidDriver())
        pool._ensure_driver_locked()  # no-op: no driver yet
        with self.assertLogs("ralphman.browser.pool", level="DEBUG") as logs:
            pool.acquire_process()
        debug = " ".join(r.getMessage() for r in logs.records
                         if r.levelno == logging.DEBUG)
        # The driver (re)start after the heal records its pid.
        self.assertIn("driver process pid %d" % driver.pid, debug)


class _DeadPidDriver(FakePlaywright):
    """A driver whose pid has provably terminated."""

    def __init__(self):
        super().__init__(connected=True)
        self.pid = _spawn_then_exit()


class _AlivePidDriver(FakePlaywright):
    """A driver whose pid is this very (alive) test process."""

    def __init__(self):
        super().__init__(connected=True)
        self.pid = os.getpid()


class PidVerdictTests(unittest.TestCase):
    """Dead-pid vs. alive-pid vs. unknown-pid verdict branches."""

    def test_dead_pid_verdict(self):
        from ralphman.browser.heallog import driver_liveness_verdict

        class DeadPidDriver(FakePlaywright):
            pid = _spawn_then_exit()

        verdict = driver_liveness_verdict(DeadPidDriver())
        self.assertIn("driver process dead", verdict)
        self.assertIn(str(DeadPidDriver.pid), verdict)
        self.assertIn("external kill or crash", verdict)

    def test_alive_pid_verdict(self):
        from ralphman.browser.heallog import driver_liveness_verdict

        class AlivePidDriver(FakePlaywright):
            pid = os.getpid()

        verdict = driver_liveness_verdict(AlivePidDriver())
        self.assertIn("driver process alive", verdict)
        self.assertIn("in-process failure", verdict)

    def test_unknown_pid_verdict(self):
        from ralphman.browser.heallog import driver_liveness_verdict

        verdict = driver_liveness_verdict(FakePlaywright())
        self.assertIn("driver pid unknown", verdict)

    def test_verdicts_distinguish_the_two_failure_modes(self):
        from ralphman.browser.heallog import driver_liveness_verdict

        dead = driver_liveness_verdict(_DeadPidDriver())
        alive = driver_liveness_verdict(_AlivePidDriver())
        self.assertNotEqual(dead, alive)


class HeallogFormatTests(unittest.TestCase):
    """``format_heal_context`` field coverage and failure degradation."""

    def test_never_round_tripped(self):
        from ralphman.browser.heallog import format_heal_context

        line = format_heal_context(
            FakePlaywright(),
            last_roundtrip=None,
            now=1040.0,
            active_leases=2,
            free_slot_contexts=3,
        )
        self.assertIn("driver never round-tripped", line)
        self.assertIn("2 active lease(s), 3 open context(s)", line)

    def test_diagnostics_failure_degrades(self):
        from ralphman.browser import heallog
        class Hostile:
            @property
            def pid(self):
                raise RuntimeError("boom")

        with self.assertLogs("ralphman.browser.heallog", level="DEBUG") as logs:
            line = heallog.format_heal_context(
                Hostile(),
                last_roundtrip=1000.0,
                now=1010.0,
                active_leases=0,
                free_slot_contexts=0,
            )
        self.assertEqual(line, "diagnostics unavailable")
        self.assertTrue(any("heal diagnostics failed" in r.getMessage()
                            for r in logs.records))


class PidLivenessSafetyTests(unittest.TestCase):
    """``pid_is_alive`` must never reach ``os.kill`` on Windows.

    CPython's Windows ``os.kill`` maps signal 0 to a console Ctrl-C
    broadcast and any other signal to ``TerminateProcess`` -- neither
    is a liveness probe. A regression that reintroduced the POSIX
    probe on Windows would broadcast Ctrl-C into whatever console the
    caller shares (the server and its agent shells do) and take the
    server down. These tests pin the platform branch so the Windows
    path stays read-only. See ``docs/windows-os-kill-pitfall.md``.
    """

    def test_windows_platform_never_calls_os_kill(self):
        """On win32 the probe delegates to the read-only Windows path."""
        from ralphman.browser import connhealth
        calls = []
        real_kill = connhealth.os.kill
        real_platform = connhealth.sys.platform

        def spy_kill(*args, **kwargs):
            calls.append(args)
            return real_kill(*args, **kwargs)

        def fake_windows_probe(pid):
            calls.append(("windows_probe", pid))
            return True

        real_windows_probe = connhealth._windows_pid_alive
        connhealth.os.kill = spy_kill
        connhealth.sys.platform = "win32"
        connhealth._windows_pid_alive = fake_windows_probe
        try:
            verdict = connhealth.pid_is_alive(4242)
        finally:
            connhealth.os.kill = real_kill
            connhealth.sys.platform = real_platform
            # The fake probe always answers "alive"; leaving it bound
            # would poison later verdict tests in this module.
            connhealth._windows_pid_alive = real_windows_probe

        self.assertTrue(verdict)
        # The Windows probe ran; os.kill was never touched.
        self.assertIn(("windows_probe", 4242), calls)
        self.assertFalse(
            any(isinstance(c, tuple) and len(c) == 2 and not isinstance(c[0], str)
                for c in calls),
            "os.kill must not be called on win32: %r" % (calls,),
        )

    def test_posix_platform_still_uses_signal_zero(self):
        """On POSIX the signal-0 probe is preserved (it is safe there)."""
        from ralphman.browser import connhealth
        calls = []
        real_kill = connhealth.os.kill
        real_platform = connhealth.sys.platform

        def spy_kill(pid, sig):
            calls.append((pid, sig))
            return None

        connhealth.os.kill = spy_kill
        connhealth.sys.platform = "linux"
        try:
            verdict = connhealth.pid_is_alive(4242)
        finally:
            connhealth.os.kill = real_kill
            connhealth.sys.platform = real_platform

        self.assertTrue(verdict)
        # POSIX path probes with signal 0.
        self.assertEqual(calls, [(4242, 0)])


if __name__ == "__main__":
    unittest.main()
