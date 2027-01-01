#!/usr/bin/env python3
"""Unit tests for ``goals_api.read_run`` per-iteration token totals,
as exercised from the server test suite.

Split out of the former ``test_server.py``. The shared harness lives in
``server_helpers.py``.

Run with:  python -m unittest ralphman.tests.server.test_server_run_tokens -v
"""

import json
import os
import shutil
import tempfile
import unittest

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The tree root hosts the shared helper modules; the per-file
# discover run only puts this subfolder on sys.path.
from server_helpers import (  # noqa: F401
    goals_api,
    paths,
)


class ReadRunTokensTest(unittest.TestCase):
    """goals_api.read_run exposes per-iteration token totals.

    The totals are completion-only: summed from the exported
    assistant events' usage through the shared token_usage helper, so
    they match the engine-recorded ``iterations.tokens`` for the same
    iteration. Runs recorded before usage existed report ``None`` so
    the Runs view can hide the tokens part.
    """

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig_runs_dir = paths.RUNS_DIR
        paths.RUNS_DIR = os.path.join(self.tmpdir, ".ralph")
        os.makedirs(paths.RUNS_DIR)

    def tearDown(self):
        paths.RUNS_DIR = self._orig_runs_dir
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_run(self, run_id, events_by_iteration):
        run_dir = os.path.join(paths.RUNS_DIR, run_id)
        os.makedirs(run_dir)
        for iteration, events in events_by_iteration.items():
            path = os.path.join(run_dir, "iter-%02d.jsonl" % iteration)
            with open(path, "w", encoding="utf-8") as fh:
                for event in events:
                    fh.write(json.dumps(event) + "\n")
        return run_dir

    def test_sums_completion_tokens_per_iteration(self):
        self._make_run("20261207-181619-848154", {
            1: [
                {"event": "iteration_start", "iteration": 1},
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                           "total_tokens": 120}},
                {"event": "assistant", "step": 2, "content": "b",
                 "usage": {"prompt_tokens": 50, "completion_tokens": 10,
                           "total_tokens": 60}},
            ],
            2: [
                {"event": "assistant", "step": 1, "content": "c",
                 "usage": {"prompt_tokens": 5, "completion_tokens": 5,
                           "total_tokens": 10}},
            ],
        })
        run = goals_api.read_run("20261207-181619-848154")
        self.assertEqual(run["iterations"], [1, 2])
        # Completion only: 20 + 10 = 30 and 5. The old prompt-inclusive
        # summing would have reported 180 and 10.
        self.assertEqual(run["iteration_tokens"], {"1": 30, "2": 5})

    def test_growing_prompt_is_not_summed(self):
        # Regression: prompt tokens are the running context,
        # re-sent on every call. The old arithmetic summed
        # total_tokens (= prompt + completion) per call and inflated
        # the total by an order of magnitude; the recomputed total must
        # be the completion sum only.
        self._make_run("20261207-190000-000000", {
            1: [
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": {"prompt_tokens": 1000, "completion_tokens": 30,
                           "total_tokens": 1030}},
                {"event": "assistant", "step": 2, "content": "b",
                 "usage": {"prompt_tokens": 2500, "completion_tokens": 40,
                           "total_tokens": 2540}},
                {"event": "assistant", "step": 3, "content": "c",
                 "usage": {"prompt_tokens": 4000, "completion_tokens": 50,
                           "total_tokens": 4050}},
            ],
        })
        run = goals_api.read_run("20261207-190000-000000")
        # 30 + 40 + 50 = 120. The old summing would have reported
        # 1030 + 2540 + 4050 = 7620.
        self.assertEqual(run["iteration_tokens"], {"1": 120})

    def test_malformed_usage_is_skipped(self):
        # A call whose usage is missing prompt_tokens is unusable and
        # contributes nothing (shared helper convention).
        self._make_run("20261207-200000-000000", {
            1: [
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": {"completion_tokens": 99}},
                {"event": "assistant", "step": 2, "content": "b",
                 "usage": {"prompt_tokens": 100,
                           "completion_tokens": 20,
                           "total_tokens": 120}},
            ],
        })
        run = goals_api.read_run("20261207-200000-000000")
        self.assertEqual(run["iteration_tokens"], {"1": 20})

    def test_null_usage_reports_none(self):
        # Runs recorded before usage existed: usage is None (or absent).
        self._make_run("20261207-180000-000000", {
            1: [
                {"event": "assistant", "step": 1, "content": "a",
                 "usage": None},
                {"event": "assistant", "step": 2, "content": "b"},
            ],
        })
        run = goals_api.read_run("20261207-180000-000000")
        self.assertEqual(run["iteration_tokens"], {"1": None})


if __name__ == "__main__":
    unittest.main()
