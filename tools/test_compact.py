"""Unit tests for the `compact` tool (all-or-nothing).

The model calls ``compact(summary="...")`` with no id selection: the
engine strips all prior tool results (every stored tool result not
already compacted — the old keep-recent guard was removed)
and replaces everything stripped with the summary. The engine-built
callable (``chat_engine._make_compact_fn``) collects the eligible ids
and records the compaction; it refuses with a ``ValueError`` when
nothing is compactable. The tool module itself checks the summary
shape and cap.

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

from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from tools.chat_registry import TOOLS as CHAT_TOOLS
from tools.chat_registry import execute_tool as chat_execute_tool
from tools.chat_registry import tool_metadata as chat_tool_metadata
from tools.compact import (
    LOOP_COMPACT_TOOL_SPEC, MAX_SUMMARY_CHARS, TOOL_NAME, TOOL_SPEC,
    compact, loop_compact, loop_compact_spec_for,
)
from tools.db_template import PathsTemplateMixin
from tools.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.loop_registry_v2 import execute_tool as v2_execute_tool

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
    """The pure tool function: summary shape, cap, confirmation text."""

    def test_happy_path_confirmation_omits_summary(self):
        seen = []

        def compact_fn(summary):
            seen.append(summary)
            return {"id": 1, "tool_call_ids": ["A", "B"],
                    "summary": summary, "created": 0.0,
                    "stripped_chars": 500}

        result = compact("c1", compact_fn, {"summary": "stuff"})
        self.assertEqual(seen, ["stuff"])
        self.assertIn("2 tool result(s)", result)
        self.assertIn("saved", result)
        # The summary is not echoed back: it survives in the preserved
        # tool-call arguments, so echoing it would duplicate tokens.
        self.assertNotIn("stuff", result)
        self.assertNotIn("summary:", result)
        self.assertNotIn("error", result)

    def test_missing_wiring_reports_error(self):
        result = compact(None, None, {"summary": "s"})
        self.assertIn("error", result)
        self.assertIn("not available", result)

    def test_missing_summary_rejected(self):
        result = compact("c1", lambda s: {}, {})
        self.assertIn("error", result)
        self.assertIn("summary", result)

    def test_empty_summary_rejected(self):
        result = compact("c1", lambda s: {}, {"summary": "   "})
        self.assertIn("error", result)

    def test_non_string_summary_rejected(self):
        result = compact("c1", lambda s: {}, {"summary": 42})
        self.assertIn("error", result)

    def test_summary_cap_enforced(self):
        result = compact("c1", lambda s: {},
                         {"summary": "x" * (MAX_SUMMARY_CHARS + 1)})
        self.assertIn("error", result)
        self.assertIn("shorter", result)
        # At the cap the summary is accepted.
        result = compact("c1", lambda s: {"stripped_chars": 0},
                         {"summary": "x" * MAX_SUMMARY_CHARS})
        self.assertNotIn("error", result)

    def test_custom_cap_enforced_and_accepted(self):
        # A caller-supplied cap (the resolved ``compactSummaryMaxChars``
        # setting) replaces the default: over it is refused, at it OK.
        result = compact("c1", lambda s: {},
                         {"summary": "x" * 101}, max_chars=100)
        self.assertIn("error", result)
        self.assertIn("the cap is 100", result)
        result = compact("c1", lambda s: {"stripped_chars": 0},
                         {"summary": "x" * 100}, max_chars=100)
        self.assertNotIn("error", result)

    def test_missing_cap_falls_back_to_default(self):
        # ``max_chars=None`` (the setting absent from a hand-built
        # settings dict) must never break a turn: the default cap
        # applies, unchanged.
        result = compact("c1", lambda s: {},
                         {"summary": "x" * (MAX_SUMMARY_CHARS + 1)},
                         max_chars=None)
        self.assertIn("error", result)
        self.assertIn(str(MAX_SUMMARY_CHARS), result)
        result = compact("c1", lambda s: {"stripped_chars": 0},
                         {"summary": "x" * MAX_SUMMARY_CHARS},
                         max_chars=None)
        self.assertNotIn("error", result)

    def test_nothing_compactable_reports_error(self):
        def compact_fn(summary):
            raise ValueError("nothing to compact: no tool results stored "
                             "in this chat.")

        result = compact("c1", compact_fn, {"summary": "s"})
        self.assertIn("error", result)
        self.assertIn("nothing to compact", result)

    def test_compact_fn_exception_does_not_escape(self):
        def compact_fn(summary):
            raise RuntimeError("store exploded")

        result = compact("c1", compact_fn, {"summary": "s"})
        self.assertIn("error", result)
        self.assertIn("RuntimeError", result)

    def test_tool_spec_has_no_id_selection(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        parameters = TOOL_SPEC["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]), {"summary"})
        self.assertEqual(parameters["required"], ["summary"])
        self.assertNotIn("tool_call_ids", parameters["properties"])

    def test_loop_compact_enforces_the_supplied_cap(self):
        # The loop branch enforces the caller-resolved cap the same
        # way the chat's does: over it is refused (naming the cap),
        # at it is accepted; ``None`` keeps the default.
        result = loop_compact(lambda s: {}, {"summary": "x" * 101},
                              max_chars=100)
        self.assertIn("error", result)
        self.assertIn("the cap is 100", result)
        result = loop_compact(lambda s: {"collapsed": 0, "stripped_chars": 0},
                              {"summary": "x" * 100}, max_chars=100)
        self.assertNotIn("error", result)
        result = loop_compact(lambda s: {},
                              {"summary": "x" * (MAX_SUMMARY_CHARS + 1)},
                              max_chars=None)
        self.assertIn("error", result)
        self.assertIn(str(MAX_SUMMARY_CHARS), result)


class LoopCompactSpecTests(unittest.TestCase):
    """The per-turn loop spec builder: cap interpolation."""

    def test_spec_carries_the_configured_cap(self):
        spec = loop_compact_spec_for(100)
        description = spec["function"]["parameters"]["properties"][
            "summary"]["description"]
        self.assertIn("at most 100 characters", description)
        self.assertNotIn("a few KB", description)
        # The description keeps the loop variant's collapse contract.
        self.assertIn("this tool call", description)

    def test_spec_defaults_to_the_module_cap(self):
        description = loop_compact_spec_for()["function"][
            "parameters"]["properties"]["summary"]["description"]
        self.assertIn(str(MAX_SUMMARY_CHARS), description)

    def test_static_spec_is_never_mutated(self):
        loop_compact_spec_for(100)
        description = LOOP_COMPACT_TOOL_SPEC["function"][
            "parameters"]["properties"]["summary"]["description"]
        self.assertIn("a few KB max", description)


class CompactFnTests(PathsTemplateMixin, unittest.TestCase):
    """The engine-built callable: eligible-id collection + recording."""

    def setUp(self):
        # Per-test template copy (PathsTemplateMixin) before configure.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {}
        import paths
        for name in _PATH_ATTRS:
            self._orig[name] = getattr(paths, name)
        # The DB-template harness (tools.db_template.PathsTemplateMixin)
        # builds one pre-migrated board template per class; this runs
        # paths.configure() as before and swaps in a board store opened
        # over a template copy (no per-test board migration).
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        self.paths = paths
        self.store = paths.get_chat_store()
        self.chat = self.store.create_chat("Compact")
        self.chat_id = self.chat["id"]
        import chat_engine
        self.compact_fn = chat_engine._make_compact_fn(
            self.store, self.chat_id)

    def tearDown(self):
        store = self.paths.chat_store
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Per-test template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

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

    def test_happy_path_records_all_eligible_ids(self):
        self._seed()
        record = self.compact_fn("the summary")
        # Every stored tool result is stripped (the keep-recent guard
        # is gone: a compact may run at any point).
        self.assertEqual(record["tool_call_ids"], ["A", "B", "C"])
        self.assertEqual(record["summary"], "the summary")
        self.assertEqual(record["stripped_chars"], len("result A")
                         + len("result B") + len("result C"))
        compactions = self.store.list_compactions(self.chat_id)
        self.assertEqual(len(compactions), 1)
        self.assertEqual(compactions[0]["tool_call_ids"], ["A", "B", "C"])
        # Messages are untouched: the tool never deletes or modifies.
        roles = [m["role"] for m in self.store.list_messages(self.chat_id)]
        self.assertEqual(roles.count("tool"), 3)

    def test_single_group_compacts(self):
        # One group only: still compactable — the old keep-recent guard
        # refused this case; a compact may run at any point now.
        self.store.add_message(self.chat_id, "assistant", "", tool_calls=[
            {"id": "A", "type": "function",
             "function": {"name": "read_file", "arguments": "{}"}}])
        self.store.add_message(self.chat_id, "tool", "result A",
                               tool_call_id="A")
        record = self.compact_fn("the summary")
        self.assertEqual(record["tool_call_ids"], ["A"])
        self.assertEqual(self.store.list_compactions(self.chat_id)[0][
            "tool_call_ids"], ["A"])

    def test_empty_chat_refuses(self):
        with self.assertRaises(ValueError) as ctx:
            self.compact_fn("the summary")
        self.assertIn("nothing to compact", str(ctx.exception))

    def test_already_compacted_ids_are_skipped(self):
        self._seed()
        first = self.compact_fn("first")
        self.assertEqual(first["tool_call_ids"], ["A", "B", "C"])
        # A second compaction finds nothing new: every id is already
        # compacted.
        with self.assertRaises(ValueError) as ctx:
            self.compact_fn("second")
        self.assertIn("already compacted", str(ctx.exception))
        self.assertEqual(len(self.store.list_compactions(self.chat_id)), 1)

    def test_group_with_repeated_id_counts_once(self):
        # The same id can legitimately appear in consecutive results
        # (e.g. a watch placeholder); the id is recorded once but every
        # message carrying it is stripped.
        self.store.add_message(self.chat_id, "tool", "result A1",
                               tool_call_id="A")
        self.store.add_message(self.chat_id, "tool", "result A2",
                               tool_call_id="A")
        self.store.add_message(self.chat_id, "tool", "result C",
                               tool_call_id="C")
        record = self.compact_fn("the summary")
        self.assertEqual(record["tool_call_ids"], ["A", "C"])
        self.assertEqual(record["stripped_chars"],
                         len("result A1") + len("result A2")
                         + len("result C"))


class ChatRegistryDispatchTests(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        # Per-test template copy (PathsTemplateMixin) before configure.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {}
        import paths
        for name in _PATH_ATTRS:
            self._orig[name] = getattr(paths, name)
        # The DB-template harness (tools.db_template.PathsTemplateMixin)
        # builds one pre-migrated board template per class; this runs
        # paths.configure() as before and swaps in a board store opened
        # over a template copy (no per-test board migration).
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        self.paths = paths
        self.store = paths.get_chat_store()
        self.chat = self.store.create_chat("Compact")
        self.chat_id = self.chat["id"]
        import chat_engine
        self.compact_fn = chat_engine._make_compact_fn(
            self.store, self.chat_id)

    def tearDown(self):
        store = self.paths.chat_store
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Per-test template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def test_dispatch_records_compaction_and_confirms(self):
        self.store.add_message(self.chat_id, "tool", "result A",
                               tool_call_id="A")
        self.store.add_message(self.chat_id, "tool", "result B",
                               tool_call_id="B")
        self.store.add_message(self.chat_id, "tool", "result C",
                               tool_call_id="C")
        outcome = _execute(TOOL_NAME, {"summary": "stuff"},
                           chat_id=self.chat_id, compact_fn=self.compact_fn)
        self.assertNotIn("error", outcome.result)
        self.assertIn("3 tool result(s)", outcome.result)
        self.assertIn("saved", outcome.result)
        # The summary is not echoed back into the result.
        self.assertNotIn("stuff", outcome.result)
        self.assertEqual(
            self.store.list_compactions(self.chat_id)[0]["tool_call_ids"],
            ["A", "B", "C"])

    def test_dispatch_nothing_compactable_reports_error(self):
        # Zero tool results stored: the only remaining refusal.
        outcome = _execute(TOOL_NAME, {"summary": "stuff"},
                           chat_id=self.chat_id, compact_fn=self.compact_fn)
        self.assertIn("error", outcome.result)
        self.assertIn("nothing to compact", outcome.result)
        self.assertEqual(self.store.list_compactions(self.chat_id), [])

    def test_unwired_compact_reports_error(self):
        outcome = _execute(TOOL_NAME, {"summary": "s"})
        self.assertIn("error", outcome.result)
        self.assertIn("not available", outcome.result)

    def test_dispatch_honours_the_resolved_summary_cap(self):
        # The dispatch kwarg carries the turn-resolved cap straight to
        # the enforcement seam: over it is refused with the custom cap
        # named, at it records normally.
        self.store.add_message(self.chat_id, "tool", "result A",
                               tool_call_id="A")
        outcome = _execute(TOOL_NAME, {"summary": "x" * 101},
                           chat_id=self.chat_id, compact_fn=self.compact_fn,
                           compact_summary_max_chars=100)
        self.assertIn("error", outcome.result)
        self.assertIn("the cap is 100", outcome.result)
        self.assertEqual(self.store.list_compactions(self.chat_id), [])
        outcome = _execute(TOOL_NAME, {"summary": "x" * 100},
                           chat_id=self.chat_id, compact_fn=self.compact_fn,
                           compact_summary_max_chars=100)
        self.assertNotIn("error", outcome.result)
        self.assertEqual(
            self.store.list_compactions(self.chat_id)[0]["tool_call_ids"],
            ["A"])

    def test_metadata_labels_the_call(self):
        metadata = chat_tool_metadata(TOOL_NAME, {"summary": "s"})
        self.assertEqual(metadata["label"], "compact")


class RegistryIsolationTests(unittest.TestCase):
    def test_chat_registry_offers_compact(self):
        names = {spec["function"]["name"] for spec in CHAT_TOOLS}
        self.assertIn(TOOL_NAME, names)

    def test_v2_loop_registry_offers_compact(self):
        # The v2 loop offers its in-memory compact variant (wired via
        # ``loop_compact_fn``); the chat keeps the store-backed tool.
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertIn(TOOL_NAME, names)

    def test_v2_dispatch_compact_requires_wiring(self):
        # The v2 dispatch routes the call; without the loop's
        # ``loop_compact_fn`` wiring it reports the not-available error
        # (never the chat's store path).
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"summary": "s"},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("not available", outcome.result)

    def test_v2_spec_is_the_loop_variant(self):
        spec = next(spec for spec in V2_TOOLS
                    if spec["function"]["name"] == TOOL_NAME)
        self.assertIn("iteration", spec["function"]["description"])


if __name__ == "__main__":
    unittest.main()
