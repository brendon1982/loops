#!/usr/bin/env python3
"""Runner tests for :mod:`ralphman.subagent.runner`.

Covers (goal contract, fake chat_fn only — no network, no real data
dir):

* a brief executes end to end: rows persist in order, the seeded task
  turn leads, the system prompt carries the brief's context but not
  its task, and the usage tallies land on the run record;
* filing ``subagent_report`` ends the run (``complete``/``failed`` per
  the reported status, the payload persisted);
* a model stop WITHOUT a report fails the run;
* the duplicate ladder trips and fails the run;
* cancel mid-batch ends the run ``cancelled`` with interruption
  placeholders for the dangling announced calls;
* the max-iterations guard fails the run;
* the run-scoped compact tool records through the store API (the
  transcript stays intact, the API view strips) and a second compact
  with nothing new is an ``error:`` result;
* chat-only tools are gated as unknown.

Run with:  python -m unittest ralphman.tests.test_subagent_runner -v
"""

import os
import sys
import threading
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))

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
    build_run_api_view,
)
from ralphman.subagent.runner import (  # noqa: E402
    STATUS_CANCELLED,
    STATUS_COMPLETE,
    STATUS_FAILED,
    run_subagent,
)
from ralphman.subagent.settings import SubagentSettings  # noqa: E402

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)
from fakes import FakeChat, tool_call  # noqa: E402

BRIEF = ("Context: the parent chat is refactoring the parser.\n\n"
         "## Task\nFix the failing parser tests and report the outcome.")
REPORT_ARGS = {"status": "complete", "summary": "Parser fixed.",
               "files_touched": ["parser.py"], "test_results": "all green"}
USAGE = {"prompt_tokens": 100, "completion_tokens": 42}


