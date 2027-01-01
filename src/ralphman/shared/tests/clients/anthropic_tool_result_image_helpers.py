"""Test helpers for ``shared.anthropic_client``'s tool-result image
translation: the shared fake transport and the image-bearing
``tool_result`` scenario tests.

Extracted from ``test_anthropic_client.py`` to keep that module
focused on translation, normalisation, and retry; the scenario class
lives here and the main module imports it (the runner discovers this
module too, so its tests run as-is).
"""

import io
import json
import unittest

from ralphman.shared import anthropic_client


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


def _text_response(text: str):
    return _ok_response({"content": [{"type": "text", "text": text}],
                         "stop_reason": "end_turn"})


class _CapturingChatMixin:
    """Patch urlopen on the client module; capture the request body.

    ``self.clock`` is a per-test ``FakeClock``; ``chat`` calls here
    must pass ``clock=self.clock`` so the retry backoff never falls
    back to the process-wide ``time.sleep``.
    """

    def setUp(self):
        from unittest import mock
        from ralphman.shared.testing import FakeClock
        self.captured = {}
        self.clock = FakeClock()

    def capture(self, responder):
        from unittest import mock

        def fake_urlopen(request, timeout=None):
            self.captured["url"] = request.full_url
            self.captured["method"] = request.get_method()
            self.captured["headers"] = dict(request.headers)
            self.captured["body"] = json.loads(request.data.decode("utf-8"))
            return responder(request)

        return mock.patch.object(
            anthropic_client.urllib.request, "urlopen",
            side_effect=fake_urlopen)


class ToolResultImageTests(_CapturingChatMixin, unittest.TestCase):
    """A tool message carrying ``attachments`` becomes the block-array
    ``tool_result`` content the Messages API supports for images."""

    IMAGE = {"name": "pic.png", "mime": "image/png", "data": "QUJD"}

    def test_text_plus_image_blocks(self):
        messages = [
            {"role": "user", "content": "look"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_image",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1",
             "content": "image attached",
             "attachments": [self.IMAGE]},
        ]
        with self.capture(lambda req: _text_response("a cat")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        turns = self.captured["body"]["messages"]
        self.assertEqual(turns[2]["content"], [
            {"type": "tool_result", "tool_use_id": "c1",
             "content": [
                 {"type": "text", "text": "image attached"},
                 {"type": "image",
                  "source": {"type": "base64",
                             "media_type": "image/png",
                             "data": "QUJD"}},
             ]}])

    def test_empty_content_omits_the_text_block(self):
        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": "", "attachments": [self.IMAGE]},
        ]
        with self.capture(lambda req: _text_response("ok")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        block = self.captured["body"]["messages"][0]["content"][0]
        self.assertEqual(block["content"], [
            {"type": "image",
             "source": {"type": "base64",
                        "media_type": "image/png",
                        "data": "QUJD"}},
        ])

    def test_multiple_attachments_keep_order(self):
        attachments = [self.IMAGE,
                       {"name": "b.jpg", "mime": "image/jpeg",
                        "data": "RFVG"}]
        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": "two", "attachments": attachments},
        ]
        with self.capture(lambda req: _text_response("ok")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        blocks = self.captured["body"]["messages"][0]["content"][0]["content"]
        self.assertEqual([b["type"] for b in blocks],
                         ["text", "image", "image"])
        self.assertEqual(blocks[1]["source"]["data"], "QUJD")
        self.assertEqual(blocks[2]["source"]["data"], "RFVG")

    def test_no_attachments_stays_a_plain_string(self):
        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": "file contents"},
        ]
        with self.capture(lambda req: _text_response("done")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        block = self.captured["body"]["messages"][0]["content"][0]
        self.assertEqual(block["content"], "file contents")

    def test_attachment_without_data_is_skipped(self):
        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": "only text survives",
             "attachments": [{"name": "x.png",
                              "mime": "image/png",
                              "data": ""}]},
        ]
        with self.capture(lambda req: _text_response("ok")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        block = self.captured["body"]["messages"][0]["content"][0]
        # Every image was skipped: the simple string form is kept.
        self.assertEqual(block["content"], "only text survives")

    def test_content_array_with_image_url_parts_translates(self):
        # The chat resume view rebuilds a stored tool message into the
        # OpenAI-shaped multimodal array; the array must translate to
        # the block-array form like the attachments key does.
        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": [
                 {"type": "text", "text": "image attached"},
                 {"type": "image_url",
                  "image_url": {"url": "data:image/png;base64,QUJD"}},
             ]},
        ]
        with self.capture(lambda req: _text_response("ok")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        block = self.captured["body"]["messages"][0]["content"][0]
        self.assertEqual(block["content"], [
            {"type": "text", "text": "image attached"},
            {"type": "image",
             "source": {"type": "base64",
                        "media_type": "image/png",
                        "data": "QUJD"}},
        ])

    def test_text_only_content_array_stays_an_array(self):
        # An array of text-only parts (no images) is not the image
        # path: the parts pass through unchanged, untouched by the
        # tool-result translation.
        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": [{"type": "text", "text": "file contents"}]},
        ]
        with self.capture(lambda req: _text_response("done")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages,
                clock=self.clock)
        block = self.captured["body"]["messages"][0]["content"][0]
        self.assertEqual(block["content"],
                         [{"type": "text", "text": "file contents"}])
