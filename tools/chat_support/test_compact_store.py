"""Store-wired tests for the `compact` tool.

Split out of ``test_compact.py`` (split by area): the pure tool-function
and spec tests stay there; this module holds the tests that drive the
compact tool through a real chat store — the engine-built callable
(``chat_engine._make_compact_fn``: eligible-id collection, recording,
the mode-aware confirmation fields) and the chat-registry dispatch path.
Both share the paths-template harness (``tools.support.db_template.
PathsTemplateMixin``), factored into the base class below.

Run with:  python -m unittest tools.chat_support.test_compact_store -v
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

from tools.chat_support.chat_registry import execute_tool as chat_execute_tool  # noqa: E402
from tools.chat_support.chat_registry import tool_metadata as chat_tool_metadata  # noqa: E402
from tools.chat_support.compact import TOOL_NAME  # noqa: E402
from tools.support.db_template import PathsTemplateMixin  # noqa: E402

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


class StoreWiredCompactTestCase(PathsTemplateMixin, unittest.TestCase):
    """Shared harness: template-copied paths, a fresh chat, the wired fn.

    The DB-template harness (``tools.support.db_template.PathsTemplateMixin``)
    builds one pre-migrated board template per class; setUp runs
    ``paths.configure()`` as before and swaps in a board store opened
    over a template copy (no per-test board migration), saves the
    original ``paths`` attributes, and builds the default-mode
    ``compact_fn`` for a fresh chat.
    """

    def setUp(self):
        # Per-test template copy (PathsTemplateMixin) before configure.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {}
        import ralphman.paths as paths
        for name in _PATH_ATTRS:
            self._orig[name] = getattr(paths, name)
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        self.paths = paths
        self.store = paths.get_chat_store()
        self.chat = self.store.create_chat("Compact")
        self.chat_id = self.chat["id"]
        import ralphman.chat_engine as chat_engine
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


class CompactFnTests(StoreWiredCompactTestCase):
    """The engine-built callable: eligible-id collection + recording."""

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

    def test_record_carries_the_resolved_mode(self):
        # The record tells the tool function which mode's confirmation
        # line to render: the default (unset) resolves to strip, and an
        # explicit mode rides through verbatim.
        import chat_engine
        self._seed()
        self.assertEqual(self.compact_fn("the summary")["compact_mode"],
                         "strip")
        other = self.store.create_chat("Compact2")["id"]
        self.store.add_message(other, "tool", "result X",
                               tool_call_id="X")
        fn = chat_engine._make_compact_fn(
            self.store, other, compact_mode="placeholder")
        record = fn("s")
        self.assertEqual(record["compact_mode"], "placeholder")
        # Only truncate mode adds the drop-set fields.
        self.assertNotIn("dropped_messages", record)

    def test_truncate_record_computes_the_drop_set(self):
        # Truncate mode: the record keeps the recorded ids unchanged
        # but adds the mode-aware drop set — everything before the
        # compact call's assistant message. Fixture (seq order):
        #   1 user, 2 assistant(call1), 3 tool result call1,
        #   4 assistant(compact callc1)  <- cutoff,
        #   5 tool result call2 (SAME-BATCH sibling: persisted AFTER
        #     the cutoff message, so it SURVIVES the truncate view).
        self.store.add_message(self.chat_id, "user", "early turn")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[{"id": "call1",
                                            "type": "function",
                                            "function": {"name": "run",
                                                         "arguments": "{}"}}])
        self.store.add_message(self.chat_id, "tool", "result one",
                               tool_call_id="call1")
        self.store.add_message(self.chat_id, "assistant", "",
                               tool_calls=[{"id": "callc1",
                                            "type": "function",
                                            "function": {"name": "compact",
                                                         "arguments": "{\"summary\": \"s\"}"}}])
        # The same-batch sibling result lands after the cutoff message.
        self.store.add_message(self.chat_id, "tool", "result two",
                               tool_call_id="call2")
        import chat_engine
        fn = chat_engine._make_compact_fn(
            self.store, self.chat_id, compact_mode="truncate")
        record = fn("the summary")
        # What gets RECORDED is mode-blind: both eligible ids.
        self.assertEqual(record["tool_call_ids"], ["call1", "call2"])
        self.assertEqual(record["compact_mode"], "truncate")
        # The drop set describes the truncate view, not the record:
        # seq 1-3 dropped (user, assistant call, tool result);
        # call2's result (seq 5) survives the cutoff (seq 4).
        self.assertEqual(record["dropped_messages"], 3)
        self.assertEqual(record["dropped_tool_results"], 1)
        self.assertEqual(record["dropped_chars"],
                         len("early turn") + len("result one"))
        # The rendered confirmation must not claim call2's result.
        from tools.chat_support.compact import compact as compact_tool
        result = compact_tool(self.chat_id, lambda s: record,
                              {"summary": "the summary"})
        self.assertIn("3 message(s)", result)
        self.assertIn("1 tool result(s)", result)
        self.assertNotIn("2 tool result(s)", result)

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


class ChatRegistryDispatchTests(StoreWiredCompactTestCase):
    """The registry dispatch path: kwargs threading + confirmation."""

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


if __name__ == "__main__":
    unittest.main()
