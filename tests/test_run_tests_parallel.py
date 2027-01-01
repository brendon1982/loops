#!/usr/bin/env python3
"""Tests for ``run_tests_parallel.py``.

Covers:
* discovery: every Python test module in the repo is found exactly once
* sharding: deterministic order, every task assigned exactly once,
  balanced shard sizes
* summary formatting: per-module rows, totals, failure listing
* exit-code propagation: a failing dummy module makes the runner exit
  non-zero (verified end-to-end via ``_run_one`` and ``main``)
"""

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

# Repo root: this module lives in ``tests/``, so the root is one level
# up. It goes on ``sys.path`` so ``run_tests_parallel`` (a root-level
# script, not an installed module) imports.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import run_tests_parallel as rtp  # noqa: E402


class DiscoverTasksTest(unittest.TestCase):
    def test_every_test_module_found_exactly_once(self):
        tasks = rtp.discover_tasks()
        labels = [t[0] for t in tasks]
        self.assertEqual(len(labels), len(set(labels)),
                         "duplicate module labels: %s" % labels)

        # Cross-check against a raw walk of the known test directories
        # (recursive: every tree is subfolderized). The trees live
        # under the src layout, but the labels stay tree-relative (the
        # runner's documented convention), so the expected labels are
        # the same ones the pre-move walk produced.
        expected = set()
        for rel_dir, walk_dir in (
                ("tests", os.path.join("tests")),
                ("tools", os.path.join("tools")),
                (os.path.join("shared", "tests"),
                 os.path.join("src", "ralphman", "shared", "tests")),
                (os.path.join("ralphman", "tests"),
                 os.path.join("src", "ralphman", "tests")),
                (os.path.join("ralphman", "loop", "tests"),
                 os.path.join("src", "ralphman", "loop", "tests"))):
            d = os.path.join(ROOT, walk_dir)
            for dirpath, _dirnames, filenames in os.walk(d):
                if "__pycache__" in dirpath.split(os.sep):
                    continue
                for f in filenames:
                    if f.startswith("test_") and f.endswith(".py"):
                        rel = os.path.relpath(
                            os.path.join(dirpath, f[:-3]),
                            os.path.join(ROOT, walk_dir))
                        expected.add(rel_dir.replace(os.sep, "/") + "/" +
                                     rel.replace(os.sep, "/"))
        self.assertEqual(set(labels), expected)

    def test_discovery_is_sorted_and_deterministic(self):
        first = rtp.discover_tasks()
        second = rtp.discover_tasks()
        self.assertEqual([t[0] for t in first], [t[0] for t in second])
        labels = [t[0] for t in first]
        self.assertEqual(labels, sorted(labels))

    def test_ralphman_modules_run_from_repo_root(self):
        # The migrations modules import ``from ralphman import ...`` and
        # need the repo root as cwd. (The original test_migrations /
        # test_board_migrations modules were split into per-area modules;
        # one from each family stands in for the pair.)
        tasks = dict((t[0], t) for t in rtp.discover_tasks())
        for label in ("ralphman/tests/migrations/test_migrations_registry",
                      "ralphman/tests/board/test_board_migrations_backfill"):
            self.assertIn(label, tasks)
            self.assertEqual(tasks[label][1], ROOT)
            # Package-tree convention: the task runs the module as a
            # dotted module name from the repo root.
            argv = tasks[label][2]
            dotted = argv[argv.index("-m") + 2]
            self.assertTrue(dotted.startswith("ralphman.tests."), dotted)


class ShardTest(unittest.TestCase):
    def _tasks(self, n):
        return [("mod%02d" % i, ".", ["x"]) for i in range(n)]

    def test_every_task_assigned_exactly_once(self):
        tasks = self._tasks(17)
        for n in (1, 2, 3, 5, 16, 17, 100):
            shards = rtp.shard(tasks, n)
            flat = [t for s in shards for t in s]
            self.assertEqual(sorted(flat), sorted(tasks),
                             "n=%d lost or duplicated tasks" % n)

    def test_deterministic_order(self):
        tasks = self._tasks(10)
        a = rtp.shard(tasks, 3)
        b = rtp.shard(tasks, 3)
        self.assertEqual(a, b)

    def test_balanced_by_count(self):
        tasks = self._tasks(10)
        shards = rtp.shard(tasks, 3)
        sizes = sorted(len(s) for s in shards)
        self.assertEqual(sizes, [3, 3, 4])

    def test_more_workers_than_tasks(self):
        tasks = self._tasks(3)
        shards = rtp.shard(tasks, 8)
        self.assertEqual(len(shards), 3)
        self.assertTrue(all(len(s) == 1 for s in shards))

    def test_empty_task_list(self):
        self.assertEqual(rtp.shard([], 4), [])


