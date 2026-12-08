#!/usr/bin/env python3
"""Unit tests for ralph_feeder.py."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "ralphman"))
import ralph_feeder  # noqa: E402
import settings as loop_settings  # noqa: E402


class ClearProgressFileTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.progress_file = os.path.join(self.tmpdir, "PROGRESS.md")
        self._orig_progress_file = ralph_feeder.PROGRESS_FILE
        ralph_feeder.PROGRESS_FILE = self.progress_file

    def tearDown(self):
        ralph_feeder.PROGRESS_FILE = self._orig_progress_file
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_clears_existing_contents(self):
        with open(self.progress_file, "w", encoding="utf-8") as fh:
            fh.write("# Progress\n\nLots of old notes.\n")
        ralph_feeder.clear_progress_file()
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_creates_file_when_missing(self):
        self.assertFalse(os.path.exists(self.progress_file))
        ralph_feeder.clear_progress_file()
        self.assertTrue(os.path.exists(self.progress_file))
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_does_not_raise_when_write_fails(self):
        # Point at a path that cannot be opened (a directory).
        ralph_feeder.PROGRESS_FILE = self.tmpdir
        ralph_feeder.clear_progress_file()  # must not raise


class PromoteGoalFileTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.goals_dir = os.path.join(self.tmpdir, "goals")
        os.makedirs(self.goals_dir)
        self.goal_file = os.path.join(self.tmpdir, "GOAL.md")
        self.progress_file = os.path.join(self.tmpdir, "PROGRESS.md")
        self._orig = (ralph_feeder.GOALS_DIR, ralph_feeder.GOAL_FILE,
                      ralph_feeder.PROGRESS_FILE)
        ralph_feeder.GOALS_DIR = self.goals_dir
        ralph_feeder.GOAL_FILE = self.goal_file
        ralph_feeder.PROGRESS_FILE = self.progress_file

    def tearDown(self):
        (ralph_feeder.GOALS_DIR, ralph_feeder.GOAL_FILE,
         ralph_feeder.PROGRESS_FILE) = self._orig
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_promote_moves_goal_and_clears_progress(self):
        self._write(os.path.join(self.goals_dir, "goal-a.md"), "Goal A")
        self._write(self.progress_file, "# Progress\n\nOld notes.\n")
        self.assertTrue(ralph_feeder.promote_goal_file())
        with open(self.goal_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "Goal A")
        self.assertFalse(os.path.exists(os.path.join(self.goals_dir, "goal-a.md")))
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_progress_cleared_before_each_new_loop(self):
        # Simulate two consecutive loops: progress written between loops
        # must be cleared again when the next goal is promoted.
        self._write(os.path.join(self.goals_dir, "goal-a.md"), "Goal A")
        self._write(os.path.join(self.goals_dir, "goal-b.md"), "Goal B")
        self.assertTrue(ralph_feeder.promote_goal_file())
        self._write(self.progress_file, "Progress from loop A.\n")
        self.assertTrue(ralph_feeder.promote_goal_file())
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "")

    def test_no_goal_file_leaves_progress_untouched(self):
        self._write(self.progress_file, "# Progress\n\nKeep me.\n")
        self.assertFalse(ralph_feeder.promote_goal_file())
        with open(self.progress_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "# Progress\n\nKeep me.\n")


class InstanceSuffixTests(unittest.TestCase):
    def test_none_gives_empty_suffix(self):
        self.assertEqual(ralph_feeder.instance_suffix(None), "")

    def test_blank_name_gives_empty_suffix(self):
        self.assertEqual(ralph_feeder.instance_suffix("  "), "")

    def test_name_is_prefixed_with_dash(self):
        self.assertEqual(ralph_feeder.instance_suffix("beta"), "-beta")

    def test_unsafe_characters_are_replaced(self):
        self.assertEqual(ralph_feeder.instance_suffix("my inst/ance"),
                         "-my-inst-ance")

    def test_all_unsafe_name_falls_back(self):
        self.assertEqual(ralph_feeder.instance_suffix("///"), "-instance")


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = (ralph_feeder.ROOT, ralph_feeder.GOALS_DIR,
                      ralph_feeder.GOAL_FILE, ralph_feeder.PROGRESS_FILE,
                      ralph_feeder.RALPH_CMD, ralph_feeder.INSTANCE,
                      ralph_feeder.LOOP_PID_FILE, ralph_feeder.SETTINGS_STORE)

    def tearDown(self):
        (ralph_feeder.ROOT, ralph_feeder.GOALS_DIR, ralph_feeder.GOAL_FILE,
         ralph_feeder.PROGRESS_FILE, ralph_feeder.RALPH_CMD,
         ralph_feeder.INSTANCE, ralph_feeder.LOOP_PID_FILE,
         ralph_feeder.SETTINGS_STORE) = self._orig
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_workspace_sets_root_relative_paths(self):
        ralph_feeder.configure(workspace=self.tmpdir)
        self.assertEqual(ralph_feeder.ROOT, os.path.abspath(self.tmpdir))
        self.assertEqual(ralph_feeder.GOALS_DIR,
                         os.path.join(self.tmpdir, "goals"))
        self.assertEqual(ralph_feeder.GOAL_FILE,
                         os.path.join(self.tmpdir, "GOAL.md"))
        self.assertEqual(ralph_feeder.PROGRESS_FILE,
                         os.path.join(self.tmpdir, "PROGRESS.md"))
        self.assertEqual(ralph_feeder.RALPH_CMD,
                         os.path.join(self.tmpdir, "ralph.cmd"))

    def test_explicit_goals_dir_overrides_workspace_goals(self):
        goals = os.path.join(self.tmpdir, "queue")
        ralph_feeder.configure(workspace=self.tmpdir, goals=goals)
        self.assertEqual(ralph_feeder.GOALS_DIR, os.path.abspath(goals))
        # GOAL.md still comes from the workspace, not the goals dir.
        self.assertEqual(ralph_feeder.GOAL_FILE,
                         os.path.join(self.tmpdir, "GOAL.md"))

    def test_instance_suffixes_pid_and_settings_files(self):
        ralph_feeder.configure(workspace=self.tmpdir, instance="beta")
        self.assertEqual(ralph_feeder.INSTANCE, "beta")
        self.assertTrue(ralph_feeder.LOOP_PID_FILE.endswith("loop-beta.pid"))
        self.assertTrue(ralph_feeder.SETTINGS_STORE.path.endswith("settings-beta.json"))

    def test_no_instance_keeps_unsuffixed_files(self):
        ralph_feeder.configure(workspace=self.tmpdir)
        self.assertIsNone(ralph_feeder.INSTANCE)
        self.assertTrue(ralph_feeder.LOOP_PID_FILE.endswith("loop.pid"))
        self.assertTrue(ralph_feeder.SETTINGS_STORE.path.endswith("settings.json"))

    def test_configure_restores_defaults_without_arguments(self):
        ralph_feeder.configure(workspace=self.tmpdir, instance="beta")
        ralph_feeder.configure()
        self.assertEqual(ralph_feeder.ROOT,
                         os.path.dirname(os.path.abspath(ralph_feeder.__file__)))
        self.assertTrue(ralph_feeder.LOOP_PID_FILE.endswith("loop.pid"))
        self.assertTrue(ralph_feeder.SETTINGS_STORE.path.endswith("settings.json"))


class ParseArgsTests(unittest.TestCase):
    def test_defaults_are_none(self):
        args = ralph_feeder.parse_args([])
        self.assertIsNone(args.workspace)
        self.assertIsNone(args.goals)
        self.assertIsNone(args.instance)

    def test_flags_are_parsed(self):
        args = ralph_feeder.parse_args(["--workspace", "/tmp/ws",
                                        "--goals", "/tmp/q",
                                        "--instance", "beta"])
        self.assertEqual(args.workspace, "/tmp/ws")
        self.assertEqual(args.goals, "/tmp/q")
        self.assertEqual(args.instance, "beta")


class LoopPidFileTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = ralph_feeder.LOOP_PID_FILE

    def tearDown(self):
        ralph_feeder.LOOP_PID_FILE = self._orig
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_write_then_clear(self):
        pid_file = os.path.join(self.tmpdir, "loop-beta.pid")
        ralph_feeder.LOOP_PID_FILE = pid_file
        ralph_feeder._write_loop_pid(4321)
        with open(pid_file, "r", encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "4321")
        ralph_feeder._clear_loop_pid()
        self.assertFalse(os.path.exists(pid_file))

    def test_write_does_not_raise_on_failure(self):
        ralph_feeder.LOOP_PID_FILE = os.path.join(self.tmpdir, "no-such-dir",
                                                  "loop.pid")
        ralph_feeder._write_loop_pid(1)  # must not raise


class LoadLoopSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = ralph_feeder.SETTINGS_STORE

    def tearDown(self):
        ralph_feeder.SETTINGS_STORE = self._orig
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_reads_instance_settings_file(self):
        path = os.path.join(self.tmpdir, "settings-beta.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"maxSteps": 7}')
        ralph_feeder.SETTINGS_STORE = loop_settings.SettingsStore(path=path)
        settings, error = ralph_feeder.load_loop_settings()
        self.assertIsNone(error)
        self.assertEqual(settings["maxSteps"], 7)

    def test_missing_file_returns_defaults(self):
        ralph_feeder.SETTINGS_STORE = loop_settings.SettingsStore(
            path=os.path.join(self.tmpdir, "nope.json"))
        settings, error = ralph_feeder.load_loop_settings()
        self.assertIsNone(error)
        self.assertEqual(settings, loop_settings.default_settings())

    def test_invalid_file_returns_error(self):
        path = os.path.join(self.tmpdir, "settings-beta.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        ralph_feeder.SETTINGS_STORE = loop_settings.SettingsStore(path=path)
        settings, error = ralph_feeder.load_loop_settings()
        self.assertIsNone(settings)
        self.assertIsNotNone(error)


class RunRalphLoopTests(unittest.TestCase):
    """run_ralph_loop() must pass --workspace and use instance files."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = (ralph_feeder.ROOT, ralph_feeder.RALPH_CMD,
                      ralph_feeder.SETTINGS_STORE, ralph_feeder.LOOP_PID_FILE)
        self._orig_popen = ralph_feeder.subprocess.Popen
        self._orig_name = ralph_feeder.os.name
        ralph_feeder.os.name = "posix"  # force the bash branch (easy to fake)

    def tearDown(self):
        (ralph_feeder.ROOT, ralph_feeder.RALPH_CMD,
         ralph_feeder.SETTINGS_STORE, ralph_feeder.LOOP_PID_FILE) = self._orig
        ralph_feeder.subprocess.Popen = self._orig_popen
        ralph_feeder.os.name = self._orig_name
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _fake_popen(self, captured):
        class FakeProcess:
            pid = 4242

            def wait(self):
                return 0

        def fake_popen(command, cwd=None):
            captured["command"] = command
            captured["cwd"] = cwd
            return FakeProcess()

        ralph_feeder.subprocess.Popen = fake_popen

    def test_passes_workspace_flag_and_cwd(self):
        ralph_feeder.ROOT = self.tmpdir
        ralph_feeder.RALPH_CMD = os.path.join(self.tmpdir, "ralph.sh")
        open(ralph_feeder.RALPH_CMD, "w").close()
        ralph_feeder.SETTINGS_STORE = loop_settings.SettingsStore(
            path=os.path.join(self.tmpdir, "settings.json"))
        ralph_feeder.LOOP_PID_FILE = os.path.join(self.tmpdir, "loop.pid")
        captured = {}
        self._fake_popen(captured)
        self.assertTrue(ralph_feeder.run_ralph_loop())
        self.assertEqual(captured["cwd"], self.tmpdir)
        self.assertIn("--workspace", captured["command"])
        self.assertEqual(captured["command"][-1], self.tmpdir)
        self.assertEqual(captured["command"][-2], "--workspace")

    def test_missing_ralph_cmd_returns_false(self):
        ralph_feeder.ROOT = self.tmpdir
        ralph_feeder.RALPH_CMD = os.path.join(self.tmpdir, "ralph.sh")
        captured = {}
        self._fake_popen(captured)
        self.assertFalse(ralph_feeder.run_ralph_loop())
        self.assertNotIn("command", captured)

    def test_invalid_settings_returns_false(self):
        ralph_feeder.ROOT = self.tmpdir
        ralph_feeder.RALPH_CMD = os.path.join(self.tmpdir, "ralph.sh")
        open(ralph_feeder.RALPH_CMD, "w").close()
        bad = os.path.join(self.tmpdir, "settings-beta.json")
        with open(bad, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        ralph_feeder.SETTINGS_STORE = loop_settings.SettingsStore(path=bad)
        captured = {}
        self._fake_popen(captured)
        self.assertFalse(ralph_feeder.run_ralph_loop())

    def test_loop_pid_written_and_cleared(self):
        ralph_feeder.ROOT = self.tmpdir
        ralph_feeder.RALPH_CMD = os.path.join(self.tmpdir, "ralph.sh")
        open(ralph_feeder.RALPH_CMD, "w").close()
        ralph_feeder.SETTINGS_STORE = loop_settings.SettingsStore(
            path=os.path.join(self.tmpdir, "settings.json"))
        pid_file = os.path.join(self.tmpdir, "loop-beta.pid")
        ralph_feeder.LOOP_PID_FILE = pid_file
        captured = {}
        self._fake_popen(captured)
        self.assertTrue(ralph_feeder.run_ralph_loop())
        self.assertFalse(os.path.exists(pid_file))  # cleared after the loop


if __name__ == "__main__":
    unittest.main()
