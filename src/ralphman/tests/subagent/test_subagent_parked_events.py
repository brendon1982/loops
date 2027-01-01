#!/usr/bin/env python3
"""Turn-level park events for the ``subagent`` tool.

The batch executor parks the turn on a parkable call (the
``PARKABLE_TOOL_NAMES`` registry — ``subagent`` is a member); the
spawn dispatch branch creates the run and enqueues the worker job
with the real chat/call ids. This module drives full engine turns
(the real chat registry, the real dispatch branch) and asserts the
parked-state contract end to end:

* the turn result is ``{"parked": True}`` and the subagent call
  dangles in the persisted history with no tool result;
* ``subagent_parked`` fires on the chat's channel before
  ``turn_completed`` (never ``watch_parked`` for a subagent-only
  batch — the families are distinct events);
* one run per call, linked to its call id, with the ``subagent.job``
  scheduling row on the durable log;
* a mixed batch (subagent + regular tool) still parks on the
  subagent while the regular tool's result persists normally.

The spawn branch takes the store from the turn's injected kwargs (the
chat engine passes this store), and the log is patched into
``tools.core.dispatch`` so the job row rides the throwaway board log
— never the live data dir.

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_parked_events -v
"""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

import chat_engine_helpers  # noqa: E402,F401  (ensures the package import)
from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)

from ralphman import events_log, migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401

TOPIC = events_log.SUBAGENT_JOB_TOPIC


def _subagent_call(call_id, brief, workspace, label=None):
    """An announcement-shaped ``subagent`` tool call.

    ``workspace`` is the mandatory per-spawn scope argument: a real
    directory path (the caller supplies one from its temp tree).
    """
    arguments = {"brief": brief, "workspace": workspace}
    if label:
        arguments["label"] = label
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "subagent",
                     "arguments": json.dumps(arguments)},
    }


