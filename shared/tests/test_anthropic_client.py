"""Tests for ``shared.anthropic_client``: message translation, response
normalisation, retry/backoff.

The transport (``urllib.request.urlopen``) is faked by patching
``shared.anthropic_client.urllib.request.urlopen``; ``time.sleep`` is
patched so the backoff does not actually wait. No real network is used
(the shared network guard is installed on top of that).
"""

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/test_anthropic_client.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import anthropic_client


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


def _http_error(code: int, detail: str = "boom"):
    return urllib.error.HTTPError(
        "http://fake/v1/messages", code, "err", {},
        io.BytesIO(detail.encode("utf-8"))
    )


def _text_response(text: str, usage: dict | None = None,
                   stop_reason: str = "end_turn"):
    payload = {
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
    }
    if usage is not None:
        payload["usage"] = usage
    return _ok_response(payload)


class _CapturingChatMixin:
    """Patch urlopen with a responder that records the request."""

    def setUp(self):
        self.sleep = mock.patch.object(
            anthropic_client.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.captured = {}

    def capture(self, responder):
        def fake_urlopen(request, timeout=None):
            self.captured["url"] = request.full_url
            self.captured["method"] = request.get_method()
            self.captured["headers"] = dict(request.headers)
            self.captured["body"] = json.loads(request.data.decode("utf-8"))
            return responder(request)
        return mock.patch.object(
            anthropic_client.urllib.request, "urlopen", side_effect=fake_urlopen)


class SystemExtractionTests(_CapturingChatMixin, unittest.TestCase):
    def test_system_message_becomes_top_level_system_field(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "system", "content": "be terse"},
                 {"role": "user", "content": "hello"}],
            )
        body = self.captured["body"]
        self.assertEqual(body["system"], "be terse")
        # No system role survives in the messages array.
        self.assertEqual([t["role"] for t in body["messages"]], ["user"])

    def test_multiple_system_messages_join(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "system", "content": "one"},
                 {"role": "system", "content": "two"},
                 {"role": "user", "content": "hello"}],
            )
        self.assertEqual(self.captured["body"]["system"], "one\n\ntwo")

    def test_no_system_message_omits_system_field(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertNotIn("system", self.captured["body"])


class RequestShapeTests(_CapturingChatMixin, unittest.TestCase):
    def test_url_method_and_headers(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake/v1", "sk-key", "claude-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertEqual(self.captured["url"], "http://fake/v1/messages")
        self.assertEqual(self.captured["method"], "POST")
        headers = {k.lower(): v for k, v in self.captured["headers"].items()}
        self.assertEqual(headers["x-api-key"], "sk-key")
        self.assertEqual(headers["anthropic-version"],
                         anthropic_client.ANTHROPIC_VERSION)
        # No Authorization header: the Messages API uses x-api-key.
        self.assertNotIn("authorization", headers)

    def test_max_tokens_always_present(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertEqual(self.captured["body"]["max_tokens"],
                         anthropic_client.DEFAULT_MAX_TOKENS)
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}], max_tokens=512,
            )
        self.assertEqual(self.captured["body"]["max_tokens"], 512)

    def test_string_content_becomes_text_block(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertEqual(self.captured["body"]["messages"],
                         [{"role": "user",
                           "content": [{"type": "text", "text": "hello"}]}])

    def test_tools_translated_to_flat_anthropic_shape(self):
        tools = [{"type": "function",
                  "function": {"name": "read_file",
                               "description": "read",
                               "parameters": {"type": "object",
                                              "properties": {}}}}]
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}], tools=tools,
            )
        body = self.captured["body"]
        self.assertEqual(body["tools"],
                         [{"name": "read_file", "description": "read",
                           "input_schema": {"type": "object",
                                            "properties": {}}}])
        self.assertEqual(body["tool_choice"], {"type": "auto"})

    def test_no_tools_omits_tools_and_tool_choice(self):
        with self.capture(lambda req: _text_response("hi")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertNotIn("tools", self.captured["body"])
        self.assertNotIn("tool_choice", self.captured["body"])


class ToolRoundTripTests(_CapturingChatMixin, unittest.TestCase):
    def test_assistant_tool_calls_become_tool_use_blocks(self):
        messages = [
            {"role": "user", "content": "read it"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": '{"path": "a.txt"}'}}]},
            {"role": "tool", "tool_call_id": "call_1",
             "content": "file contents"},
        ]
        with self.capture(lambda req: _text_response("done")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages)
        turns = self.captured["body"]["messages"]
        self.assertEqual([t["role"] for t in turns],
                         ["user", "assistant", "user"])
        self.assertEqual(turns[1]["content"],
                         [{"type": "tool_use", "id": "call_1",
                           "name": "read_file",
                           "input": {"path": "a.txt"}}])
        self.assertEqual(turns[2]["content"],
                         [{"type": "tool_result", "tool_use_id": "call_1",
                           "content": "file contents"}])

    def test_consecutive_tool_results_merge_into_one_user_turn(self):
        messages = [
            {"role": "assistant", "content": None,
             "tool_calls": [
                 {"id": "c1", "type": "function",
                  "function": {"name": "a", "arguments": "{}"}},
                 {"id": "c2", "type": "function",
                  "function": {"name": "b", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "r1"},
            {"role": "tool", "tool_call_id": "c2", "content": "r2"},
        ]
        with self.capture(lambda req: _text_response("done")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages)
        turns = self.captured["body"]["messages"]
        # The assistant turn carries both tool_use blocks; the two tool
        # results merge into a single user turn.
        self.assertEqual([t["role"] for t in turns], ["assistant", "user"])
        self.assertEqual([b["tool_use_id"] for b in turns[1]["content"]],
                         ["c1", "c2"])

    def test_dict_arguments_are_serialised_to_input_object(self):
        messages = [
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "a",
                                          "arguments": {"x": 1}}}]},
        ]
        with self.capture(lambda req: _text_response("done")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages)
        block = self.captured["body"]["messages"][0]["content"][0]
        self.assertEqual(block["input"], {"x": 1})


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
                "http://fake", "key", "claude-x", messages)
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
                "http://fake", "key", "claude-x", messages)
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
                "http://fake", "key", "claude-x", messages)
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
                "http://fake", "key", "claude-x", messages)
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
                "http://fake", "key", "claude-x", messages)
        block = self.captured["body"]["messages"][0]["content"][0]
        # Every image was skipped: the simple string form is kept.
        self.assertEqual(block["content"], "only text survives")