class FormatSummaryTest(unittest.TestCase):
    def test_all_pass(self):
        results = [("a", True, 1.5, "", 4), ("b", True, 2.25, "", 6)]
        lines, failed = rtp.format_summary(results)
        self.assertEqual(failed, [])
        self.assertIn("PASS", lines[0])
        self.assertIn("4 tests", lines[0])
        self.assertIn("1.50s", lines[0])
        self.assertIn("2.25s", lines[1])
        self.assertIn("PASS", lines[-1])
        self.assertIn("10 tests", lines[-1])
        self.assertIn("3.75s", lines[-1])

    def test_failure_listed(self):
        results = [("a", True, 1.0, "", 3), ("b", False, 2.0, "boom", None)]
        lines, failed = rtp.format_summary(results)
        self.assertEqual(failed, ["b"])
        self.assertIn("FAIL", lines[1])
        self.assertIn("FAIL", lines[-1])
        self.assertIn("3 tests", lines[-1])
        self.assertIn("3.00s", lines[-1])

    def test_count_tests_parses_unittest_summary(self):
        out = (".....\n"
               "----------------------------------------------------------------------\n"
               "Ran 17 tests in 0.312s\n"
               "\nOK\n")
        self.assertEqual(rtp._count_tests(out), 17)

    def test_count_tests_returns_none_without_summary(self):
        self.assertIsNone(rtp._count_tests("could not start: boom"))


class RunOneTest(unittest.TestCase):
    def test_passing_module(self):
        # Pick a fast, dependency-free module.
        tasks = dict((t[0], t) for t in rtp.discover_tasks())
        task = tasks["tests/guardrails/test_nudge"]
        got_label, ok, elapsed, output, count = rtp._run_one(task)
        self.assertEqual(got_label, "tests/guardrails/test_nudge")
        self.assertTrue(ok, output)
        self.assertGreaterEqual(elapsed, 0.0)
        self.assertIsNotNone(count)
        self.assertGreater(count, 0)

    def test_failing_dummy_module_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = os.path.join(tmp, "test_dummy_fail.py")
            with open(mod, "w") as fh:
                fh.write("import unittest\n"
                         "class T(unittest.TestCase):\n"
                         "    def test_fail(self):\n"
                         "        self.assertTrue(False)\n")
            task = ("test_dummy_fail", tmp,
                    [sys.executable, "-m", "unittest", "test_dummy_fail"])
            label, ok, _elapsed, output, _count = rtp._run_one(task)
            self.assertEqual(label, "test_dummy_fail")
            self.assertFalse(ok)
            self.assertIn("FAILED", output)

    def test_unstartable_command_reports_failure(self):
        task = ("nope", ROOT, [os.path.join(ROOT, "definitely-not-a-real-"
                                            "binary.exe")])
        label, ok, _elapsed, output, count = rtp._run_one(task)
        self.assertEqual(label, "nope")
        self.assertFalse(ok)
        self.assertIn("could not start", output)
        self.assertIsNone(count)


class WriteFailureLogsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="rtp-logs-")

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _results(self):
        return [("tests/test_a", True, 1.0, "ok output", 3),
                ("tests/test_b", False, 2.0, "boom output", None)]

    def test_no_logs_written_on_green_run(self):
        log_dir = os.path.join(self._tmp, "runs")
        out = rtp.write_failure_logs(self._results(), [], None, True,
                                     "skipped", 3.0, 3, log_dir=log_dir)
        self.assertIsNone(out)
        self.assertFalse(os.path.exists(log_dir))

    def test_failure_writes_per_module_logs_and_summary(self):
        log_dir = os.path.join(self._tmp, "runs")
        results = self._results()
        run_dir = rtp.write_failure_logs(results, ["tests/test_b"], None,
                                         True, "skipped", 3.0, 3,
                                         log_dir=log_dir)
        self.assertIsNotNone(run_dir)
        # Only the failed module gets a log; passing modules do not.
        self.assertTrue(os.path.isfile(
            os.path.join(run_dir, "tests_test_b.log")))
        self.assertFalse(os.path.isfile(
            os.path.join(run_dir, "tests_test_a.log")))
        with open(os.path.join(run_dir, "tests_test_b.log")) as fh:
            self.assertIn("boom output", fh.read())
        with open(os.path.join(run_dir, "summary.txt")) as fh:
            summary = fh.read()
        self.assertIn("VERDICT: FAIL", summary)
        self.assertIn("tests/test_b", summary)

    def test_js_failure_writes_js_log(self):
        log_dir = os.path.join(self._tmp, "runs")
        run_dir = rtp.write_failure_logs([], [], "js boom", False, "FAIL",
                                         1.0, 0, log_dir=log_dir)
        self.assertIsNotNone(run_dir)
        with open(os.path.join(run_dir, "js.log")) as fh:
            self.assertIn("js boom", fh.read())

    def test_ruff_failure_writes_summary_verdict(self):
        # A lint-only failure (no module failures) must still persist a
        # run folder whose summary carries the FAIL verdict and the ruff
        # line, so an agent can read the finding without re-running.
        log_dir = os.path.join(self._tmp, "runs")
        run_dir = rtp.write_failure_logs([], [], None, True, "skipped",
                                         1.0, 0, log_dir=log_dir,
                                         ruff_ok=False,
                                         ruff_summary="FAIL")
        self.assertIsNotNone(run_dir)
        with open(os.path.join(run_dir, "summary.txt")) as fh:
            summary = fh.read()
        self.assertIn("VERDICT: FAIL", summary)
        self.assertIn("ruff:   FAIL", summary)

    def test_ruff_skipped_reported_in_summary(self):
        # When the gate is skipped (--no-ruff) but a module fails, the
        # summary must say the gate was skipped, not that it passed.
        log_dir = os.path.join(self._tmp, "runs")
        run_dir = rtp.write_failure_logs(self._results(), ["tests/test_b"],
                                         None, True, "skipped", 3.0, 3,
                                         log_dir=log_dir,
                                         ruff_ok=True,
                                         ruff_summary="skipped (--no-ruff)")
        self.assertIsNotNone(run_dir)
        with open(os.path.join(run_dir, "summary.txt")) as fh:
            self.assertIn("ruff:   skipped (--no-ruff)", fh.read())

    def test_semgrep_failure_writes_summary_verdict(self):
        # Same guarantee for the semgrep gate: a rule-finding-only failure
        # must persist a run folder whose summary carries the FAIL verdict
        # and the semgrep line.
        log_dir = os.path.join(self._tmp, "runs")
        run_dir = rtp.write_failure_logs([], [], None, True, "skipped",
                                         1.0, 0, log_dir=log_dir,
                                         ruff_ok=True,
                                         semgrep_ok=False,
                                         semgrep_summary="FAIL")
        self.assertIsNotNone(run_dir)
        with open(os.path.join(run_dir, "summary.txt")) as fh:
            summary = fh.read()
        self.assertIn("VERDICT: FAIL", summary)
        self.assertIn("semgrep: FAIL", summary)


class MainExitCodeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="rtp-test-")
        self._mod = os.path.join(self._tmp, "test_dummy_fail.py")
        with open(self._mod, "w") as fh:
            fh.write("import unittest\n"
                     "class T(unittest.TestCase):\n"
                     "    def test_fail(self):\n"
                     "        self.assertTrue(False)\n")

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_main_returns_nonzero_on_failing_module(self):
        # Run main() end-to-end against a real failing dummy module in a
        # fresh subprocess; the runner must exit non-zero.
        original = rtp.discover_tasks
        task = ("tests/test_dummy_fail", self._tmp,
                [sys.executable, "-m", "unittest", "test_dummy_fail"])

        def fake_discover():
            return [task]

        rtp.discover_tasks = fake_discover
        old_argv = sys.argv
        sys.argv = ["run_tests_parallel.py", "-j", "1"]
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = rtp.main()
        finally:
            rtp.discover_tasks = original
            sys.argv = old_argv
        self.assertEqual(rc, 1)
        self.assertIn("FAIL", buf.getvalue())
        self.assertIn("VERDICT: FAIL", buf.getvalue())
        # A failing run persists its output under .failed-test-runs/.
        self.assertIn("logs:", buf.getvalue())
        runs_dir = os.path.join(ROOT, ".failed-test-runs")
        self.assertTrue(os.path.isdir(runs_dir))
        self.assertTrue(os.listdir(runs_dir), "no run folder written")

    def test_main_list_exits_zero(self):
        buf = io.StringIO()
        old_argv = sys.argv
        sys.argv = ["run_tests_parallel.py", "--list"]
        try:
            with redirect_stdout(buf):
                rc = rtp.main()
        finally:
            sys.argv = old_argv
        self.assertEqual(rc, 0)
        self.assertIn("ralphman/loop/tests/", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
