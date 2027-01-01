#!/usr/bin/env python3
"""Tool-result image plumbing for the chat engine.

When a tool outcome carries images (currently only ``read_image``
produces them), the turn attaches them to the tool-role message — both
the in-memory API view (a multimodal content array on the next model
call) and the persisted row (the generic ``attachments`` column). The
attachment is gated by the provider capability
``tool_result_images``: with the capability off, the images are dropped
from both paths with a debug log.

Only the model is faked (``chat_fn``); the tool executes for real
against the temporary workspace via the chat registry.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_tool_images -v
"""

import base64
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)

PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
PNG_B64 = base64.b64encode(PNG).decode("ascii")

READ_IMAGE_CALL = {
    "id": "call1",
    "type": "function",
    "function": {"name": "read_image",
                 "arguments": '{"path": "pic.png"}'},
}


class _ToolImagesBase(ChatEngineTestCase):
    """Shared harness: one read_image turn; the provider under test is
    supplied by the concrete classes via ``PROVIDER`` (None keeps the
    settings without a provider key)."""

    PROVIDER = None

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.tmpdir, "pic.png"), "wb") as fh:
            fh.write(PNG)

    def _run(self):
        responses = [
            {"content": "", "tool_calls": [READ_IMAGE_CALL]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        settings = dict(SETTINGS)
        if self.PROVIDER is not None:
            settings["provider"] = self.PROVIDER
        result = self._turn(chat_fn, settings=settings)
        return result, calls

    def _stored_tool_message(self):
        return [m for m in self.store.list_messages(self.chat["id"])
                if m["role"] == "tool"][0]

    def _api_view_tool_message(self, calls):
        # The second model call's view of the tool result.
        return [m for m in calls["all_messages"][1]
                if m["role"] == "tool"][0]

    def assertDropLogged(self, logs):
        self.assertTrue(
            any("tool-result" in r.getMessage()
                and "dropping" in r.getMessage()
                for r in logs.records))


class ToolResultImagesAnthropicTest(_ToolImagesBase):
    """``provider="anthropic"``: tool images ride to store and API view."""

    PROVIDER = "anthropic"

    def test_images_are_persisted_and_sent_to_the_model(self):
        result, calls = self._run()
        self.assertEqual(result["reply"], "done")
        # The persisted tool row carries the attachments.
        stored = self._stored_tool_message()
        self.assertEqual(stored["attachments"],
                         [{"name": "pic.png", "mime": "image/png",
                           "data": PNG_B64}])
        self.assertIn("(image attached)", stored["content"])
        # In-turn, the engine appends the raw tool message to the
        # in-memory list: plain-string content plus the attachments key.
        # The client translates that into the Anthropic block array at
        # send time (see shared/anthropic_client.py).
        in_memory = self._api_view_tool_message(calls)
        self.assertIsInstance(in_memory["content"], str)
        self.assertIn("(image attached)", in_memory["content"])
        self.assertEqual(in_memory["attachments"],
                         [{"name": "pic.png", "mime": "image/png",
                           "data": PNG_B64}])

    def test_resume_turn_rebuilds_the_multimodal_view(self):
        # First turn runs and persists the image-bearing tool result.
        _result, _calls = self._run()
        # A resume turn (no user text) rebuilds the API view from the
        # stored history: the tool message comes back as the multimodal
        # array.
        responses = [{"content": "done"}]
        chat_fn, calls = fake_chat_fn(responses)
        settings = dict(SETTINGS, provider="anthropic")
        self._turn(chat_fn, settings=settings, user_text=None)
        tool = [m for m in calls["all_messages"][0]
                if m["role"] == "tool"][0]
        content = tool["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(content[0],
                         {"type": "text",
                          "text": self._stored_tool_message()["content"]})
        self.assertEqual(content[1],
                         {"type": "image_url",
                          "image_url": {"url":
                                        "data:image/png;base64,%s"
                                        % PNG_B64}})


class ToolResultImagesOffTest(_ToolImagesBase):
    """Capability off (no provider key): images dropped everywhere."""

    PROVIDER = None

    def test_images_dropped_from_store_and_api_view(self):
        # The default settings carry no provider: unknown providers get
        # the conservative capability set, so the images must be dropped
        # from both the persisted row and the API view — and the drop
        # must be logged at debug.
        with self.assertLogs("ralphman.chat_engine.turn",
                             level="DEBUG") as logs:
            _result, calls = self._run()
        self.assertDropLogged(logs)
        stored = self._stored_tool_message()
        self.assertNotIn("attachments", stored)
        # The text result still lands; only the image payload is gone.
        self.assertIn("(image attached)", stored["content"])
        # The API view keeps the plain string content: no image part.
        tool = self._api_view_tool_message(calls)
        self.assertIsInstance(tool["content"], str)
        self.assertIn("(image attached)", tool["content"])


class ToolResultImagesOpenAiResponsesTest(_ToolImagesBase):
    """``provider="openai-responses"``: the capability gate is on for
    this dialect, so tool images ride to store and API view like the
    Anthropic path."""

    PROVIDER = "openai-responses"

    def test_images_are_persisted_and_sent_to_the_model(self):
        result, calls = self._run()
        self.assertEqual(result["reply"], "done")
        stored = self._stored_tool_message()
        self.assertEqual(stored["attachments"],
                         [{"name": "pic.png", "mime": "image/png",
                           "data": PNG_B64}])
        self.assertIn("(image attached)", stored["content"])
        # The in-memory API view carries the plain tool content plus
        # the attachments key; shared/responses_client.py translates
        # that into the content-array (input_image) output form at
        # send time.
        in_memory = self._api_view_tool_message(calls)
        self.assertIsInstance(in_memory["content"], str)
        self.assertIn("(image attached)", in_memory["content"])
        self.assertEqual(in_memory["attachments"],
                         [{"name": "pic.png", "mime": "image/png",
                           "data": PNG_B64}])


class ToolResultImagesOpenAiProviderTest(_ToolImagesBase):
    """An explicit non-Anthropic provider behaves like the default:
    images dropped from store and API view, with a debug log."""

    PROVIDER = "openai-compatible"

    def test_images_dropped_for_openai_compatible(self):
        with self.assertLogs("ralphman.chat_engine.turn",
                             level="DEBUG") as logs:
            _result, calls = self._run()
        self.assertDropLogged(logs)
        self.assertNotIn("attachments", self._stored_tool_message())
        self.assertIsInstance(self._api_view_tool_message(calls)["content"],
                              str)


if __name__ == "__main__":
    unittest.main()
