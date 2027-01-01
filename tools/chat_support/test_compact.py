"""Unit tests for the `compact` tool (all-or-nothing).

The model calls ``compact(summary="...")`` with no id selection: the
engine marks all prior tool results (every stored tool result not
already compacted — the old keep-recent guard was removed) for
compaction; the summary rides in the tool call's arguments. The
engine-built callable (``chat_engine._make_compact_fn``) collects the
eligible ids and records the compaction; it refuses with a
``ValueError`` when nothing is compactable. The tool module itself
checks the summary shape and cap, and renders the mode-accurate
confirmation line from the record's ``compact_mode`` and (in truncate
mode) the engine-computed drop set.

Run with:  python -m unittest tools.chat_support.test_compact -v
"""

from __future__ import annotations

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

from tools.chat_support.chat_registry import TOOLS as CHAT_TOOLS
from tools.chat_support.compact import (
    LOOP_COMPACT_TOOL_SPEC, MAX_SUMMARY_CHARS, TOOL_NAME, TOOL_SPEC,
    compact, loop_compact, loop_compact_spec_for,
)
from tools.feature_board.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.feature_board.loop_registry_v2 import execute_tool as v2_execute_tool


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

    def test_truncate_mode_result_describes_the_real_drop(self):
        # Truncate drops everything before the call, not just the
        # recorded rows: the line reports the engine-computed drop set
        # (message/tool-result counts + the dropped characters), never
        # the recorded count, and never the summary.
        record = {"tool_call_ids": ["A", "B"], "stripped_chars": 500,
                  "compact_mode": "truncate", "dropped_messages": 7,
                  "dropped_tool_results": 2, "dropped_chars": 900}
        result = compact("c1", lambda s: record, {"summary": "stuff"})
        self.assertIn("everything before this tool call was dropped",
                      result)
        self.assertIn("7 message(s)", result)
        self.assertIn("2 tool result(s)", result)
        # The saved figure is computed against the dropped characters,
        # not the recorded rows' stripped_chars (500 - 5 = 495 would be
        # the wrong figure).
        self.assertIn("~895 characters saved", result)
        self.assertNotIn("495", result)
        self.assertNotIn("stuff", result)
        self.assertNotIn("error", result)

    def test_truncate_mode_does_not_claim_surviving_results(self):
        # The over-count case: a recorded tool result that sits AFTER
        # the truncate cutoff survives verbatim — the engine counts it
        # out of the drop set (dropped_tool_results excludes it), so
        # the line must not claim it as compacted.
        record = {"tool_call_ids": ["A", "B"], "stripped_chars": 300,
                  "compact_mode": "truncate", "dropped_messages": 3,
                  "dropped_tool_results": 1, "dropped_chars": 120}
        result = compact("c1", lambda s: record, {"summary": "s"})
        self.assertIn("1 tool result(s)", result)
        # The saved figure comes from the dropped characters (120 - 1),
        # not the recorded rows' stripped_chars.
        self.assertIn("~119 characters saved", result)
        self.assertNotIn("299", result)

    def test_strip_and_placeholder_results_keep_the_shared_line(self):
        # Strip and placeholder drop exactly the recorded tool results:
        # the shared "compacted N tool result(s)" line stays accurate
        # for both (the mode field only changes the truncate wording).
        for mode in (None, "strip", "placeholder"):
            record = {"tool_call_ids": ["A", "B"], "stripped_chars": 500}
            if mode is not None:
                record["compact_mode"] = mode
            result = compact("c1", lambda s, r=record: r,
                             {"summary": "stuff"})
            self.assertEqual(result,
                             "compacted 2 tool result(s) "
                             "(~495 characters saved)")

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
