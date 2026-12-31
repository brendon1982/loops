"""Tests for ``shared.message_wellformedness`` and its chokepoint use.

Covers the validator itself (each violation class, with the offending
ids in the message), the ``api_router.chat`` tripwire (WARNING logged
on a malformed list, dispatch still happens; no log on a well-formed
list), and two positive controls that pin the invariant on real
producer output: :func:`shared.context_pressure.collapse_tool_results`
(the loop's compaction primitive) and
:func:`ralphman.chat_engine.context.build_chat_messages` (the chat
API view). Both must pass the validator on representative inputs —
executable proof, not folklore.
"""

import os
import sys
import unittest
from unittest import mock

# Allow running this module directly
# (`python shared/tests/context/test_message_wellformedness.py`) as well as
# via discovery from the repository root.
sys.path.insert(0,
                os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

from shared import api_router, message_wellformedness  # noqa: E402
from shared.message_wellformedness import (  # noqa: E402
    message_skeleton,
    validate_messages,
)


def _assistant_call(call_id):
    """One assistant message announcing a single tool call."""
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{
            "id": call_id,
            "type": "function",
            "function": {"name": "write_file", "arguments": "{}"},
        }],
    }


def _tool_message(call_id, content="done"):
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def _wellformed():
    """A representative, well-formed multi-group list."""
    return [
        {"role": "system", "content": "you are helpful"},
        {"role": "user", "content": "hello"},
        _assistant_call("call_a"),
        _tool_message("call_a"),
        _assistant_call("call_b"),
        _tool_message("call_b"),
        {"role": "assistant", "content": "all done"},
    ]


class WellFormedListTests(unittest.TestCase):
    def test_wellformed_list_passes(self):
        self.assertEqual(validate_messages(_wellformed()), [])

    def test_empty_and_plain_lists_pass(self):
        self.assertEqual(validate_messages([]), [])
        self.assertEqual(
            validate_messages([
                {"role": "system", "content": "s"},
                {"role": "user", "content": "u"},
                {"role": "assistant", "content": "a"},
            ]), [])

    def test_input_is_never_mutated(self):
        messages = _wellformed()
        snapshot = [dict(m) for m in messages]
        validate_messages(messages)
        self.assertEqual(messages, snapshot)


class OrphanToolCallTests(unittest.TestCase):
    def test_announced_call_without_result_is_orphan(self):
        messages = [
            {"role": "user", "content": "hi"},
            _assistant_call("call_x"),
            {"role": "assistant", "content": "oops"},
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertIn("orphan tool_calls entry", violations[0])
        self.assertIn("call_x", violations[0])

    def test_result_before_the_announcement_is_orphan(self):
        # The endpoint reads the list in order: a tool message before
        # the assistant message that announced it does not answer it,
        # so the announced call stays an orphan (class 1). The tool
        # message itself carries a matching id, so class 2 does not
        # fire — only the ordering break is reported.
        messages = [
            _tool_message("call_y"),
            _assistant_call("call_y"),
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertTrue(violations[0].startswith("orphan tool_calls"))
        self.assertIn("call_y", violations[0])

    def test_partially_answered_group_reports_only_missing_id(self):
        messages = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_a", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}},
                {"id": "call_b", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}},
            ]},
            _tool_message("call_a"),
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertIn("call_b", violations[0])
        self.assertNotIn("call_a", violations[0])


class OrphanToolMessageTests(unittest.TestCase):
    def test_tool_message_without_announcement_is_orphan(self):
        messages = [
            {"role": "user", "content": "hi"},
            _tool_message("call_z"),
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertIn("orphan tool message", violations[0])
        self.assertIn("call_z", violations[0])

    def test_tool_message_without_tool_call_id_is_orphan(self):
        messages = [
            {"role": "user", "content": "hi"},
            {"role": "tool", "content": "no id here"},
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertIn("orphan tool message", violations[0])

    def test_answer_before_announcement_reports_only_orphan_call(self):
        # The tool message carries an id that IS announced (by the
        # following assistant message), so class 2 does not fire;
        # the in-order break shows up as the class-1 orphan call.
        messages = [
            _tool_message("call_p"),
            _assistant_call("call_p"),
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertTrue(violations[0].startswith("orphan tool_calls"))


class OrphanedOrderingTests(unittest.TestCase):
    def test_orphan_between_announcement_and_results_is_ordering(self):
        # An unannounced tool message wedged inside an announcement
        # window whose results arrive later: the ordering variant.
        messages = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_a", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}},
            ]},
            _tool_message("call_ghost"),
            _tool_message("call_a"),
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertIn("call_ghost", violations[0])
        self.assertIn("between an announcing assistant message",
                      violations[0])

    def test_orphan_after_window_closed_is_plain_orphan(self):
        # Same orphan id, but the window has already closed: no later
        # message re-opens it, so the plain class-2 wording applies.
        messages = [
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "call_a", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}},
            ]},
            _tool_message("call_a"),
            _tool_message("call_ghost"),
        ]
        violations = validate_messages(messages)
        self.assertEqual(len(violations), 1)
        self.assertIn("call_ghost", violations[0])
        self.assertNotIn("between an announcing", violations[0])


