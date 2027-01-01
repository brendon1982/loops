#!/usr/bin/env python3
"""Unit tests for the instance launch manager (fake spawner only).

Covers the process-supervision surface of the control plane without
booting any real server: launch command construction (the derived
final-layout command, the declared command template, and the dist /
control-plane server-root resolution), status transitions
(running/stopped, external death reaping), the stop path (graceful
first, kill as fallback), the delete-refusal probe (``is_running``),
and the launcher log in the ``ralphman-launch.log`` evidence format.

Every boundary is injected: the spawner is a fake (no ``Popen`` ever
runs), the clock is a ``FakeClock``, and ``pid_is_alive`` is patched so
liveness is a scripted answer, not an OS probe. ``paths.DATA_DIR`` is
sandboxed to a temp dir so launcher logs never land in the real data
directory.

Run with:  python -m unittest ralphman.tests.server.test_launch_manager -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
import unittest.mock

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.paths
paths = ralphman.paths  # noqa: F811
import ralphman.registry.launch as launch
from ralphman.registry.launch import LaunchManager, build_launch_command

from ralphman.tests.paths_snapshot import (
    restore_paths,
    snapshot_paths,
)

try:
    from ralphman.shared.testing import FakeClock
except ImportError:
    FakeClock = None

#: A registry entry's shape (the manager only reads these fields).
ENTRY = {
    "id": "a" * 32,
    "name": "alpha",
    "workspace_directory": "C:/workspaces/alpha",
    "data_dir": "C:/workspaces/alpha-data",
    "port": 8123,
}


class FakeProc:
    """Scripted stand-in for ``subprocess.Popen`` (the fake spawner's product).

    ``alive`` drives the fake liveness probe; ``terminate``/``kill`` flip
    it. ``wait`` raises ``TimeoutExpired`` while alive and returns
    instantly once the process has exited, mirroring the Popen protocol
    the manager's graceful-stop loop relies on.
    """

    def __init__(self, pid=4242, alive=True, exit_on_terminate=False,
                 exit_code=0):
        self.pid = pid
        self.alive = alive
        self.exit_on_terminate = exit_on_terminate
        self.terminate_calls = 0
        self.kill_calls = 0
        self.returncode = None
        self._exit_code = exit_code

    def terminate(self):
        self.terminate_calls += 1
        if self.exit_on_terminate:
            self.alive = False
            self.returncode = self._exit_code

    def kill(self):
        self.kill_calls += 1
        self.alive = False
        self.returncode = self._exit_code

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        import subprocess
        if self.alive:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
        if self.returncode is None:
            self.returncode = self._exit_code
        return self.returncode


class LaunchManagerTest(unittest.TestCase):
    """Fake-spawner tests for :class:`LaunchManager`."""

    def setUp(self):
        self._saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-launch-mgr-")
        paths.DATA_DIR = self.tmpdir
        # Script the liveness probe: the fake spawner's processes are
        # never real OS processes, so the probe must be a test double.
        # Its answer is the ``_alive_pids`` set: a pid is alive while
        # present, and a test simulating an external kill discards it.
        # ``launch.py`` binds ``pid_is_alive`` into ITS OWN module globals
        # at import time (``from ... import pid_is_alive``), so the double
        # must be installed on the ``launch`` module object the manager
        # resolves the name through -- patching the ``connhealth`` source
        # modules alone would not affect the manager's calls. The connhealth
        # twins (top-level ``browser.connhealth`` and package-qualified
        # ``ralphman.browser.connhealth``) are patched as well, the same
        # events_log twin pattern as ``coordinator_helpers.py``, so the
        # double is on every module production code can bind.
        self._fake_procs = []
        self._alive_pids = set()
        self._saved_probes = [(launch, launch.pid_is_alive)]
        launch.pid_is_alive = self._pid_is_alive
        for module_name in ("browser.connhealth",
                            "ralphman.browser.connhealth"):
            module = sys.modules.get(module_name)
            if module is not None:
                self._saved_probes.append((module, module.pid_is_alive))
                module.pid_is_alive = self._pid_is_alive
        self.clock = FakeClock() if FakeClock else None
        self.spawner = _RecordingSpawner()
        # The sleeper advances the virtual clock so the graceful-stop
        # grace loop terminates deterministically instead of spinning
        # against a frozen clock.
        self.manager = LaunchManager(
            spawner=self.spawner, clock=self.clock,
            sleeper=self._fake_sleep,
            control_plane_host="127.0.0.1", control_plane_port=8100)

    def _fake_sleep(self, seconds):
        """Virtual-time sleeper: records the duration, advances the clock."""
        if self.clock is not None:
            self.clock.advance(seconds)
        else:  # no FakeClock: bound the real wait instead of spinning
            import time
            time.sleep(min(seconds, 0.01))

    def tearDown(self):
        for module, saved in self._saved_probes:
            module.pid_is_alive = saved
        restore_paths(self._saved)
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _pid_is_alive(self, pid):
        # The scripted answer lives only in ``_alive_pids``; a fake proc's
        # own ``alive`` flag is driven by terminate/kill. Keeping a single
        # source of truth means a test that discards a pid (simulating an
        # external kill) is reported dead without touching the fake proc.
        return pid in self._alive_pids

    def _spawn(self, pid=4242, alive=True, exit_on_terminate=False):
        proc = FakeProc(pid=pid, alive=alive,
                        exit_on_terminate=exit_on_terminate)
        self.spawner.proc = proc
        if alive:
            self._alive_pids.add(pid)
        return proc

    # -- launch command construction -----------------------------------------

    def test_build_launch_command_all_flags(self):
        argv = build_launch_command(ENTRY, "http://127.0.0.1:8100")
        self.assertEqual(argv[0], launch.resolve_python_interpreter())
        self.assertTrue(
            argv[1].endswith(
                os.path.join("src", "ralphman", "server.py")),
            argv[1])
        self.assertEqual(argv[2:], [
            "--root", "C:/workspaces/alpha",
            "--data-dir", "C:/workspaces/alpha-data",
            "--port", "8123",
            "--control-plane-url",
            "http://127.0.0.1:8100/api/workspaces/" + ENTRY["id"],
        ])

    def test_control_plane_url_flag_omitted_when_address_unknown(self):
        # Either half missing means the URL cannot exist: the flag is
        # omitted (graceful), and the rest of the argv is unchanged.
        for host, port in ((None, None), ("127.0.0.1", None),
                           (None, 8100)):
            with self.subTest(host=host, port=port):
                manager = LaunchManager()
                manager.control_plane_host = host
                manager.control_plane_port = port
                argv = launch.build_launch_command(
                    ENTRY, manager._control_plane_base())
                self.assertNotIn("--control-plane-url", argv)

    def test_build_launch_command_uses_registry_values(self):
        entry = dict(ENTRY, name="beta", workspace_directory="D:/b",
                     data_dir="D:/b-data", port=9000)
        argv = build_launch_command(entry)
        joined = " ".join(argv)
        self.assertIn("--root D:/b", joined)
        self.assertIn("--data-dir D:/b-data", joined)
        # The derived command must not bake in --instance: a workspace owns
        # one data location with unsuffixed file names; the flag stays for
        # manual/testing use via a launch_command template.
        self.assertNotIn("--instance", joined)
        self.assertIn("--port 9000", joined)

    def test_derived_command_uses_the_declared_dist_location(self):
        entry = dict(ENTRY, dist_dir="D:/dist/ralphman")
        argv = launch.derive_launch_command(entry)
        self.assertEqual(argv[1],
                         os.path.join("D:/dist/ralphman", "server.py"))
        self.assertEqual(argv[0], launch.resolve_python_interpreter())

    # -- interpreter resolution -------------------------------------------------

    def test_resolved_interpreter_honors_the_env_override(self):
        # RALPHMAN_PYTHON when it points at a real file (the escape
        # hatch, mirroring the C# plane's resolution order).
        with tempfile.NamedTemporaryFile(suffix=".exe") as fake:
            with unittest.mock.patch.dict(
                    os.environ,
                    {launch.PYTHON_ENV_OVERRIDE: fake.name}):
                self.assertEqual(
                    launch.resolve_python_interpreter(), fake.name)

    def test_resolved_interpreter_defaults_to_this_interpreter(self):
        # With no usable override the plane's own interpreter serves
        # its workspaces: spawning the real sys.executable keeps the
        # tracked pid equal to the pid actually running the server
        # even where PATH ``python`` is a forking launcher stub.
        with unittest.mock.patch.dict(
                os.environ, {launch.PYTHON_ENV_OVERRIDE: ""}):
            self.assertEqual(launch.resolve_python_interpreter(),
                             sys.executable)

    def test_resolved_interpreter_falls_back_to_the_python_name(self):
        # An override pointing at a missing file is ignored, and when
        # sys.executable is not a real file the bare "python" name is
        # the last resort (the pre-resolution behavior).
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "gone.exe")
            with unittest.mock.patch.dict(
                    os.environ,
                    {launch.PYTHON_ENV_OVERRIDE: missing}), \
                    unittest.mock.patch.object(launch.sys, "executable", ""):
                self.assertEqual(launch.resolve_python_interpreter(),
                                 "python")

    def test_derived_argv_zero_is_the_resolved_interpreter(self):
        # The derived command spawns the resolved interpreter, not the
        # bare "python" PATH name (which on a stub machine forks into
        # a different, short-lived process).
        with unittest.mock.patch.dict(
                os.environ,
                {launch.PYTHON_ENV_OVERRIDE: sys.executable}):
            argv = build_launch_command(ENTRY)
        self.assertEqual(argv[0], sys.executable)

    def test_declared_launch_command_wins_and_is_split_with_shlex(self):
        entry = dict(ENTRY,
                     launch_command="python C:/dist/ralphman/server.py "
                                    "--root C:/elsewhere --port 9999")
        # Even with a control-plane address known, a template entry
        # deliberately falls back: no derived flag is appended.
        argv = launch.derive_launch_command(
            entry, "http://127.0.0.1:8100")
        self.assertEqual(argv, [
            "python", "C:/dist/ralphman/server.py",
            "--root", "C:/elsewhere", "--port", "9999",
        ])
        # The derived flags must NOT be appended on top of a template.
        self.assertNotIn("--data-dir", argv)
        self.assertNotIn("--instance", argv)
        self.assertNotIn("--control-plane-url", argv)

    def test_blank_launch_command_falls_back_to_derivation(self):
        # Entries created before the field existed carry the empty
        # default: derivation must still apply.
        for blank in ("", "   ", None):
            with self.subTest(launch_command=blank):
                entry = dict(ENTRY, launch_command=blank)
                self.assertEqual(build_launch_command(entry),
                                 build_launch_command(dict(ENTRY)))

    def test_default_server_root_falls_back_to_the_control_plane_checkout(self):
        root = launch.default_server_root(ENTRY)
        # The control plane's own checkout: under the src layout the
        # directory holding server.py is ``src/ralphman/``, two levels
        # up from the registry package.
        self.assertTrue(os.path.isfile(os.path.join(root, "server.py")))
        self.assertTrue(root.endswith(os.path.join("src", "ralphman")))
        self.assertEqual(
            launch.default_server_root(dict(ENTRY, dist_dir="D:/dist")),
            "D:/dist")

    # -- status transitions ----------------------------------------------------

    def test_launch_spawns_with_built_command_and_reports_running(self):
        proc = self._spawn()
        result = self.manager.launch(ENTRY)
        # The manager derives the argv with ITS control-plane address:
        # same command as the module-level builder when handed the
        # same base.
        self.assertEqual(
            self.spawner.argv,
            build_launch_command(ENTRY,
                                 self.manager._control_plane_base()))
        self.assertEqual(result["status"], "running")
        self.assertTrue(result["managed"])
        self.assertEqual(result["pid"], proc.pid)
        self.assertEqual(result["port"], 8123)
        self.assertIsNone(result["last_error"])

    def test_status_stopped_when_never_launched(self):
        result = self.manager.status(ENTRY)
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(result["managed"])
        self.assertIsNone(result["pid"])

    def test_status_running_false_when_process_died_externally(self):
        proc = self._spawn()
        self.manager.launch(ENTRY)
        self._alive_pids.discard(proc.pid)  # external kill
        result = self.manager.status(ENTRY)
        self.assertEqual(result["status"], "stopped")
        self.assertFalse(result["managed"])
        self.assertIsNone(result["pid"])

    def test_launch_refuses_double_launch_while_running(self):
        self._spawn()
        self.manager.launch(ENTRY)
        with self.assertRaises(RuntimeError):
            self.manager.launch(ENTRY)
        # The second attempt must not spawn again.
        self.assertEqual(len(self.spawner.argvs), 1)

    def test_is_running_reflects_liveness(self):
        proc = self._spawn()
        self.manager.launch(ENTRY)
        self.assertTrue(self.manager.is_running(ENTRY["id"]))
        self._alive_pids.discard(proc.pid)
        self.assertFalse(self.manager.is_running(ENTRY["id"]))

    # -- stop path --------------------------------------------------------------

    def test_stop_terminates_gracefully_and_stops(self):
        # The graceful request ends the process, so the wait loop sees
        # the exit on its first check and no fallback kill is needed.
        proc = self._spawn(exit_on_terminate=True)
        self.manager.launch(ENTRY)
        result = self.manager.stop(ENTRY)
        self.assertEqual(proc.terminate_calls, 1)
        self.assertEqual(proc.kill_calls, 0)
        self.assertEqual(result["status"], "stopped")

    def test_stop_falls_back_to_kill_after_grace(self):
        proc = self._spawn()
        self.manager.launch(ENTRY)
        # terminate() is a no-op: the process ignores the graceful
        # request and stays alive past the grace deadline, so the
        # manager must kill it.
        result = self.manager.stop(ENTRY, grace_seconds=5.0)
        self.assertEqual(proc.terminate_calls, 1)
        self.assertEqual(proc.kill_calls, 1)
        self.assertEqual(result["status"], "stopped")

    def test_stop_of_not_running_instance_is_noop(self):
        result = self.manager.stop(ENTRY)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(self.spawner.argvs, [])

    # -- launcher log ----------------------------------------------------------

    def test_launcher_log_records_launch_line_and_stop(self):
        self._spawn()
        self.manager.launch(ENTRY)
        log_path = os.path.join(self.tmpdir, "alpha-launch.log")
        self.assertTrue(os.path.isfile(log_path))
        with open(log_path, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("launching: %s" % launch.resolve_python_interpreter(),
                      content)
        for flag in ("--root C:/workspaces/alpha",
                     "--data-dir C:/workspaces/alpha-data",
                     "--port 8123"):
            self.assertIn(flag, content)
        self.assertIn("pid=4242", content)
        self.manager.stop(ENTRY)
        with open(log_path, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("stop requested (pid=4242)", content)
        # The exit line completes the launch/exit evidence pair.
        self.assertIn("server exited with code 0", content)

    def test_launcher_log_exit_line_records_kill_fallback_code(self):
        # When the graceful request is ignored and the fallback kill
        # fires, the exit line still lands — with whatever return code
        # the process actually carries.
        self._spawn()
        self.manager.launch(ENTRY)
        self.manager.stop(ENTRY, grace_seconds=5.0)
        log_path = os.path.join(self.tmpdir, "alpha-launch.log")
        with open(log_path, encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("stop requested (pid=4242)", content)
        self.assertIn("server exited with code", content)

    def test_launcher_log_lands_in_control_plane_data_dir(self):
        self._spawn()
        self.manager.launch(ENTRY)
        self.assertTrue(
            os.path.isfile(os.path.join(self.tmpdir, "alpha-launch.log")))
        # The instance's own data dir must not receive the launcher log.
        self.assertFalse(
            os.path.exists(os.path.join("C:/workspaces/alpha-data")))


class _RecordingSpawner:
    """Fake spawner: records argv, returns the scripted fake process."""

    def __init__(self):
        self.argvs = []
        self.proc = None

    @property
    def argv(self):
        return self.argvs[-1] if self.argvs else None

    def __call__(self, argv):
        self.argvs.append(list(argv))
        return self.proc


if __name__ == "__main__":
    unittest.main()
