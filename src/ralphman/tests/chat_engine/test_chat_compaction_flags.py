#!/usr/bin/env python3
"""Unit tests for the shared dropped-set derivation
(:mod:`ralphman.chat_engine.compaction_flags`).

One source of truth behind both flagging paths: ``compacted_dropped_view``
computes the rows/entries the API view drops for one history +
compactions + mode, and ``compaction_recorded_payload`` builds the live
event payload through the same derivation. These tests pin the per-mode
flag sets (strip: tool rows + fully-dropped assistants; placeholder:
tool rows only, never assistants; truncate: every pre-cutoff row) and
the live/refetch parity (the payload's dropped set equals the view's
flag set for the same inputs).

Pure-data tests: no store, no server, no network (the network guard is
installed for the module convention).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_compaction_flags -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guard (network): installed below.
from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    network_guard.setUpModule()


def tearDownModule():
    network_guard.tearDownModule()


from ralphman.chat_engine.compaction_flags import (  # noqa: E402
    compaction_recorded_payload,
    compacted_dropped_view,
)


def _msg(seq, role, **fields):
    """One stored-message dict: seq + role + the fields under test."""
    message = {"seq": seq, "role": role, "content": fields.pop("content", "")}
    message.update(fields)
    return message


def _call(call_id, name="read_file"):
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": "{}"}}


def _attachment():
    return {"name": "a.png", "mime": "image/png", "data": "aaaa"}


class CompactedDroppedViewStripTest(unittest.TestCase):
    """Strip mode: tool rows + fully-dropped assistants + image users."""

    def test_tool_rows_and_fully_dropped_assistant_flagged(self):
        messages = [
            _msg(1, "user", content="do the thing"),
            _msg(2, "assistant", tool_calls=[_call("call_1")]),
            _msg(3, "tool", tool_call_id="call_1", content="result"),
        ]
        compactions = [{"tool_call_ids": ["call_1"]}]
        dropped = compacted_dropped_view(messages, compactions, "strip")
        # The tool row AND the fully-dropped assistant bubble are flagged;
        # the assistant's entry id rides in toolCallIds alongside the
        # tool row's id.
        self.assertEqual(dropped["seqs"], [2, 3])
        self.assertEqual(dropped["fullyDroppedAssistantSeqs"], [2])
        self.assertEqual(sorted(dropped["toolCallIds"]),
                         ["call_1", "call_1"])
        self.assertEqual(dropped["mode"], "strip")

    def test_fully_dropped_assistant_with_content_flagged_too(self):
        # The view keeps the surviving content as a plain message but the
        # tool_calls entries are gone from the API view: the bubble still
        # carries the marker ("if it was compacted, it shows compacted").
        messages = [
            _msg(1, "assistant", content="checking now",
                 tool_calls=[_call("call_1")]),
            _msg(2, "tool", tool_call_id="call_1", content="result"),
        ]
        compactions = [{"tool_call_ids": ["call_1"]}]
        dropped = compacted_dropped_view(messages, compactions, "strip")
        self.assertIn(1, dropped["seqs"])
        self.assertEqual(dropped["fullyDroppedAssistantSeqs"], [1])

    def test_partially_dropped_assistant_not_flagged(self):
        # One of two calls compacted: the entry id is edited out of the
        # view (it rides in toolCallIds) but the bubble survives with its
        # remaining call — not flagged.
        messages = [
            _msg(1, "assistant", content="",
                 tool_calls=[_call("call_1"), _call("call_2")]),
            _msg(2, "tool", tool_call_id="call_1", content="one"),
            _msg(3, "tool", tool_call_id="call_2", content="two"),
        ]
        compactions = [{"tool_call_ids": ["call_1"]}]
        dropped = compacted_dropped_view(messages, compactions, "strip")
        self.assertNotIn(1, dropped["seqs"])
        self.assertEqual(dropped["fullyDroppedAssistantSeqs"], [])
        self.assertEqual(dropped["seqs"], [2])
        # The edited-out assistant entry id is still reported.
        self.assertIn("call_1", dropped["toolCallIds"])

    def test_image_stripped_users_flagged_except_newest(self):
        messages = [
            _msg(1, "user", content="first", attachments=[_attachment()]),
            _msg(2, "user", content="second", attachments=[_attachment()]),
        ]
        # A compaction that recorded zero tool ids: the image-strip flag
        # rule still runs (it keys off a compaction EXISTING).
        compactions = [{"tool_call_ids": []}]
        dropped = compacted_dropped_view(messages, compactions, "strip")
        self.assertEqual(dropped["seqs"], [1])

    def test_no_compactions_flags_nothing(self):
        # No compaction recorded: the view drops nothing, so nothing is
        # flagged — even user messages with attachments.
        messages = [
            _msg(1, "user", content="first", attachments=[_attachment()]),
            _msg(2, "user", content="second", attachments=[_attachment()]),
        ]
        dropped = compacted_dropped_view(messages, [], "strip")
        self.assertEqual(dropped["seqs"], [])
        self.assertEqual(dropped["toolCallIds"], [])

    def test_empty_history_yields_empty_sets(self):
        dropped = compacted_dropped_view([], [{"tool_call_ids": ["c"]}],
                                         "strip")
        self.assertEqual(dropped["seqs"], [])


class CompactedDroppedViewPlaceholderTest(unittest.TestCase):
    """Placeholder mode: tool rows flagged, assistant bubbles never."""

    def test_tool_rows_flagged_assistants_not(self):
        messages = [
            _msg(1, "user", content="do the thing"),
            _msg(2, "assistant", content="", tool_calls=[_call("call_1")]),
            _msg(3, "tool", tool_call_id="call_1", content="result"),
        ]
        compactions = [{"tool_call_ids": ["call_1"]}]
        dropped = compacted_dropped_view(messages, compactions,
                                         "placeholder")
        # Every message keeps its place: only the placeholdered tool row
        # is flagged; the assistant's entries survive intact.
        self.assertEqual(dropped["seqs"], [3])
        self.assertEqual(dropped["toolCallIds"], ["call_1"])
        self.assertEqual(dropped["fullyDroppedAssistantSeqs"], [])

    def test_image_strip_rule_unchanged(self):
        messages = [
            _msg(1, "user", content="first", attachments=[_attachment()]),
            _msg(2, "user", content="second", attachments=[_attachment()]),
        ]
        dropped = compacted_dropped_view(messages, [{"tool_call_ids": []}],
                                         "placeholder")
        self.assertEqual(dropped["seqs"], [1])


class CompactedDroppedViewTruncateTest(unittest.TestCase):
    """Truncate mode: every row before the cutoff, whatever its role."""

    def test_every_pre_cutoff_message_flagged(self):
        messages = [
            _msg(1, "user", content="old", attachments=[_attachment()]),
            _msg(2, "assistant", content="", tool_calls=[
                _call("compactc1", name="compact")]),
            _msg(3, "tool", tool_call_id="compactc1", content="summary"),
            _msg(4, "user", content="new"),
            _msg(5, "assistant", content="done"),
        ]
        compactions = [{"tool_call_ids": ["compactc1"]}]
        dropped = compacted_dropped_view(messages, compactions, "truncate")
        # The cutoff is the compact call's assistant message (seq 2):
        # everything before it is dropped, the cutoff message and later
        # rows survive.
        self.assertEqual(dropped["seqs"], [1])

    def test_no_compact_call_keeps_plain_view(self):
        messages = [
            _msg(1, "user", content="old"),
            _msg(2, "assistant", content="hi"),
        ]
        dropped = compacted_dropped_view(messages, [{"tool_call_ids": []}],
                                         "truncate")
        self.assertEqual(dropped["seqs"], [])

    def test_messages_without_seq_never_flagged(self):
        messages = [
            {"role": "user", "content": "no seq"},
            _msg(2, "assistant", content="", tool_calls=[
                _call("compactc1", name="compact")]),
            _msg(3, "tool", tool_call_id="compactc1", content="summary"),
        ]
        dropped = compacted_dropped_view(messages, [{"tool_call_ids": []}],
                                         "truncate")
        # Cutoff = 2 (the compact call's assistant): the seq-less row
        # cannot be ordered against it and survives; nothing is flagged.
        self.assertEqual(dropped["seqs"], [])


class CompactedDroppedViewModeTest(unittest.TestCase):
    """The mode resolution inside the helper."""

    def test_unknown_mode_falls_back_to_strip(self):
        messages = [
            _msg(1, "assistant", content="", tool_calls=[_call("call_1")]),
            _msg(2, "tool", tool_call_id="call_1", content="result"),
        ]
        compactions = [{"tool_call_ids": ["call_1"]}]
        dropped = compacted_dropped_view(messages, compactions, "nonsense")
        self.assertEqual(dropped["mode"], "strip")
        self.assertEqual(dropped["seqs"], [1, 2])


class CompactionRecordedPayloadTest(unittest.TestCase):
    """The live-event payload: legacy key + additive dropped set."""

    def _fixture(self):
        messages = [
            _msg(1, "user", content="do the thing"),
            _msg(2, "assistant", content="", tool_calls=[_call("call_1")]),
            _msg(3, "tool", tool_call_id="call_1", content="result"),
        ]
        compactions = [{"tool_call_ids": ["call_1"]}]
        return messages, compactions

    def test_payload_dropped_set_equals_refetch_flag_set(self):
        # Live/refetch parity: the payload's dropped set is the SAME
        # derivation result the refetch flagging consumes.
        messages, compactions = self._fixture()
        view = compacted_dropped_view(messages, compactions, "strip")
        payload = compaction_recorded_payload(
            "c1", ["call_1"], messages, compactions, "strip")
        self.assertEqual(payload["chatId"], "c1")
        # The legacy key stays the recorded ids only (old consumers).
        self.assertEqual(payload["toolCallIds"], ["call_1"])
        self.assertEqual(payload["compactMode"], "strip")
        self.assertEqual(payload["droppedSeqs"], view["seqs"])
        self.assertEqual(payload["droppedToolCallIds"], view["toolCallIds"])

    def test_payload_includes_mode_aware_sets(self):
        messages, compactions = self._fixture()
        payload = compaction_recorded_payload(
            "c1", ["call_1"], messages, compactions, "strip")
        # The flagged rows: the fully-dropped assistant (seq 2) and the
        # stripped tool row (seq 3).
        self.assertEqual(payload["droppedSeqs"], [2, 3])

    def test_fallback_shape_on_derivation_failure(self):
        # A broken derivation degrades to the pre-extension ids-only
        # shape (still correct for the strip-mode tool-result marking
        # the legacy key drives) instead of dropping the event.
        payload = compaction_recorded_payload(
            "c1", ["call_1"], [None], [{"tool_call_ids": ["call_1"]}],
            "strip")
        self.assertEqual(payload, {"chatId": "c1", "toolCallIds": ["call_1"]})


if __name__ == "__main__":
    unittest.main()