class SkeletonTests(unittest.TestCase):
    def test_skeleton_has_no_content_text(self):
        messages = [
            {"role": "assistant", "content": "secret plan",
             "tool_calls": [{"id": "call_a"}]},
            {"role": "tool", "tool_call_id": "call_a",
             "content": "secret result"},
        ]
        skeleton = message_skeleton(messages)
        self.assertEqual(skeleton[0]["content_len"], len("secret plan"))
        self.assertEqual(skeleton[0]["tool_calls"], ["call_a"])
        self.assertEqual(skeleton[1]["tool_call_id"], "call_a")
        self.assertNotIn("secret", repr(skeleton))

    def test_skeleton_handles_empty_and_weird_input(self):
        self.assertEqual(message_skeleton([]), [])
        self.assertEqual(message_skeleton(None), [])
        skeleton = message_skeleton(["not a dict"])
        self.assertEqual(len(skeleton), 1)


class RouterTripwireTests(unittest.TestCase):
    """``api_router.chat`` warns on a malformed list and dispatches."""

    def _dispatch(self, messages):
        recorder = mock.Mock(
            return_value={"content": "ok", "tool_calls": []})
        with mock.patch.object(api_router.api_client, "chat", recorder):
            result = api_router.chat("http://base/v1", "key", "model",
                                     messages)
        return recorder, result

    def test_malformed_list_logs_warning_and_still_dispatches(self):
        messages = [
            {"role": "user", "content": "hi"},
            _assistant_call("call_dangling"),
        ]
        recorder, result = None, None
        # No provider is passed, so the router also logs its
        # fallback-provider warning; scope the capture to the
        # well-formedness violation warning.
        with self.assertLogs(api_router.logger, level="WARNING") as logs:
            recorder, result = self._dispatch(messages)
        self.assertEqual(recorder.call_count, 1)
        self.assertEqual(result["content"], "ok")
        warnings = [line for line in logs.output
                    if "malformed message list" in line]
        self.assertEqual(len(warnings), 1)
        # The warning names the offending id and never raw content.
        self.assertIn("call_dangling", warnings[0])
        # The dispatch payload is untouched: the router must not
        # mutate the caller's list.
        dispatched = recorder.call_args[0][3]
        self.assertEqual(dispatched, messages)

    def test_wellformed_list_produces_no_warning(self):
        recorder, _ = None, None
        with mock.patch.object(api_router, "logger") as logger_mock:
            recorder, result = self._dispatch(_wellformed())
        self.assertEqual(recorder.call_count, 1)
        # With no provider the router also emits its fallback warning;
        # the well-formedness tripwire must stay silent regardless.
        warnings = [c for c in logger_mock.warning.call_args_list
                    if "malformed message list" in c.args[0]]
        self.assertEqual(len(warnings), 0)


class PositiveControlTests(unittest.TestCase):
    """Real producers must pass the validator on representative input."""

    def test_collapse_tool_results_output_is_wellformed(self):
        from shared.context_pressure import collapse_tool_results

        messages = [
            {"role": "user", "content": "do work"},
            _assistant_call("call_1"),
            _tool_message("call_1", "first result"),
            _assistant_call("call_2"),
            _tool_message("call_2", "second result"),
            _assistant_call("call_3"),
            _tool_message("call_3", "third result"),
            {"role": "assistant", "content": "done"},
        ]
        collapsed = collapse_tool_results(messages, "did stuff",
                                          keep_recent=2)
        self.assertEqual(validate_messages(collapsed), [])

    def test_build_chat_messages_output_is_wellformed(self):
        try:
            from ralphman.chat_engine.context import build_chat_messages
        except ImportError:  # pragma: no cover - direct-module runs
            import chat_engine.context as context_module
            build_chat_messages = context_module.build_chat_messages

        history = [
            {"role": "user", "content": "first", "seq": 1},
            {"role": "assistant", "content": "", "seq": 2,
             "tool_calls": [
                 {"id": "call_1", "type": "function",
                  "function": {"name": "write_file",
                               "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "call_1",
             "content": "written", "seq": 3},
            {"role": "assistant", "content": "all done", "seq": 4},
        ]
        messages = build_chat_messages(history, settings={})
        self.assertEqual(validate_messages(messages), [])


if __name__ == "__main__":
    unittest.main()
