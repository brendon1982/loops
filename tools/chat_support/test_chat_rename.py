"""Unit tests for the `chat_rename` tool.

The tool lets the model rename the chat the current turn is running in.
It goes through the shared rename path (store rename +
``chat_updated`` SSE event) and is registered in the chat registry
only — the loop registries must never see it.

Run with:  python -m unittest tools.chat_support.test_chat_rename -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]
                 / "src" / "ralphman"))

from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from tools.chat_support.chat_rename import TOOL_NAME, TOOL_SPEC, chat_rename
from tools.chat_support.chat_registry import TOOLS as CHAT_TOOLS
from tools.support.db_template import PathsTemplateMixin
from tools.chat_support.chat_registry import execute_tool as chat_execute_tool
from tools.chat_support.chat_registry import tool_metadata as chat_tool_metadata
from tools.feature_board.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.feature_board.loop_registry_v2 import execute_tool as v2_execute_tool

_PATH_ATTRS = ("ROOT_DIR", "RUNS_DIR",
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


class ChatRegistryDispatchTests(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        # Wire the shared rename helper (ralphman/chat_api/) to a
        # temporary store so the wired test exercises the shared helper
        # (store rename + chat_updated event) end to end.
        # Per-test template copy (PathsTemplateMixin) before configure.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {}
        import ralphman.paths as paths
        for name in _PATH_ATTRS:
            self._orig[name] = getattr(paths, name)
        # The DB-template harness (tools.support.db_template.PathsTemplateMixin)
        # builds one pre-migrated board template per class; this runs
        # paths.configure() as before and swaps in a board store opened
        # over a template copy (no per-test board migration).
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        self.paths = paths
        self.store = paths.get_chat_store()
        self.chat = self.store.create_chat("Old Title")
        self.chat_id = self.chat["id"]

    def tearDown(self):
        # Capture the configured store BEFORE the snapshot restore
        # overwrites ``paths``: the restore swaps the temp store out,
        # and an unclosed store leaks its flush timer (the
        # chat-store-flush guard fails the module otherwise).
        store = self.paths.chat_store
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Per-test template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def test_wired_rename_updates_store_and_publishes_chat_updated(self):
        import ralphman.chat_api as chat_api
        import ralphman.events as events_module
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

    def test_v2_loop_registry_does_not_offer_chat_rename(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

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