def _read_call(call_id, path):
    """A ``read_file`` call (the non-parkable batch sibling)."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "read_file",
                     "arguments": json.dumps({"path": path})},
    }


def _make_log(tmpdir):
    """A durable log riding the board schema (the queue tables)."""
    board_path = os.path.join(tmpdir, "board.db")
    conn = migrations.connect(board_path, journal_mode="OFF")
    try:
        board_migrations.BOARD_SCHEMA.migrate(conn)
    finally:
        conn.close()
    return events_log.EventLog(board_path, journal_mode="OFF")


def _job_payloads(log):
    """Every job payload published on the subagent topic."""
    rows = log.recent_rows(limit=500)
    return [row["payload"] for row in rows
            if TOPIC in (row.get("channel"), row.get("event_type"))]


class SubagentParkedEventTests(ChatEngineTestCase):
    """Full engine turns with real dispatch; store/log patched in."""

    def setUp(self):
        super().setUp()
        self.log = _make_log(self.tmpdir)
        # The mandatory per-spawn workspace scope: a real directory
        # inside the test's temp tree.
        self.workspace = os.path.join(self.tmpdir, "scope")
        os.makedirs(self.workspace, exist_ok=True)
        # The spawn branch writes through the store the chat engine
        # injects (``tools_fn`` passes this turn's own store); only
        # the log is module-resolved, so it is patched here to point
        # at the throwaway board log for the duration.
        self._log_patch = mock.patch(
            "tools.core.dispatch.get_default_log", return_value=self.log)
        self._log_patch.start()
        self.addCleanup(self._log_patch.stop)

    def _run_turn(self, tool_calls, text="go"):
        """Run one turn announcing ``tool_calls``; collect events."""
        chat_fn, _calls = fake_chat_fn(
            [{"content": "", "tool_calls": tool_calls}])
        events = []
        result = self._turn(chat_fn, text=text,
                            emit=lambda t, p: events.append((t, p)))
        return result, events

    def _stored(self):
        return self.store.list_messages(self.chat["id"])

    def test_single_subagent_call_parks_with_event_and_run(self):
        result, events = self._run_turn(
            [_subagent_call("call-sub-1", "Refactor the parser.",
                            self.workspace)])

        # The turn parked; nothing else was appended after the
        # announcement — the subagent result is still pending.
        self.assertTrue(result.get("parked"))
        self.assertEqual(result.get("reply"), "")
        self.assertEqual([m["role"] for m in self._stored()],
                         ["user", "assistant"])

        # The parked-family event precedes the terminal event; a
        # subagent batch never fires watch_parked.
        types = [t for t, _ in events]
        self.assertIn("subagent_parked", types)
        self.assertIn("turn_completed", types)
        self.assertLess(types.index("subagent_parked"),
                        types.index("turn_completed"))
        self.assertNotIn("watch_parked", types)
        payload = dict(events[types.index("subagent_parked")][1])
        self.assertEqual(payload, {"chatId": self.chat["id"]})

        # The spawn created exactly one run linked to the call id,
        # and enqueued its scheduling row on the durable topic.
        runs = self.store.list_subagent_runs(self.chat["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["status"], "running")
        self.assertEqual(runs[0]["tool_call_id"], "call-sub-1")
        self.assertEqual(runs[0]["brief"], "Refactor the parser.")
        self.assertEqual(runs[0]["workspace"], self.workspace)
        self.assertEqual(_job_payloads(self.log),
                         [{"type": "subagent.job", "runId": runs[0]["id"]}])

    def test_two_subagent_calls_park_once_and_spawn_two_runs(self):
        # The park event is family-level: one dangling subagent call
        # or five both fire exactly one subagent_parked (the client
        # banner keys on the chat being parked, not per call).
        result, events = self._run_turn([
            _subagent_call("call-a", "Audit the migrations.",
                           self.workspace),
            _subagent_call("call-b", "Patch the CLI docs.",
                           self.workspace, label="docs"),
        ])

        self.assertTrue(result.get("parked"))
        types = [t for t, _ in events]
        self.assertEqual(types.count("subagent_parked"), 1)
        self.assertEqual([m["role"] for m in self._stored()],
                         ["user", "assistant"])

        runs = self.store.list_subagent_runs(self.chat["id"])
        self.assertEqual(sorted(r["tool_call_id"] for r in runs),
                         ["call-a", "call-b"])
        self.assertEqual(sorted(r["label"] or "" for r in runs),
                         ["", "docs"])
        job_runs = sorted(p["runId"] for p in _job_payloads(self.log))
        self.assertEqual(job_runs, sorted(r["id"] for r in runs))

    def test_mixed_batch_parks_on_subagent_while_read_file_executes(self):
        # The batch sibling executes normally: its result persists
        # against its own call id while the subagent call parks.
        target = os.path.join(self.tmpdir, "seeded.txt")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("seeded content")

        result, events = self._run_turn([
            _read_call("call-read-1", "seeded.txt"),
            _subagent_call("call-sub-2", "Summarize the repo.",
                           self.workspace),
        ])

        self.assertTrue(result.get("parked"))
        types = [t for t, _ in events]
        self.assertIn("subagent_parked", types)
        self.assertNotIn("watch_parked", types)

        stored = self._stored()
        roles = [m["role"] for m in stored]
        # user, assistant, read_file result — no subagent result.
        self.assertEqual(roles, ["user", "assistant", "tool"])
        read_message = stored[-1]
        self.assertEqual(read_message["tool_call_id"], "call-read-1")
        self.assertIn("seeded content", read_message["content"])
        self.assertEqual(len(self.store.list_subagent_runs(self.chat["id"])), 1)

    def test_failing_emit_still_parks_and_creates_the_run(self):
        # The park event is a hint: a raising emit must never break
        # the parked turn, and the run/spawn side effects land anyway.
        def emit(event_type, payload):
            if event_type == "subagent_parked":
                raise RuntimeError("bus exploded")

        chat_fn, _calls = fake_chat_fn(
            [{"content": "",
              "tool_calls": [_subagent_call("call-sub-3", "Watch this.",
                                            self.workspace)]}])
        result = self._turn(chat_fn, emit=emit)

        self.assertTrue(result.get("parked"))
        self.assertEqual(result.get("reply"), "")
        self.assertEqual([m["role"] for m in self._stored()],
                         ["user", "assistant"])
        runs = self.store.list_subagent_runs(self.chat["id"])
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["tool_call_id"], "call-sub-3")


if __name__ == "__main__":
    unittest.main()
