"""Unit tests for the `chat_rename` tool (goal 3).

The tool lets the model rename the chat the current turn is running in.
It goes through goal 1's shared rename path (store rename +
``chat_updated`` SSE event) and is registered in the chat registry
only — the loop registries must never see it.

Run with:  python -m unittest tools.test_chat_rename -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ralphman"))

from tools.chat_rename import TOOL_NAME, TOOL_SPEC, chat_rename
from tools.chat_registry import TOOLS as CHAT_TOOLS
from tools.chat_registry import execute_tool as chat_execute_tool
from tools.chat_registry import tool_metadata as chat_tool_metadata
from tools.loop_registry import TOOLS as V1_TOOLS
from tools.loop_registry import execute_tool as v1_execute_tool
from tools.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.loop_registry_v2 import execute_tool as v2_execute_tool

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store")


def _execute(name, arguments, **kwargs):
    """Call the chat registry's execute_tool with the required kwargs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        return chat_execute_tool(
            name, arguments,
            workspace=Path(tmpdir), shell=["/bin/sh"],
            shell_kind="posix", timeout=5, max_output=1000,
            **kwargs,
        )


class ToolFunctionTests(unittest.TestCase):
    def test_rename_calls_wired_callable_and_names_new_title(self):
        seen = []

        def rename(title):
            seen.append(title)
            return {"id": "c1", "title": title}

        result = chat_rename("c1", rename, {"title": "SQLite WAL"})
        self.assertEqual(seen, ["SQLite WAL"])
        self.assertIn("SQLite WAL", result)
        self.assertNotIn("error", result)

    def test_empty_title_rejected(self):
        result = chat_rename("c1", lambda t: {"title": t}, {"title": "  "})
        self.assertIn("error", result)

    def test_missing_wiring_reports_error(self):
        result = chat_rename(None, None, {"title": "Whatever"})
        self.assertIn("error", result)
        self.assertIn("not available", result)

    def test_rename_exception_does_not_escape(self):
        def rename(title):
            raise ValueError("Title must not be empty.")

        result = chat_rename("c1", rename, {"title": "x"})
        self.assertIn("error", result)
        self.assertIn("ValueError", result)

    def test_tool_spec_shape(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        parameters = TOOL_SPEC["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]), {"title"})
        self.assertEqual(parameters["required"], ["title"])


class ChatRegistryDispatchTests(unittest.TestCase):
    def setUp(self):
        # Wire the shared rename helper (ralphman/chat_api.py) to a
        # temporary store so the wired test exercises goal 1's helper
        # (store rename + chat_updated event) end to end.
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {}
        import paths
        for name in _PATH_ATTRS:
            self._orig[name] = getattr(paths, name)
        paths.configure(root=self.tmpdir,
                        data_dir=os.path.join(self.tmpdir, "data"),
                        journal_mode="OFF")
        self.paths = paths
        self.store = paths.get_chat_store()
        self.chat = self.store.create_chat("Old Title")
        self.chat_id = self.chat["id"]

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if self.paths.chat_store is not None:
            self.paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_wired_rename_updates_store_and_publishes_chat_updated(self):
        import chat_api
        import events as events_module
        q = events_module.bus.subscribe(self.chat_id)
        try:
            outcome = _execute(
                TOOL_NAME, {"title": "SQLite WAL investigation"},
                chat_id=self.chat_id,
                chat_rename_fn=lambda title: chat_api.rename_chat(
                    self.chat_id, title),
            )
        finally:
            events_module.bus.unsubscribe(self.chat_id, q)
        self.assertIn("SQLite WAL investigation", outcome.result)
        self.assertNotIn("error", outcome.result)
        # The store carries the new title.
        self.assertEqual(
            self.store.get_chat(self.chat_id)["title"],
            "SQLite WAL investigation")
        # The shared helper published chat_updated on the chat's channel.
        self.assertFalse(q.empty())
        event = q.get_nowait()
        self.assertEqual(event["type"], "chat_updated")
        self.assertEqual(event["chatId"], self.chat_id)
        self.assertEqual(event["payload"]["title"],
                         "SQLite WAL investigation")

    def test_unwired_rename_reports_error(self):
        outcome = _execute(TOOL_NAME, {"title": "Whatever"})
        self.assertIn("error", outcome.result)
        self.assertIn("not available", outcome.result)
        # The chat was not renamed.
        self.assertEqual(self.store.get_chat(self.chat_id)["title"],
                         "Old Title")

    def test_metadata_labels_the_call_with_the_new_title(self):
        metadata = chat_tool_metadata(
            TOOL_NAME, {"title": "SQLite WAL investigation"})
        self.assertEqual(metadata["label"],
                         'chat_rename "SQLite WAL investigation"')
        self.assertEqual(metadata["title"], "SQLite WAL investigation")


class RegistryIsolationTests(unittest.TestCase):
    def test_chat_registry_offers_chat_rename(self):
        names = {spec["function"]["name"] for spec in CHAT_TOOLS}
        self.assertIn(TOOL_NAME, names)

    def test_v1_loop_registry_does_not_offer_chat_rename(self):
        names = {spec["function"]["name"] for spec in V1_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

    def test_v2_loop_registry_does_not_offer_chat_rename(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

    def test_v1_dispatch_rejects_chat_rename(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v1_execute_tool(
                TOOL_NAME, {"title": "x"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("unknown tool", outcome.result)

    def test_v2_dispatch_rejects_chat_rename(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"title": "x"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()