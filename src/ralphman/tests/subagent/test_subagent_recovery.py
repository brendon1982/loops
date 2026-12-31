#!/usr/bin/env python3
"""Recovery tests for :mod:`ralphman.subagent.recovery`.

Covers (goal contract, fake chat_fn only — no network, no real data
dir):

* a run left ``running`` with a dangling announced tool call (the
  crash-between-announce-and-result shape) is REPAIRED with an
  interruption placeholder and RESUMED from its transcript — the
  transcript is the state (the deliberate resume-not-fail decision).
  The repair is unconditional: ANY dangling shape is repaired before
  the resume, so the resumed run always sees a well-formed transcript;
* a SECOND consecutive interruption (the durable ``interruptions``
  counter at two) fails the run instead of resuming a third time
  (the pathological-resume guard);
* a vanished run is treated as "nothing to recover" (``None``, never
  a wedge);
* the worker's startup scan (``_on_starting``) resumes every run left
  ``running`` through the injectable recovery seam.

Run with:  python ralphman/tests/subagent/test_subagent_recovery.py
"""

import os
import shutil
import sys
import tempfile
import threading
import unittest

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))
# The tree root hosts the shared helper modules (chats_helpers).
sys.path.insert(0, _HERE)

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

import chat_migrations  # noqa: F401,E402  (registers the schemas)
from chats_helpers import ChatTemplateMixin  # noqa: E402

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

from ralphman.subagent.compaction import (  # noqa: E402
    SUBAGENT_INTERRUPT_RESULT,
)
from ralphman.subagent.recovery import resume_subagent_run  # noqa: E402
from ralphman.subagent.settings import SubagentSettings  # noqa: E402
from ralphman.subagent.worker import SubagentWorker  # noqa: E402

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)
from fakes import FakeChat, tool_call  # noqa: E402

BRIEF = ("Context: parent chat.\n\n## Task\nFix the failing parser "
         "tests and report the outcome.")
REPORT_ARGS = {"status": "complete", "summary": "Parser fixed."}


class SubagentRecoveryTest(ChatTemplateMixin, unittest.TestCase):
    """Resume-from-transcript behaviour for interrupted runs."""

    def setUp(self):
        super().setUp()
        self.chat_id = self.store.create_chat("Parent")["id"]

    # -- helpers -------------------------------------------------------------

    def new_run(self, brief=BRIEF):
        return self.store.create_subagent_run(self.chat_id, brief)

    def seed_user_rows(self, run_id):
        """The two user rows the runner seeds before its first call."""
        self.store.append_subagent_message(run_id, "user", BRIEF)
        self.store.append_subagent_message(run_id, "user",
                                           "Begin the task described "
                                           "above. (seed)")

    def crash_mid_batch(self, run_id, call_id="c1"):
        """The crash shape: an assistant announcing calls whose result
        was never persisted."""
        self.store.append_subagent_message(run_id, "assistant", "",
                                           tool_calls=[tool_call(
                                               call_id, "read_file",
                                               {"path": "marker.txt"})])

    def resume(self, run_id, chat=None, **kwargs):
        kwargs.setdefault("workspace", self.tmpdir)
        kwargs.setdefault("settings", SubagentSettings())
        kwargs.setdefault("cancel_event", threading.Event())
        kwargs.setdefault("chat", chat)
        return resume_subagent_run(self.store, run_id, **kwargs)

    # -- the resume path ------------------------------------------------------

    def test_dangling_call_is_repaired_and_run_resumes(self):
        """First interruption: the dangling shape is repaired with an
        interruption placeholder and the run resumes from the repaired
        transcript (the transcript is the state — resume, not fail)."""
        run = self.new_run()
        self.seed_user_rows(run["id"])
        self.crash_mid_batch(run["id"])
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.resume(run["id"], chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.report, REPORT_ARGS)
        # The repair: exactly one placeholder for the dangling call.
        rows = self.store.list_subagent_messages(run["id"])
        placeholders = [r for r in rows
                        if r["content"] == SUBAGENT_INTERRUPT_RESULT]
        self.assertEqual(len(placeholders), 1)
        self.assertEqual(placeholders[0].get("tool_call_id"), "c1")
        # The resume saw the repaired transcript: the placeholder row
        # rides the API view (the model is told not to retry).
        first_view = chat.calls[0]
        self.assertIn(SUBAGENT_INTERRUPT_RESULT,
                      [m.get("content") for m in first_view
                       if m.get("role") == "tool"])
        stored = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored["status"], "complete")
        self.assertEqual(stored["report"], REPORT_ARGS)

    def test_second_consecutive_interruption_fails_the_run(self):
        """The guard: the durable ``interruptions`` counter — the first
        resume counted one interruption, the transcript is dangling
        again — is a second consecutive interruption, a crash loop.
        The run is failed, not resumed again."""
        run = self.new_run()
        self.seed_user_rows(run["id"])
        self.crash_mid_batch(run["id"], call_id="c1")
        # The first interruption was counted, repaired, and the run
        # resumed to completion ...
        result = self.resume(run["id"], chat=FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "subagent_report", REPORT_ARGS)]},
        ]))
        self.assertEqual(result.status, "complete")
        # ... and the run died mid-batch a second time: the last row
        # is an announcer whose result never landed.
        self.crash_mid_batch(run["id"], call_id="c2")
        chat = FakeChat([{"content": "should never be called"}])
        result = self.resume(run["id"], chat=chat)
        self.assertEqual(result.status, "failed")
        self.assertIn("second consecutive interruption", result.error)
        # The guard failed the run WITHOUT calling the model.
        self.assertEqual(chat.calls, [])
        stored = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored["status"], "failed")
        self.assertIn("second consecutive interruption",
                      stored["error"] or "")

    def test_vanished_run_is_nothing_to_recover(self):
        """An unknown run id (or a vanished chat) is terminal for
        recovery: ``None``, never a wedge."""
        self.assertIsNone(self.resume("no-such-run-id"))

    def test_dangling_without_an_announcing_last_row_is_repaired_too(self):
        """The repair is unconditional: a dangling shape whose last row
        is NOT an announcer (a later writer appended a row after the
        crash) is repaired the same way — a placeholder is persisted —
        so every resume starts from a well-formed transcript."""
        run = self.new_run()
        self.seed_user_rows(run["id"])
        # A dangling announced call, then a user row lands after it
        # (the shape a later writer can produce).
        self.crash_mid_batch(run["id"])
        self.store.append_subagent_message(run["id"], "user", "nudge")
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.resume(run["id"], chat=chat)
        self.assertEqual(result.status, "complete")
        rows = self.store.list_subagent_messages(run["id"])
        placeholders = [r for r in rows
                        if r["content"] == SUBAGENT_INTERRUPT_RESULT]
        self.assertEqual(len(placeholders), 1)
        self.assertEqual(placeholders[0].get("tool_call_id"), "c1")


