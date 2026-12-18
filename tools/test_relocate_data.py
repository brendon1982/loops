"""Unit tests for the data-directory relocation tool (relocate_data).

Covers the four behaviours the tool exists to guarantee:

* dry-run prints the full plan and touches nothing;
* copy-verify-remove moves the carried entries and leaves the source
  empty (lock/pid never carried, removed from the source after);
* a live data dir is refused (pid-stamp and held-lock signals);
* ``--move`` cuts over to an empty target and refuses a non-empty one.

Plus the idempotency story (a partially populated target converges)
and the CLI surface (``main`` return codes).

Run with:  python -m unittest tools.test_relocate_data -v
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ralphman"))

from shared import network_guard  # noqa: E402

from tools import relocate_data  # noqa: E402
from ralphman import data_dir_lock  # noqa: E402


def setUpModule():
    network_guard.setUpModule()


def tearDownModule():
    network_guard.tearDownModule()


def _write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file_obj:
        file_obj.write(content)


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as file_obj:
        return file_obj.read()


def _build_fixture(root: str) -> str:
    """A fake data dir with the real shape: databases, settings, log,
    goal DB, export tree, and the dead-server lock/pid pair."""
    data = os.path.join(root, "data")
    _write(os.path.join(data, "board.db"), "BOARD-DATA")
    _write(os.path.join(data, "chats.db"), "CHATS-DATA")
    _write(os.path.join(data, "settings.json"), json.dumps({"a": 1}))
    _write(os.path.join(data, "server.log"), "log line\n")
    _write(os.path.join(data, "goals", "goal-abc.db"), "GOAL-DATA")
    _write(os.path.join(data, ".ralph", "run-1", "config.json"),
           json.dumps({"run": 1}))
    _write(os.path.join(data, ".ralph", "run-1", "iter-01.jsonl"),
           '{"event": "iteration_start"}\n')
    # Dead-server metadata: PID far out of range is unverifiable on
    # some platforms, so tests inject the liveness probe explicitly.
    _write(os.path.join(data, "server.lock"), "")
    _write(os.path.join(data, "server.pid"),
           json.dumps({"pid": 424242, "started": "2026-01-01T00:00:00"}))
    return data


class RelocateTestCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="relocate-test-")
        self.source = _build_fixture(self.tmp)
        self.target = os.path.join(self.tmp, "moved", "data")
        # 424242 is not a real probe target: tests inject the probe.
        self.dead = lambda pid: False  # noqa: E731

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, **kwargs):
        kwargs.setdefault("pid_alive_fn", self.dead)
        return relocate_data.relocate(self.source, self.target, **kwargs)

    # -- dry run -----------------------------------------------------

    def test_dry_run_prints_plan_and_touches_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = relocate_data.main(["--source", self.source,
                                         "--target", self.target,
                                         "--dry-run"])
        text = out.getvalue()
        self.assertEqual(result, 0)
        self.assertIn("DRY RUN", text)
        for name in ("board.db", "chats.db", "settings.json", "server.log",
                     "goals", ".ralph"):
            self.assertIn(name, text)
        self.assertIn("server.lock", text)  # listed as SKIP
        self.assertIn("never carried", text)
        # Nothing created, nothing changed.
        self.assertFalse(os.path.exists(self.target))
        self.assertTrue(os.path.isfile(os.path.join(
            self.source, "board.db")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.source, "server.pid")))

    def test_dry_run_reports_live_source(self):
        # Lock-file-free live state (see test_refuses_live_source_pid_stamp).
        os.remove(os.path.join(self.source, "server.lock"))
        with open(os.path.join(self.source, "server.pid"), "w",
                  encoding="utf-8") as file_obj:
            json.dump({"pid": os.getpid(), "started": "now"}, file_obj)
        with self.assertRaises(relocate_data.RelocationError) as ctx:
            self._run(dry_run=True, pid_alive_fn=lambda pid: True)
        self.assertIn("live", str(ctx.exception))

    # -- copy-verify-remove -------------------------------------------

    def test_copy_verify_remove_moves_everything_carried(self):
        result = self._run()
        self.assertFalse(result["dry_run"])
        # Carried entries present and byte-identical at the target.
        for rel, content in (
                ("board.db", "BOARD-DATA"),
                ("chats.db", "CHATS-DATA"),
                ("settings.json", '{"a": 1}'),
                ("server.log", "log line\n"),
                (os.path.join("goals", "goal-abc.db"), "GOAL-DATA"),
                (os.path.join(".ralph", "run-1", "config.json"),
                 '{"run": 1}'),
                (os.path.join(".ralph", "run-1", "iter-01.jsonl"),
                 '{"event": "iteration_start"}\n')):
            dst = os.path.join(self.target, rel)
            self.assertTrue(os.path.isfile(dst), rel)
            self.assertEqual(_read(dst), content)
        # Lock/pid never carried over.
        self.assertFalse(os.path.exists(
            os.path.join(self.target, "server.lock")))
        self.assertFalse(os.path.exists(
            os.path.join(self.target, "server.pid")))
        # Source is now empty: entries removed, lock/pid cleaned up.
        self.assertEqual(os.listdir(self.source), [])

    def test_copy_mode_is_idempotent_over_partial_target(self):
        # Pre-populate the target with one identical file and one
        # stale (different) file: the run must converge, not fail.
        _write(os.path.join(self.target, "board.db"), "BOARD-DATA")
        _write(os.path.join(self.target, "chats.db"), "STALE-DATA")
        result = self._run()
        self.assertGreaterEqual(result["skipped_identical"], 1)
        self.assertEqual(_read(os.path.join(self.target, "board.db")),
                         "BOARD-DATA")
        self.assertEqual(_read(os.path.join(self.target, "chats.db")),
                         "CHATS-DATA")  # stale file replaced
        self.assertEqual(os.listdir(self.source), [])

    def test_verification_failure_leaves_source_intact(self):
        # Break the hash comparison: the copy must never be trusted,
        # and the source must survive a failed verification.
        real_sha = relocate_data._sha256
        calls = {"n": 0}

        def flaky_sha(path):
            digest = real_sha(path)
            calls["n"] += 1
            # Corrupt every *target-side* verification result.
            if os.path.abspath(path).startswith(
                    os.path.abspath(self.target)):
                return "0" * 64
            return digest

        relocate_data._sha256 = flaky_sha
        try:
            with self.assertRaises(relocate_data.RelocationError) as ctx:
                self._run()
            self.assertIn("verification failed", str(ctx.exception))
        finally:
            relocate_data._sha256 = real_sha
        # Source untouched: nothing was deleted.
        self.assertTrue(os.path.isfile(os.path.join(
            self.source, "board.db")))
        self.assertTrue(os.path.isfile(os.path.join(
            self.source, "server.pid")))

    # -- live-data-dir refusal ----------------------------------------

    def test_refuses_live_source_pid_stamp(self):
        # Consistent live state without a lock file: the stamp names
        # this process (verifiably alive under the default probe). The
        # stamp is only consulted when no lock file exists.
        os.remove(os.path.join(self.source, "server.lock"))
        with open(os.path.join(self.source, "server.pid"), "w",
                  encoding="utf-8") as file_obj:
            json.dump({"pid": os.getpid(), "started": "now"}, file_obj)
        with self.assertRaises(relocate_data.RelocationError) as ctx:
            self._run(pid_alive_fn=lambda pid: True)
        self.assertIn("live", str(ctx.exception))
        self.assertFalse(os.path.exists(self.target))

    def test_stale_stamp_next_to_free_lock_does_not_block(self):
        # The lock dies with its process, so a free lock overrides a
        # stamp naming a (conservatively) alive-looking PID: this is
        # the post-crash relocation case on Windows, where the probe
        # cannot open a dead PID and assumes alive.
        result = self._run(pid_alive_fn=lambda pid: True)
        self.assertGreater(result["copied"], 0)

    def test_refuses_live_source_held_lock(self):
        # Take the real OS lock over the source's lock file (this
        # process is the holder), remove the stamp so only the lock
        # signal remains, then expect the refusal.
        lock = data_dir_lock.acquire_data_dir_lock(self.source)
        os.remove(os.path.join(self.source, "server.pid"))
        try:
            with self.assertRaises(relocate_data.RelocationError) as ctx:
                self._run()
            message = str(ctx.exception)
            self.assertTrue("live" in message or "held" in message,
                            message)
        finally:
            data_dir_lock.release_data_dir_lock(lock)

    def test_dead_stamp_does_not_block(self):
        # The fixture's stamp names PID 424242; with the dead probe the
        # run proceeds (this is the normal post-crash relocation).
        result = self._run()
        self.assertGreater(result["copied"], 0)

    # -- move mode ------------------------------------------------------

    def test_move_cut_over(self):
        os.makedirs(self.target)
        result = self._run(move=True)
        # Six carried entries: .ralph, board.db, chats.db, goals,
        # server.log, settings.json (lock/pid skipped).
        self.assertEqual(result["moved"], 6)
        self.assertEqual(_read(os.path.join(self.target, "board.db")),
                         "BOARD-DATA")
        self.assertFalse(os.path.exists(
            os.path.join(self.target, "server.pid")))
        self.assertEqual(os.listdir(self.source), [])

    def test_move_refuses_nonempty_target(self):
        os.makedirs(self.target)
        _write(os.path.join(self.target, "unrelated.txt"), "x")
        with self.assertRaises(relocate_data.RelocationError) as ctx:
            self._run(move=True)
        self.assertIn("not empty", str(ctx.exception))

    # -- path refusals ----------------------------------------------------

    def test_target_equals_source_is_refused(self):
        with self.assertRaises(relocate_data.RelocationError):
            relocate_data.relocate(self.source, self.source,
                                   pid_alive_fn=self.dead)

    def test_target_inside_source_is_refused(self):
        inner = os.path.join(self.source, "inner")
        with self.assertRaises(relocate_data.RelocationError) as ctx:
            relocate_data.relocate(self.source, inner,
                                   pid_alive_fn=self.dead)
        self.assertIn("inside", str(ctx.exception))

    def test_missing_source_is_refused(self):
        with self.assertRaises(relocate_data.RelocationError):
            relocate_data.relocate(os.path.join(self.tmp, "nope"),
                                   self.target, pid_alive_fn=self.dead)

    # -- CLI ---------------------------------------------------------------

    def test_cli_live_refusal_returns_one(self):
        # Hold the real OS lock over the fixture (this process is the
        # holder): the CLI must refuse with exit code 1.
        lock = data_dir_lock.acquire_data_dir_lock(self.source)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = relocate_data.main(["--source", self.source,
                                           "--target", self.target])
            self.assertEqual(code, 1)
        finally:
            data_dir_lock.release_data_dir_lock(lock)


if __name__ == "__main__":
    unittest.main()