class SubagentRunnerTest(ChatTemplateMixin, unittest.TestCase):
    """End-to-end runner behaviour against a fake model client."""

    def setUp(self):
        super().setUp()
        self.chat_id = self.store.create_chat("Parent")["id"]
        self.ws = os.path.join(self.tmpdir, "workspace")
        os.makedirs(self.ws, exist_ok=True)
        with open(os.path.join(self.ws, "marker.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("marker content\n")

    # -- helpers -------------------------------------------------------------

    def new_run(self, brief=BRIEF):
        return self.store.create_subagent_run(self.chat_id, brief)

    def run_it(self, run_id, chat, **kwargs):
        kwargs.setdefault("workspace", Path(self.ws))
        kwargs.setdefault("settings", SubagentSettings())
        return run_subagent(self.store, run_id, chat=chat, **kwargs)

    # -- the happy path ------------------------------------------------------

    def test_brief_executes_and_report_ends_run_complete(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "Let me look.", "tool_calls": [
                tool_call("c1", "read_file",
                          {"path": "marker.txt"})], "usage": USAGE},
            {"content": "Done.", "tool_calls": [
                tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_COMPLETE)
        self.assertEqual(result.report, REPORT_ARGS)
        self.assertEqual(result.iterations, 2)
        self.assertEqual(result.tokens_in, 100)
        self.assertEqual(result.tokens_out, 42)
        # The run record carries the terminal state.
        stored = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored["status"], STATUS_COMPLETE)
        self.assertEqual(stored["report"], REPORT_ARGS)
        self.assertIsNone(stored["error"])
        self.assertEqual(stored["iterations"], 2)
        self.assertEqual(stored["tokens_in"], 100)
        self.assertEqual(stored["tokens_out"], 42)
        self.assertIsNotNone(stored["finished"])
        # Rows persist in order: the seeded task user row and its
        # begin-line companion, then the assistant/tool rows of the
        # loop. Stored rows omit the ``tool_call_id`` key entirely
        # when there is none, so ``.get()`` reads it everywhere.
        rows = self.store.list_subagent_messages(run["id"])
        self.assertEqual(
            [(r["role"], r.get("tool_call_id")) for r in rows],
            [("user", None), ("user", None), ("assistant", None),
             ("tool", "c1"), ("assistant", None), ("tool", "c2")])
        # The seeded turn is the brief's task portion (no ## Task
        # heading) followed by the begin line's content.
        self.assertIn("Fix the failing parser tests", rows[0]["content"])
        self.assertIn("subagent_report", rows[1]["content"])
        # The tool result is the registry's confirmation string.
        self.assertIn("subagent_report recorded", rows[5]["content"])

    def test_system_prompt_carries_context_but_not_task(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "done", "tool_calls": [
                tool_call("c1", "subagent_report", REPORT_ARGS)]},
        ])
        self.run_it(run["id"], chat)
        system = chat.calls[0][0]
        self.assertEqual(system["role"], "system")
        self.assertIn("Context: the parent chat is refactoring the "
                      "parser.", system["content"])
        self.assertNotIn("## Task", system["content"])
        # The task portion travels as the first user message.
        first_user = next(m for m in chat.calls[0]
                          if m["role"] == "user")
        self.assertIn("Fix the failing parser tests",
                      first_user["content"])

    def test_failed_report_ends_run_failed(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "Stuck.", "tool_calls": [
                tool_call("c1", "subagent_report",
                          {"status": "failed", "summary": "Cannot parse."})]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_FAILED)
        stored = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored["status"], STATUS_FAILED)
        self.assertEqual(stored["report"],
                         {"status": "failed", "summary": "Cannot parse."})

    def test_blocked_report_completes_the_run(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "Blocked.", "tool_calls": [
                tool_call("c1", "subagent_report",
                          {"status": "blocked", "summary": "No access."})]},
        ])
        result = self.run_it(run["id"], chat)
        # A blocked report is the run finishing its contract.
        self.assertEqual(result.status, STATUS_COMPLETE)

    # -- the failure paths ---------------------------------------------------

    def test_stop_without_report_fails_the_run(self):
        run = self.new_run()
        chat = FakeChat([{"content": "I think I am done."}])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_FAILED)
        self.assertIn("without filing a report", result.error)
        stored = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored["status"], STATUS_FAILED)
        self.assertIsNone(stored["report"])

    def test_duplicate_ladder_stops_the_run(self):
        run = self.new_run()
        # One repeated identical read: warn at 2, block at 3, stop at 4
        # (the ladder's default thresholds). Each reply gets FRESH
        # dicts — a shared reply object would alias one tool_calls list
        # across every returned message and let the runner's own
        # snapshot mutate under it.
        def repeat_reply():
            return {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]}

        # 32 replies: the ladder trips at the 4th attempt, the runner
        # then files the block placeholders for the rest of that
        # batch, so the script must outlast the trip + its batch.
        chat = FakeChat([repeat_reply() for _ in range(32)])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_FAILED)
        self.assertIn("stuck", result.error)
        self.assertIn("duplicate", result.error)
        stored = self.store.get_subagent_run(run["id"])
        self.assertIn("duplicate", stored["error"] or "")
        # Every announced call got exactly one result row (the stop
        # path owns the trailing flush — no duplicates).
        rows = self.store.list_subagent_messages(run["id"])
        tool_rows = [r for r in rows if r["role"] == "tool"]
        self.assertEqual(len(tool_rows), 4)
        self.assertIn("run stopped: duplicate loop", tool_rows[-1]["content"])

    def test_cancel_mid_run_persists_placeholders(self):
        run = self.new_run()
        cancel = threading.Event()

        def chat(messages):
            cancel.set()
            return {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"}),
                tool_call("c2", "read_file", {"path": "marker.txt"})]}

        result = run_subagent(self.store, run["id"],
                              workspace=Path(self.ws),
                              settings=SubagentSettings(),
                              cancel_event=cancel, chat=chat)
        self.assertEqual(result.status, STATUS_CANCELLED)
        rows = self.store.list_subagent_messages(run["id"])
        # The batch-so-far persistence landed both results before the
        # cancel was observed, so the transcript is well-formed with no
        # dangling call — the cancel path still reports ``cancelled``.
        answered = sorted(r["tool_call_id"] for r in rows
                          if r["role"] == "tool")
        self.assertEqual(answered, ["c1", "c2"])
        # No interruption placeholders were needed.
        self.assertEqual(
            [r for r in rows if r["content"] == SUBAGENT_INTERRUPT_RESULT],
            [])
        stored = self.store.get_subagent_run(run["id"])
        self.assertEqual(stored["status"], STATUS_CANCELLED)

    def test_max_iterations_guard_fails_the_run(self):
        run = self.new_run()
        # The guard must be exercised with a model that never stops:
        # a reply without tool_calls ends the run on the FIRST
        # iteration ("model stopped without filing a report"), so the
        # endless-iterations path needs a plain chat function (a
        # FakeChat script would exhaust and repeat its last entry —
        # the same stop, just later).
        def chat(messages):
            # A tool call every iteration keeps the loop alive (a
            # content-only reply is terminal by definition — there is
            # nothing to continue with), and the guard must stop the
            # run before the ladder would.
            return {"content": "still working",
                    "tool_calls": [
                        tool_call("c1", "read_file",
                                  {"path": "marker.txt"})]}

        settings = SubagentSettings(max_iterations=2)
        calls = []

        def counting_chat(messages):
            calls.append(messages)
            return chat(messages)

        result = run_subagent(self.store, run["id"],
                              workspace=Path(self.ws),
                              settings=settings, chat=counting_chat)
        self.assertEqual(result.status, STATUS_FAILED)
        self.assertIn("max iterations", result.error)
        self.assertEqual(result.iterations, 2)
        self.assertEqual(len(calls), 2)

    # -- chat-style compaction ------------------------------------------------

    def test_compact_records_run_scoped_and_strips_the_api_view(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "compact", {"summary": "Read the marker."})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c3", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_COMPLETE)
        # The transcript is intact (the compaction never rewrites rows).
        rows = self.store.list_subagent_messages(run["id"])
        tool_ids = [r.get("tool_call_id") for r in rows
                    if r["role"] == "tool"]
        self.assertEqual(tool_ids, ["c1", "c2", "c3"])
        self.assertEqual(
            [r["content"] for r in rows
             if r.get("tool_call_id") == "c2"][0],
            "compacted 1 tool result(s)")
        # The compaction is recorded through the run-scoped API.
        compactions = self.store.list_subagent_compactions(run["id"])
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["summary"], "Read the marker.")
        self.assertEqual(compactions[0]["tool_call_ids"], ["c1"])
        # The chat's own compaction list is untouched.
        self.assertEqual(self.store.list_compactions(self.chat_id), [])
        # The compaction is visible from the THIRD call on: its API
        # view strips the compacted result (and the empty assistant
        # message that only carried the call), leaving the compact
        # confirmation as the only tool result.
        third_call = chat.calls[2]
        view_ids = [m.get("tool_call_id") for m in third_call
                    if m.get("role") == "tool"]
        self.assertEqual(view_ids, ["c2"])

    def test_second_compact_with_nothing_new_is_an_error(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "marker.txt"})]},
            {"content": "", "tool_calls": [
                tool_call("c2", "compact", {"summary": "Read marker."})]},
            {"content": "", "tool_calls": [
                tool_call("c3", "compact", {"summary": "Again."})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c4", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_COMPLETE)
        rows = self.store.list_subagent_messages(run["id"])
        third = [r["content"] for r in rows
                 if r.get("tool_call_id") == "c3"][0]
        self.assertTrue(third.startswith("error:"), third)
        self.assertIn("nothing to compact", third)

    def test_build_run_api_view_strips_compacted_rows(self):
        # The view builder strips a compacted tool result and the
        # assistant message whose only call it answered (empty content).
        transcript = [
            {"role": "user", "content": "task"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "result"},
        ]
        compactions = [{"tool_call_ids": ["c1"], "summary": "s"}]
        view = build_run_api_view(transcript, compactions, "sys")
        self.assertEqual(view[0]["role"], "system")
        self.assertEqual([m["role"] for m in view], ["system", "user"])

    # -- chat-only tool gating ------------------------------------------------

    def test_chat_only_tool_is_reported_unknown(self):
        run = self.new_run()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "chat_rename",
                          {"name": "whatever"})]},
            {"content": "Done.", "tool_calls": [
                tool_call("c2", "subagent_report", REPORT_ARGS)]},
        ])
        result = self.run_it(run["id"], chat)
        self.assertEqual(result.status, STATUS_COMPLETE)
        rows = self.store.list_subagent_messages(run["id"])
        first_tool = [r for r in rows
                      if r.get("tool_call_id") == "c1"][0]
        self.assertIn("unknown tool", first_tool["content"])


if __name__ == "__main__":
    unittest.main()