class WorkerRecoveryScanTest(unittest.TestCase):
    """The worker's startup scan resumes every run left ``running``."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_on_starting_resumes_running_runs(self):
        class FakeStore:
            def __init__(self, runs):
                self._runs = list(runs)

            def list_running_subagent_runs(self):
                return list(self._runs)

        runs = [{"id": "r1", "chat_id": "c1"},
                {"id": "r2", "chat_id": "c2"}]
        store = FakeStore(runs)
        worker = SubagentWorker(store, event_log=None)
        recovered = []
        import ralphman.subagent.worker as worker_module

        original = worker_module.resume_subagent_run

        def fake_resume(the_store, run_id, **kwargs):
            recovered.append(run_id)
            return None

        worker_module.resume_subagent_run = fake_resume
        try:
            worker._on_starting()
        finally:
            worker_module.resume_subagent_run = original
        self.assertEqual(recovered, ["r1", "r2"])

    def test_on_starting_swallows_recovery_failures(self):
        """One bad run never wedges the pass: a raising recovery is
        logged and the scan continues (best-effort)."""
        class FakeStore:
            def list_running_subagent_runs(self):
                return [{"id": "r1", "chat_id": "c1"},
                        {"id": "r2", "chat_id": "c2"}]

        worker = SubagentWorker(FakeStore(), event_log=None)
        import ralphman.subagent.worker as worker_module

        original = worker_module.resume_subagent_run
        calls = []

        def flaky_resume(the_store, run_id, **kwargs):
            calls.append(run_id)
            if run_id == "r1":
                raise RuntimeError("recovery exploded")

        worker_module.resume_subagent_run = flaky_resume
        try:
            worker._on_starting()
        finally:
            worker_module.resume_subagent_run = original
        # r1 raised, but the pass still reached r2.
        self.assertEqual(calls, ["r1", "r2"])


class RecoveryWorkspaceResolutionTest(unittest.TestCase):
    """The scan hands the runner the run's stored workspace (the
    mandatory per-spawn scope) — the same preference as a fresh job."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.stored = os.path.join(self.tmpdir, "stored-scope")
        os.makedirs(self.stored, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _scan_with_spy(self, runs):
        """Run one ``_on_starting`` pass with ``resume_subagent_run``
        spied; returns the (run_id, workspace) pairs it received."""
        class FakeStore:
            def list_running_subagent_runs(self):
                return list(runs)

            def get_chat(self, chat_id):
                return {"id": chat_id, "scoped_root": None}

        worker = SubagentWorker(FakeStore(), event_log=None)
        seen = []
        import ralphman.subagent.worker as worker_module

        original = worker_module.resume_subagent_run

        def spy(the_store, run_id, **kwargs):
            seen.append((run_id, kwargs.get("workspace")))
            return None

        worker_module.resume_subagent_run = spy
        try:
            worker._on_starting()
        finally:
            worker_module.resume_subagent_run = original
        return seen

    def test_scan_resumes_a_stored_workspace_run_in_its_scope(self):
        seen = self._scan_with_spy(
            [{"id": "r1", "chat_id": "c1", "workspace": self.stored}])
        self.assertEqual(seen, [("r1", self.stored)])

    def test_scan_resumes_a_legacy_run_through_the_chain(self):
        """A legacy row (no stored workspace) on a chat without a scope
        still resolves through the chain (the chat's scoped root, else
        ``paths.ROOT_DIR`` — here a real directory stands in for it)."""
        scoped = os.path.join(self.tmpdir, "chat-scope")
        os.makedirs(scoped, exist_ok=True)

        class ScopedFakeStore:
            def list_running_subagent_runs(self):
                return [{"id": "r1", "chat_id": "c1", "workspace": None}]

            def get_chat(self, chat_id):
                return {"id": chat_id, "scoped_root": scoped}

        worker = SubagentWorker(ScopedFakeStore(), event_log=None)
        seen = []
        import ralphman.subagent.worker as worker_module

        original = worker_module.resume_subagent_run

        def spy(the_store, run_id, **kwargs):
            seen.append((run_id, kwargs.get("workspace")))
            return None

        worker_module.resume_subagent_run = spy
        try:
            worker._on_starting()
        finally:
            worker_module.resume_subagent_run = original
        self.assertEqual(seen, [("r1", scoped)])


if __name__ == "__main__":
    unittest.main()
