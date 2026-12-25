"""Tool-result image plumbing for the loop engine.

When a tool outcome carries images (currently only ``read_image``
produces them), the engine attaches them to the in-memory tool-role
message for the turn — the loop never persists them. The attachment is
gated by the provider capability ``tool_result_images``: with the
capability off, the images are dropped from the message with a debug
log. Duplicate detection and event emission keep working on the text
result alone (asserted here on the event payload).

Only the model is faked (``FakeChat``); ``execute_tool`` is patched to
return a scripted ``ToolOutcome`` with an image payload, so no tool
side effects run.

Run with:  python -m unittest ralphman.loop.tests.test_engine_tool_images -v
"""

from __future__ import annotations

import base64
import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

import ralphman.loop.tool_calls as steps_module  # noqa: E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402
from tools.core.outcome import ToolOutcome  # noqa: E402

from .engine_test_base import GOAL, EngineTestBase  # noqa: E402
from .fakes import FakeChat, tool_call  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PNG_B64 = base64.b64encode(PNG).decode("ascii")
RESULT_TEXT = "path: pic.png\nmime: image/png\n(image attached)"
ATTACHMENTS = [{"name": "pic.png", "mime": "image/png", "data": PNG_B64}]

READ_IMAGE_CALL = tool_call("c1", "read_image", {"path": "pic.png"})


class _ToolImagesBase(EngineTestBase):
    """Shared harness: one read_image call per run, scripted outcome."""

    #: Set by concrete classes to the provider under test.
    PROVIDER = "anthropic"

    def setUp(self):
        super().setUp()
        self._real_execute = steps_module.execute_tool
        steps_module.execute_tool = self._fake_execute

    def tearDown(self):
        steps_module.execute_tool = self._real_execute
        super().tearDown()

    def _fake_execute(self, name, arguments, **kwargs):
        return ToolOutcome(result=RESULT_TEXT, exit_code=0,
                           duration_s=0.0, timed_out=False,
                           command=name, metadata={},
                           images=[dict(ATTACHMENTS[0])])

    def _run(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [READ_IMAGE_CALL]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        settings = self.settings()
        settings.provider = self.PROVIDER
        result = run_loop(GOAL, self.workspace, sink, settings, chat=chat)
        self.assertEqual(result.status, "complete")
        return result, sink, chat

    def _second_call_tool_message(self, chat):
        """The tool message as seen by the second model call."""
        return [m for m in chat.calls[1] if m["role"] == "tool"][0]

    def _tool_result_event(self, sink):
        return sink.find("tool_result", 1)


class ToolImagesAnthropicTest(_ToolImagesBase):
    """``provider="anthropic"``: images ride on the in-memory message."""

    PROVIDER = "anthropic"

    def test_tool_message_carries_attachments_for_the_turn(self):
        _result, sink, chat = self._run()
        tool = self._second_call_tool_message(chat)
        self.assertEqual(tool["attachments"], ATTACHMENTS)
        self.assertEqual(tool["content"], RESULT_TEXT)
        # Event emission still works on the text result alone.
        event = self._tool_result_event(sink)
        self.assertIsNotNone(event)
        self.assertEqual(event["payload"]["result"], RESULT_TEXT)
        self.assertNotIn("attachments", event["payload"])

    def test_images_are_never_persisted_by_the_loop(self):
        # The loop engine has no message store: the attachments live
        # only on the in-memory list. Nothing on disk carries them.
        _result, _sink, chat = self._run()
        tool = self._second_call_tool_message(chat)
        self.assertIn("attachments", tool)
        persisted = []
        for root, _dirs, files in os.walk(self.workspace):
            for name in files:
                path = os.path.join(root, name)
                if name in ("GOAL.md", "PROGRESS.md"):
                    continue
                try:
                    with open(path, "rb") as fh:
                        persisted.append(fh.read())
                except OSError:
                    continue
        for blob in persisted:
            self.assertNotIn(PNG_B64.encode("ascii"), blob)


class ToolImagesOpenAiResponsesTest(_ToolImagesBase):
    """``provider="openai-responses"``: the capability gate is on, so
    the attachments ride on the in-memory tool message."""

    PROVIDER = "openai-responses"

    def test_tool_message_carries_attachments_for_the_turn(self):
        _result, _sink, chat = self._run()
        tool = self._second_call_tool_message(chat)
        self.assertEqual(tool["attachments"], ATTACHMENTS)
        self.assertEqual(tool["content"], RESULT_TEXT)


class ToolImagesDroppedTest(_ToolImagesBase):
    """Capability off: images dropped from the message, drop logged."""

    PROVIDER = "openai-compatible"

    def test_images_dropped_with_debug_log(self):
        with self.assertLogs("ralphman.loop.tool_calls", level="DEBUG") as logs:
            _result, sink, chat = self._run()
        self.assertTrue(
            any("dropping" in r.getMessage() and "image" in r.getMessage()
                for r in logs.records))
        tool = self._second_call_tool_message(chat)
        self.assertNotIn("attachments", tool)
        # The text result is untouched: message content and the event
        # payload both still carry it.
        self.assertEqual(tool["content"], RESULT_TEXT)
        event = self._tool_result_event(sink)
        self.assertEqual(event["payload"]["result"], RESULT_TEXT)


class ToolImagesDefaultProviderTest(_ToolImagesBase):
    """The default provider (openai-compatible) drops images too."""

    PROVIDER = "openai-compatible"

    def test_default_provider_drops_images(self):
        # Re-run with the settings helper's default provider (not
        # overridden) to pin the default behaviour.
        with self.assertLogs("ralphman.loop.tool_calls", level="DEBUG") as logs:
            sink = MemorySink()
            chat = FakeChat([
                {"content": "", "tool_calls": [READ_IMAGE_CALL]},
                {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
            ])
            result = run_loop(GOAL, self.workspace, sink,
                              self.settings(), chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertTrue(
            any("dropping" in r.getMessage() for r in logs.records))
        tool = [m for m in chat.calls[1] if m["role"] == "tool"][0]
        self.assertNotIn("attachments", tool)


if __name__ == "__main__":
    unittest.main()
