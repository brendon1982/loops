#!/usr/bin/env python3
"""Dispatch tests for the ``subagent`` spawn tool.

Two layers:

* :class:`SpawnLogicTests` calls :func:`spawn_subagent` directly with
  an injected store and log — the validation branches, the run record
  (tool_call_id/label round-trip), and the enqueued ``subagent.job``
  row.
* :class:`SpawnDispatchTests` drives the chat registry's
  ``execute_tool`` through the real dispatch branch with the store and
  log patched in — the branch wires the injected chat id and call id,
  and a store failure degrades to an ``error: ...`` string.

Run with:  python -m pytest tools/chat_support/test_subagent_spawn.py
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "ralphman", "tests"))
sys.path.insert(0, os.path.join(_ROOT, "src", "ralphman", "migrations"))

from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    network_guard.setUpModule()


def tearDownModule():
    network_guard.tearDownModule()

from unittest import mock  # noqa: E402

from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
from ralphman.tests.chats_helpers import ChatTemplateMixin  # noqa: E402
from tools.support.test_db import inspect_connect  # noqa: F401,E402
from tools.chat_support.chat_registry import execute_tool  # noqa: E402
from tools.subagent.spawn import spawn_subagent  # noqa: E402
from tools.support.tools_helpers import detect_test_shell  # noqa: E402

from ralphman import events_log, migrations  # noqa: E402
from ralphman.migrations import board_migrations  # noqa: E402,F401


TOPIC = events_log.SUBAGENT_JOB_TOPIC


def _make_log(tmpdir):
    """A durable log riding the board schema (the queue tables)."""
    board_path = os.path.join(tmpdir, "board.db")
    conn = migrations.connect(board_path, journal_mode="OFF")
    try:
        board_migrations.BOARD_SCHEMA.migrate(conn)
    finally:
        conn.close()
    return events_log.EventLog(board_path, journal_mode="OFF")


def _queued_payloads(log):
    """Every row published on the job topic (channel or event type)."""
    rows = log.recent_rows(limit=500)
    return [row for row in rows
            if TOPIC in (row.get("channel"), row.get("event_type"))]


class SpawnLogicTests(ChatTemplateMixin, unittest.TestCase):
    """``spawn_subagent`` with injected store and log."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.log = _make_log(self.tmp.name)
        self.chat_id = self.store.create_chat("Parent")["id"]
        # The mandatory workspace scope: a real, existing directory.
        self.ws = os.path.join(self.tmp.name, "scope")
        os.makedirs(self.ws, exist_ok=True)

    def tearDown(self):
        self.tmp.cleanup()
        super().tearDown()

    def test_success_creates_run_and_publishes_job(self):
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "Do the thing.", "label": "  my label  ",
             "workspace": self.ws},
            chat_id=self.chat_id, tool_call_id="call-1")
        runs = self.store.list_subagent_runs(self.chat_id)
        self.assertEqual(len(runs), 1)
        run = runs[0]
        self.assertEqual(run["status"], "running")
        self.assertEqual(run["brief"], "Do the thing.")
        self.assertEqual(run["label"], "my label")
        self.assertEqual(run["tool_call_id"], "call-1")
        self.assertIn(run["id"], result)
        payloads = [row["payload"] for row in _queued_payloads(self.log)]
        self.assertEqual(payloads,
                         [{"type": "subagent.job", "runId": run["id"]}])

    def test_valid_workspace_is_stored_on_the_run(self):
        """The validated absolute path persists on the run record."""
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "Do the thing.", "workspace": self.ws},
            chat_id=self.chat_id)
        run = self.store.list_subagent_runs(self.chat_id)[0]
        self.assertEqual(run["workspace"], self.ws)
        self.assertIn(run["id"], result)

    def test_missing_workspace_is_error(self):
        result = spawn_subagent(self.store, self.log,
                                {"brief": "Do the thing."},
                                chat_id=self.chat_id)
        self.assertEqual(result, "error: workspace is required")
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])
        self.assertEqual(_queued_payloads(self.log), [])

    def test_empty_workspace_is_error(self):
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "Do the thing.", "workspace": "   "},
            chat_id=self.chat_id)
        self.assertEqual(result, "error: workspace is required")
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])

    def test_relative_workspace_is_error(self):
        relative = "scope" if os.name == "nt" else "./scope"
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "Do the thing.", "workspace": relative},
            chat_id=self.chat_id)
        self.assertEqual(result,
                         "error: workspace must be absolute: %s" % relative)
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])
        self.assertEqual(_queued_payloads(self.log), [])

    def test_nonexistent_workspace_is_error(self):
        missing = os.path.join(self.tmp.name, "nope")
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "Do the thing.", "workspace": missing},
            chat_id=self.chat_id)
        self.assertEqual(result,
                         "error: workspace does not exist: %s" % missing)
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])
        self.assertEqual(_queued_payloads(self.log), [])

    def test_workspace_file_not_directory_is_error(self):
        target = os.path.join(self.tmp.name, "file.txt")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("x")
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "Do the thing.", "workspace": target},
            chat_id=self.chat_id)
        self.assertEqual(result,
                         "error: workspace is not a directory: %s" % target)
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])
        self.assertEqual(_queued_payloads(self.log), [])

    def test_missing_brief_is_error(self):
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "  ", "workspace": self.ws},
            chat_id=self.chat_id)
        self.assertEqual(result, "error: brief is required")
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])
        self.assertEqual(_queued_payloads(self.log), [])

    def test_missing_chat_id_is_error(self):
        result = spawn_subagent(self.store, self.log,
                                {"brief": "Do the thing."})
        self.assertEqual(result, "error: no chat context for a subagent spawn")
        self.assertEqual(_queued_payloads(self.log), [])

    def test_label_capped_and_optional(self):
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "b", "label": "x" * 200, "workspace": self.ws},
            chat_id=self.chat_id)
        run = self.store.list_subagent_runs(self.chat_id)[0]
        self.assertEqual(run["label"], "x" * 80)
        self.assertIn(run["id"], result)
        result = spawn_subagent(
            self.store, self.log,
            {"brief": "b", "workspace": self.ws},
            chat_id=self.chat_id)
        run = self.store.list_subagent_runs(self.chat_id)[1]
        self.assertIsNone(run["label"])