class ImagePassthroughTests(_CapturingChatMixin, unittest.TestCase):
    def test_image_url_part_becomes_base64_image_block(self):
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "what is this?"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,QUJD"}}]}]
        with self.capture(lambda req: _text_response("a cat")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages)
        self.assertEqual(self.captured["body"]["messages"][0]["content"],
                         [{"type": "text", "text": "what is this?"},
                          {"type": "image",
                           "source": {"type": "base64",
                                      "media_type": "image/png",
                                      "data": "QUJD"}}])

    def test_non_data_image_url_is_skipped(self):
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "look"},
            {"type": "image_url",
             "image_url": {"url": "https://example.com/x.png"}}]}]
        with self.capture(lambda req: _text_response("ok")):
            anthropic_client.chat(
                "http://fake", "key", "claude-x", messages)
        blocks = self.captured["body"]["messages"][0]["content"]
        self.assertEqual(blocks, [{"type": "text", "text": "look"}])


class ResponseNormalizationTests(_CapturingChatMixin, unittest.TestCase):
    def test_text_response_normalised(self):
        with self.capture(lambda req: _text_response(
                "hello there", stop_reason="end_turn")):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "hello there")
        self.assertIsNone(result["tool_calls"])
        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["stop_reason"], "end_turn")

    def test_tool_use_blocks_become_openai_tool_calls(self):
        payload = {
            "content": [
                {"type": "text", "text": "let me read"},
                {"type": "tool_use", "id": "tu_1", "name": "read_file",
                 "input": {"path": "a.txt"}},
            ],
            "stop_reason": "tool_use",
        }
        with self.capture(lambda req: _ok_response(payload)):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "let me read")
        self.assertEqual(result["tool_calls"],
                         [{"id": "tu_1", "type": "function",
                           "function": {"name": "read_file",
                                        "arguments": '{"path": "a.txt"}'}}])
        self.assertEqual(result["stop_reason"], "tool_use")

    def test_usage_mapped_to_openai_token_keys(self):
        with self.capture(lambda req: _text_response(
                "hi", usage={"input_tokens": 100, "output_tokens": 7})):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}])
        self.assertEqual(result["usage"],
                         {"prompt_tokens": 100, "completion_tokens": 7,
                          "total_tokens": 107})

    def test_usage_absent_yields_none(self):
        with self.capture(lambda req: _text_response("hi")):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hello"}])
        self.assertIsNone(result["usage"])

    def test_multiple_text_blocks_concatenate(self):
        payload = {"content": [{"type": "text", "text": "a"},
                               {"type": "text", "text": "b"}],
                   "stop_reason": "end_turn"}
        with self.capture(lambda req: _ok_response(payload)):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "ab")


class RetryTests(_CapturingChatMixin, unittest.TestCase):
    def test_retryable_http_code_then_success(self):
        responses = [_http_error(429), _text_response("ok")]
        with mock.patch.object(
                anthropic_client.urllib.request, "urlopen",
                side_effect=responses) as urlopen:
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "ok")
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(self.sleep.call_count, 1)
        self.assertEqual(self.sleep.call_args_list[0], mock.call(1))

    def test_all_retryable_codes_are_retried(self):
        for code in (429, 500, 502, 503, 504):
            with self.subTest(code=code):
                self.sleep.reset_mock()
                responses = [_http_error(code)] * 3 + [_text_response("ok")]
                with mock.patch.object(
                        anthropic_client.urllib.request, "urlopen",
                        side_effect=responses):
                    result = anthropic_client.chat(
                        "http://fake", "key", "claude-x",
                        [{"role": "user", "content": "hi"}])
                self.assertEqual(result["content"], "ok")

    def test_non_retryable_http_code_fails_immediately(self):
        with mock.patch.object(
                anthropic_client.urllib.request, "urlopen",
                side_effect=_http_error(404)) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                anthropic_client.chat(
                    "http://fake", "key", "claude-x",
                    [{"role": "user", "content": "hi"}])
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(self.sleep.call_count, 0)
        self.assertIn("HTTP 404", str(ctx.exception))

    def test_network_errors_exhaust_after_four_attempts(self):
        with mock.patch.object(
                anthropic_client.urllib.request, "urlopen",
                side_effect=ConnectionError("refused")) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                anthropic_client.chat(
                    "http://fake", "key", "claude-x",
                    [{"role": "user", "content": "hi"}])
        self.assertEqual(urlopen.call_count, 4)
        self.assertEqual(
            self.sleep.call_args_list,
            [mock.call(1), mock.call(2), mock.call(4)])
        self.assertIn("refused", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
