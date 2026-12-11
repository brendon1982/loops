"""Unit tests for the `compact` tool (goal F2).

The tool lets the model choose which earlier tool results to compact
away, with a summary supplied as a parameter. Validation lives in the
engine-built callable (``chat_engine._make_compact_fn``): unknown ids,
already-compacted ids, and the most recent tool-result group are all
refused with actionable feedback and no side effects. The tool module
itself checks the argument shape and the summary cap.

Run with:  python -m unittest tools.test_compact -v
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

from tools.chat_registry import TOOLS as CHAT_TOOLS
from tools.chat_registry import execute_tool as chat_execute_tool
from tools.chat_registry import tool_metadata as chat_tool_metadata
from tools.compact import MAX_SUMMARY_CHARS, TOOL_NAME, TOOL_SPEC, compact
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
    """The pure tool function: argument shape, cap, confirmation text."""

    def test_happy_path_confirmation_carries_summary_and_ids(self):
        seen = []

        def compact_fn(ids, summary):
            seen.append((ids, summary))
            return {"id": 1, "tool_call_ids": ids, "summary": summary,
                    "created": 0.0, "stripped_chars": 500}

        result = compact("c1", compact_fn,
                         {"tool_call_ids": ["A", "B"], "summary": "stuff"})
        self.assertEqual(seen, [(["A", "B"], "stuff")])
        self.assertIn("A, B", result)
        self.assertIn("stuff", result)
        self.assertIn("saved", result)
        self.assertNotIn("error", result)

    def test_missing_wiring_reports_error(self):
        result = compact(None, None,
                         {"tool_call_ids": ["A"], "summary": "s"})
        self.assertIn("error", result)
        self.assertIn("not available", result)

    def test_empty_or_missing_ids_rejected(self):
        fn = lambda ids, s: {}
        for arguments in ({"tool_call_ids": [], "summary": "s"},
                          {"summary": "s"},
                          {"tool_call_ids": "A", "summary": "s"}):
            result = compact("c1", fn, arguments)
            self.assertIn("error", result)

    def test_blank_or_non_string_ids_rejected(self):
        result = compact("c1", lambda ids, s: {},
                         {"tool_call_ids": ["A", "  "], "summary": "s"})
        self.assertIn("error", result)

    def test_duplicate_ids_rejected(self):
        result = compact("c1", lambda ids, s: {},
                         {"tool_call_ids": ["A", "A"], "summary": "s"})
        self.assertIn("error", result)
        self.assertIn("duplicate", result)

    def test_empty_summary_rejected(self):
        result = compact("c1", lambda ids, s: {},
                         {"tool_call_ids": ["A"], "summary": "   "})
        self.assertIn("error", result)

    def test_summary_cap_enforced(self):
        result = compact("c1", lambda ids, s: {},
                         {"tool_call_ids": ["A"],
                          "summary": "x" * (MAX_SUMMARY_CHARS + 1)})
        self.assertIn("error", result)
        self.assertIn("shorter", result)
        # At the cap the summary is accepted.
        result = compact("c1", lambda ids, s: {"stripped_chars": 0},
                         {"tool_call_ids": ["A"],
                          "summary": "x" * MAX_SUMMARY_CHARS})
        self.assertNotIn("error", result)

    def test_compact_fn_exception_does_not_escape(self):
        def compact_fn(ids, summary):
            raise ValueError("unknown tool_call_id(s): Z")

        result = compact("c1", compact_fn,
                         {"tool_call_ids": ["A"], "summary": "s"})
        self.assertIn("error", result)
        self.assertIn("ValueError", result)

    def test_tool_spec_shape(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        parameters = TOOL_SPEC["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]),
                         {"tool_call_ids", "summary"})
        self.assertEqual(parameters["required"],
                         ["tool_call_ids", "summary"])


class CompactFnTests(unittest.TestCase):
    """The engine-built callable: validation + recording against a store."""

    def setUp(self):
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
        self.chat = self.store.create_chat("Compact")
        self.chat_id = self.chat["id"]
        import chat_engine
        self.compact_fn = chat_engine._make_compact_fn(
            self.store, self.chat_id)

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if self.paths.chat_store is not None:
            self.paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _seed(self):
        """Seed two older tool-result groups plus one recent group."""
        self.store.add_message(self.chat_id, "user", "hello")
        self.store.add_message(self.chat_id, "assistant", "", tool_calls=[
            {"id": "A", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}])
        self.store.add_message(self.chat_id, "tool", "result A",
                               tool_call_id="A")
        self.store.add_message(self.chat_id, "assistant", "", tool_calls=[
            {"id": "B", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}])
        self.store.add_message(self.chat_id, "tool", "result B",
                               tool_call_id="B")
        self.store.add_message(self.chat_id, "assistant", "", tool_calls=[
            {"id": "C", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}])
        self.store.add_message(self.chat_id, "tool", "result C",
                               tool_call_id="C")

    def test_happy_path_records_compaction(self):
        self._seed()
        record = self.compact_fn(["A", "B"], "the summary")
        self.assertEqual(record["tool_call_ids"], ["A", "B"])
        self.assertEqual(record["summary"], "the summary")
        self.assertEqual(record["stripped_chars"], len("result A")
                         + len("result B"))
        compactions = self.store.list_compactions(self.chat_id)
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"], ["A", "B"])
        # Messages are untouched: the tool never deletes or modifies.
        roles = [m["role"] for m in self.store.list_messages(self.chat_id)]
        self.assertEqual(roles.count("tool"), 3)

    def test_unknown_ids_refused_and_nothing_recorded(self):
        self._seed()
        with self.assertRaises(ValueError) as ctx:
            self.compact_fn(["A", "Z"], "the summary")
        self.assertIn("Z", str(ctx.exception))
        self.assertIn("A", str(ctx.exception))  # valid ids listed
        self.assertEqual(self.store.list_compactions(self.chat_id), [])

    def test_already_compacted_refused_with_available_list(self):
        self._seed()
        self.compact_fn(["A"], "first")
        with self.assertRaises(ValueError) as ctx:
            self.compact_fn(["A", "B"], "second")
        message = str(ctx.exception)
        self.assertIn("already compacted", message)
        self.assertIn("B", message)  # still available
        self.assertNotIn("A", message.replace("already compacted: A", ""))
        # Only the first compaction is recorded.
        self.assertEqual(len(self.store.list_compactions(self.chat_id)), 1)

    def test_most_recent_group_refused(self):
        self._seed()
        with self.assertRaises(ValueError) as ctx:
            self.compact_fn(["C"], "the summary")
        self.assertIn("most recent", str(ctx.exception))
        self.assertEqual(self.store.list_compactions(self.chat_id), [])
        # Older groups are fine.
        record = self.compact_fn(["A", "B"], "the summary")
        self.assertEqual(record["tool_call_ids"], ["A", "B"])

    def test_empty_chat_refuses_with_no_valid_ids(self):
        with self.assertRaises(ValueError) as ctx:
            self.compact_fn(["A"], "the summary")
        self.assertIn("(none)", str(ctx.exception))


class ChatRegistryDispatchTests(unittest.TestCase):
    def setUp(self):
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
        self.chat = self.store.create_chat("Compact")
        self.chat_id = self.chat["id"]
        import chat_engine
        self.compact_fn = chat_engine._make_compact_fn(
            self.store, self.chat_id)

    def tearDown(self):
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if self.paths.chat_store is not None:
            self.paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_dispatch_records_compaction_and_confirms(self):
        self.store.add_message(self.chat_id, "tool", "result A",
                               tool_call_id="A")
        self.store.add_message(self.chat_id, "tool", "result B",
                               tool_call_id="B")
        self.store.add_message(self.chat_id, "tool", "result C",
                               tool_call_id="C")
        outcome = _execute(
            TOOL_NAME, {"tool_call_ids": ["A", "B"], "summary": "stuff"},
            chat_id=self.chat_id, compact_fn=self.compact_fn)
        self.assertNotIn("error", outcome.result)
        self.assertIn("stuff", outcome.result)
        self.assertEqual(
            self.store.list_compactions(self.chat_id)[0]["tool_call_ids"],
            ["A", "B"])

    def test_unwired_compact_reports_error(self):
        outcome = _execute(TOOL_NAME, {"tool_call_ids": ["A"],
                                       "summary": "s"})
        self.assertIn("error", outcome.result)
        self.assertIn("not available", outcome.result)

    def test_metadata_labels_the_call_with_the_ids(self):
        metadata = chat_tool_metadata(
            TOOL_NAME, {"tool_call_ids": ["A", "B"], "summary": "s"})
        self.assertEqual(metadata["label"], "compact A, B")
        self.assertEqual(metadata["tool_call_ids"], ["A", "B"])


class RegistryIsolationTests(unittest.TestCase):
    def test_chat_registry_offers_compact(self):
        names = {spec["function"]["name"] for spec in CHAT_TOOLS}
        self.assertIn(TOOL_NAME, names)

    def test_v1_loop_registry_does_not_offer_compact(self):
        names = {spec["function"]["name"] for spec in V1_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

    def test_v2_loop_registry_does_not_offer_compact(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

    def test_v1_dispatch_rejects_compact(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v1_execute_tool(
                TOOL_NAME, {"tool_call_ids": ["A"], "summary": "s"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("unknown tool", outcome.result)

    def test_v2_dispatch_rejects_compact(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"tool_call_ids": ["A"], "summary": "s"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()