class SpawnDispatchTests(ChatTemplateMixin, unittest.TestCase):
    """The chat registry's dispatch branch for ``subagent``."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name)
        self.shell, self.kind = detect_test_shell()
        self.log = _make_log(self.tmp.name)
        self.chat_id = self.store.create_chat("Parent")["id"]

    def tearDown(self):
        self.tmp.cleanup()
        super().tearDown()

    def execute(self, arguments, **kwargs):
        # The store arrives through the ``chat_store`` kwarg (the chat
        # engine injects the turn's own store); the log is patched
        # because the dispatch module's queue publication resolves it.
        with mock.patch("tools.core.dispatch.get_default_log",
                        return_value=self.log):
            return execute_tool(
                "subagent", arguments,
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                chat_id=self.chat_id, tool_call_id="call-7",
                chat_store=self.store, **kwargs)

    def test_dispatch_wires_chat_and_call_ids(self):
        outcome = self.execute({"brief": "Do the thing.",
                                "workspace": str(self.workspace)})
        self.assertTrue(outcome.result.startswith("subagent run started"))
        runs = self.store.list_subagent_runs(self.chat_id)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["tool_call_id"], "call-7")
        payloads = [row["payload"] for row in _queued_payloads(self.log)]
        self.assertEqual(payloads,
                         [{"type": "subagent.job",
                           "runId": runs[0]["id"]}])

    def test_dispatch_wires_the_injected_store(self):
        """The spawn branch uses the injected ``chat_store`` kwarg.

        The dispatcher must never reach for a module-global store:
        the server's ``ralphman.paths`` twin is a distinct module
        object whose unconfigured defaults point at the wrong data
        dir, so a store resolved inside the dispatch module would
        miss the chat the turn is running in. A call without the
        kwarg degrades to an error string instead.
        """
        with mock.patch("tools.core.dispatch.get_default_log",
                        return_value=self.log):
            outcome = execute_tool(
                "subagent", {"brief": "Do the thing.",
                             "workspace": str(self.workspace)},
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                chat_id=self.chat_id, tool_call_id="call-7",
                chat_store=self.store)
        self.assertTrue(outcome.result.startswith("subagent run started"))
        self.assertEqual(len(self.store.list_subagent_runs(self.chat_id)), 1)
        # No store in context: the call degrades, never raises, and
        # never creates anything. (The dispatch module's event-log
        # import must never be touched here: the branch must fail on
        # the missing store BEFORE resolving the log — patching it
        # keeps the test independent of the ambient data dir.)
        with mock.patch("tools.core.dispatch.get_default_log",
                        return_value=self.log):
            outcome = execute_tool(
                "subagent", {"brief": "Do the thing."},
                workspace=self.workspace, shell=self.shell,
                shell_kind=self.kind, timeout=30, max_output=8000,
                chat_id=self.chat_id, tool_call_id="call-8")
        self.assertIn("no chat store", outcome.result)

    def test_store_failure_degrades_to_error_string(self):
        with mock.patch.object(self.store, "create_subagent_run",
                               side_effect=RuntimeError("db down")):
            outcome = self.execute({"brief": "Do the thing.",
                                    "workspace": str(self.workspace)})
        self.assertIn("error: RuntimeError: db down", outcome.result)
        self.assertEqual(self.store.list_subagent_runs(self.chat_id), [])


if __name__ == "__main__":
    unittest.main()
