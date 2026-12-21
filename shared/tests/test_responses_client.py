"""Tests for ``shared.responses_client``: message translation, response
normalisation, retry/backoff, model resolution.

The transport (``urllib.request.urlopen``) is faked by patching
``shared.responses_client.urllib.request.urlopen``, and the retry
backoff is driven by an injected ``FakeClock`` (the client's ``clock=``
seam) so no backoff actually waits and no global ``time.sleep`` patch
is needed. No real network is used (the shared network guard is
installed on top of that).
"""

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/test_responses_client.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import reasoning, responses_client
from shared.testing import FakeClock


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
        "http://fake/v1/responses", code, "err", {},
        io.BytesIO(detail.encode("utf-8"))
    )


def _completed(text: str, usage: dict | None = None):
    payload = {
        "status": "completed",
        "output": [{"type": "message",
                    "content": [{"type": "text", "text": text}]}],
    }
    if usage is not None:
        payload["usage"] = usage
    return _ok_response(payload)


class _CapturingChatMixin:
    """Patch urlopen with a responder that records the request.

    Every ``chat`` call in these tests must pass ``clock=self.clock``
    so the retry backoff lands on a per-test ``FakeClock`` instead of
    the process-wide ``time.sleep`` (a global patch would also record
    sleeps from unrelated live threads).
    """

    def setUp(self):
        self.clock = FakeClock()
        self.captured = {}
        responses_client.clear_model_cache()

    def capture(self, responder):
        def fake_urlopen(request, timeout=None):
            self.captured["url"] = request.full_url
            self.captured["method"] = request.get_method()
            self.captured["headers"] = dict(request.headers)
            self.captured["body"] = json.loads(request.data.decode("utf-8"))
            return responder(request)
        return mock.patch.object(
            responses_client.urllib.request, "urlopen",
            side_effect=fake_urlopen)


class RequestShapeTests(_CapturingChatMixin, unittest.TestCase):
    def test_url_method_and_headers(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertEqual(self.captured["url"], "http://fake/v1/responses")
        self.assertEqual(self.captured["method"], "POST")
        headers = {k.lower(): v for k, v in self.captured["headers"].items()}
        self.assertEqual(headers["authorization"], "Bearer key")
        self.assertEqual(headers["content-type"], "application/json")

    def test_string_content_becomes_text_part(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
            )
        body = self.captured["body"]
        self.assertEqual(body["input"],
                         [{"role": "user",
                           "content": [{"type": "text", "text": "hello"}]}])

    def test_max_tokens_maps_to_max_output_tokens(self):
        # The wire ignores a max_tokens field; the contract key must
        # land on max_output_tokens.
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}], max_tokens=512,
            )
        body = self.captured["body"]
        self.assertEqual(body["max_output_tokens"], 512)
        self.assertNotIn("max_tokens", body)
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertEqual(
            self.captured["body"]["max_output_tokens"],
            responses_client.DEFAULT_MAX_TOKENS)

    def test_temperature_omitted_by_default_and_sent_verbatim_when_given(
            self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
            )
        # Unset: the field is absent from the payload (the model's own
        # default sampling applies).
        self.assertNotIn("temperature", self.captured["body"])
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}], temperature=0,
            )
        # A supplied 0 reaches the wire verbatim — the guard is an
        # omission rule, not a falsiness check.
        self.assertEqual(self.captured["body"]["temperature"], 0)

    def test_tools_translated_to_flat_wire_form(self):
        tools = [{"type": "function",
                  "function": {"name": "read_file",
                               "description": "read",
                               "short_description": "internal only",
                               "parameters": {"type": "object",
                                              "properties": {}}}}]
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}], tools=tools,
            )
        body = self.captured["body"]
        # Flat form: the nested {"function": {...}} shape is rejected
        # by the wire; internal-only keys are stripped.
        self.assertEqual(body["tools"],
                         [{"type": "function", "name": "read_file",
                           "description": "read",
                           "parameters": {"type": "object",
                                          "properties": {}}}])
        self.assertEqual(body["tool_choice"], "auto")

    def test_tool_choice_passes_through_as_string_or_object(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
                tool_choice="required",
            )
        self.assertEqual(self.captured["body"]["tool_choice"], "required")
        named = {"type": "function", "name": "read_file"}
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}], tool_choice=named,
            )
        self.assertEqual(self.captured["body"]["tool_choice"], named)

    def test_no_tools_omits_tools_field(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertNotIn("tools", self.captured["body"])


class SystemMessageTests(_CapturingChatMixin, unittest.TestCase):
    def test_system_message_becomes_instructions_field(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "system", "content": "be terse"},
                 {"role": "user", "content": "hello"}],
            )
        body = self.captured["body"]
        self.assertEqual(body["instructions"], "be terse")
        # No system role survives in the input items.
        self.assertEqual([item.get("role") for item in body["input"]],
                         ["user"])

    def test_multiple_system_messages_join(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "system", "content": "one"},
                 {"role": "system", "content": "two"},
                 {"role": "user", "content": "hello"}],
            )
        self.assertEqual(self.captured["body"]["instructions"],
                         "one\n\ntwo")

    def test_no_system_message_omits_instructions_field(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
            )
        self.assertNotIn("instructions", self.captured["body"])


class ToolLoopTests(_CapturingChatMixin, unittest.TestCase):
    def test_assistant_tool_calls_become_function_call_items(self):
        messages = [
            {"role": "user", "content": "read it"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": '{"path": "a.txt"}'}}]},
            {"role": "tool", "tool_call_id": "call_1",
             "content": "file contents"},
        ]
        with self.capture(lambda req: _completed("done")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        items = self.captured["body"]["input"]
        self.assertEqual(items[1], {
            "type": "function_call", "call_id": "call_1",
            "name": "read_file", "arguments": '{"path": "a.txt"}'})
        self.assertEqual(items[2], {
            "type": "function_call_output", "call_id": "call_1",
            "output": "file contents"})

    def test_dict_arguments_are_serialised_to_a_json_string(self):
        messages = [
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "a",
                                          "arguments": {"x": 1}}}]},
        ]
        with self.capture(lambda req: _completed("done")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        self.assertEqual(
            self.captured["body"]["input"][0]["arguments"], '{"x": 1}')

    def test_function_call_output_items_become_openai_tool_calls(self):
        payload = {
            "status": "completed",
            "output": [
                {"type": "reasoning",
                 "summary": [], "content": "hidden thinking"},
                {"type": "function_call", "id": "fc_1",
                 "call_id": "call_1", "name": "read_file",
                 "arguments": '{"path": "a.txt"}'},
            ],
        }
        with self.capture(lambda req: _ok_response(payload)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "")
        self.assertEqual(result["tool_calls"],
                         [{"id": "call_1", "type": "function",
                           "function": {"name": "read_file",
                                        "arguments": '{"path": "a.txt"}'}}])
        # The reasoning item's content is NOT surfaced into content.
        self.assertNotIn("hidden thinking", result["content"])


class ImageTests(_CapturingChatMixin, unittest.TestCase):
    def test_user_image_url_data_url_becomes_input_image_part(self):
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "what is this?"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,QUJD"}}]}]
        with self.capture(lambda req: _completed("a cat")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        self.assertEqual(self.captured["body"]["input"][0]["content"],
                         [{"type": "text", "text": "what is this?"},
                          {"type": "input_image",
                           "image_url": "data:image/png;base64,QUJD"}])

    def test_non_data_image_url_is_skipped(self):
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "look"},
            {"type": "image_url",
             "image_url": {"url": "https://example.com/x.png"}}]}]
        with self.capture(lambda req: _completed("ok")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        self.assertEqual(self.captured["body"]["input"][0]["content"],
                         [{"type": "text", "text": "look"}])

    def test_tool_result_image_uses_content_array_output(self):
        # The wire requires the array form: a plain string output
        # containing a data URL is NOT parsed as an image.
        messages = [{"role": "tool", "tool_call_id": "c1",
                     "content": [
                         {"type": "text", "text": "here is the chart"},
                         {"type": "image_url",
                          "image_url": {"url":
                              "data:image/png;base64,QUJD"}}]}]
        with self.capture(lambda req: _completed("thanks")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        self.assertEqual(self.captured["body"]["input"][0],
                         {"type": "function_call_output",
                          "call_id": "c1",
                          "output": [
                              {"type": "text", "text": "here is the chart"},
                              {"type": "input_image",
                               "image_url": "data:image/png;base64,QUJD"}]})

    def test_attachments_become_data_url_image_parts(self):
        messages = [{"role": "tool", "tool_call_id": "c1",
                     "content": "see",
                     "attachments": [{"name": "x.png", "mime": "image/png",
                                      "data": "QUJD"}]}]
        with self.capture(lambda req: _completed("thanks")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        item = self.captured["body"]["input"][0]
        self.assertEqual(item["output"], [
            {"type": "text", "text": "see"},
            {"type": "input_image",
             "image_url": "data:image/png;base64,QUJD"}])

    def test_text_only_tool_result_stays_a_string(self):
        messages = [{"role": "tool", "tool_call_id": "c1",
                     "content": "plain result"}]
        with self.capture(lambda req: _completed("thanks")):
            responses_client.chat(
                "http://fake", "key", "model-x", messages)
        self.assertEqual(self.captured["body"]["input"][0]["output"],
                         "plain result")


class ReasoningEffortTests(_CapturingChatMixin, unittest.TestCase):
    def test_unset_sends_no_reasoning_field(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}])
        self.assertNotIn("reasoning", self.captured["body"])

    def test_every_level_maps_through_the_shared_module(self):
        for level in reasoning.REASONING_EFFORTS:
            with self.subTest(level=level):
                with self.capture(lambda req: _completed("hi")):
                    responses_client.chat(
                        "http://fake", "key", "model-x",
                        [{"role": "user", "content": "hello"}],
                        reasoning_effort=level)
                self.assertEqual(
                    self.captured["body"]["reasoning"],
                    {"effort": level})

    def test_unknown_effort_raises(self):
        with self.capture(lambda req: _completed("hi")):
            with self.assertRaises(
                    reasoning.UnknownReasoningEffortError):
                responses_client.chat(
                    "http://fake", "key", "model-x",
                    [{"role": "user", "content": "hello"}],
                    reasoning_effort="ultra")

    def test_temperature_dropped_when_reasoning_enabled(self):
        # The mapping module's decision: reasoning on the wire means
        # the temperature field is omitted, even when supplied.
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}],
                reasoning_effort="high", temperature=0)
        self.assertNotIn("temperature", self.captured["body"])
        self.assertEqual(self.captured["body"]["reasoning"],
                         {"effort": "high"})


class ResponseNormalizationTests(_CapturingChatMixin, unittest.TestCase):
    def test_text_response_normalised(self):
        with self.capture(lambda req: _completed("hello there")):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "hello there")
        self.assertIsNone(result["tool_calls"])
        self.assertEqual(result["role"], "assistant")
        # status "completed" derives finish_reason "stop"; the raw
        # status is carried as the dialect-native key.
        self.assertEqual(result["finish_reason"], "stop")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["stop_reason"], "completed")

    def test_incomplete_max_output_tokens_derives_length(self):
        payload = {"status": "incomplete",
                   "incomplete_details": {"reason": "max_output_tokens"},
                   "output": [{"type": "message",
                               "content": [{"type": "text", "text": "par"}]}]}
        with self.capture(lambda req: _ok_response(payload)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["finish_reason"], "length")
        self.assertEqual(result["status"], "incomplete")

    def test_incomplete_other_reason_yields_none(self):
        payload = {"status": "incomplete",
                   "incomplete_details": {"reason": "filtered"},
                   "output": []}
        with self.capture(lambda req: _ok_response(payload)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}])
        self.assertIsNone(result["finish_reason"])

    def test_usage_mapped_to_openai_token_keys(self):
        usage = {"input_tokens": 100, "output_tokens": 7,
                 "total_tokens": 107}
        with self.capture(lambda req: _completed("hi", usage=usage)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}])
        self.assertEqual(result["usage"],
                         {"prompt_tokens": 100, "completion_tokens": 7,
                          "total_tokens": 107,
                          "prompt_tokens_details": {"cached_tokens": 0},
                          "completion_tokens_details": {"reasoning_tokens":
                                                        None}})

    def test_usage_cached_tokens_sum_into_prompt_tokens(self):
        usage = {"input_tokens": 25,
                 "input_tokens_details": {"cached_tokens": 55},
                 "output_tokens": 7}
        with self.capture(lambda req: _completed("hi", usage=usage)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}])
        self.assertEqual(result["usage"]["prompt_tokens"], 80)
        self.assertEqual(
            result["usage"]["prompt_tokens_details"],
            {"cached_tokens": 55})
        # total_tokens keeps the wire's accounting.
        self.assertEqual(result["usage"]["total_tokens"], 87)

    def test_usage_reasoning_tokens_stay_visible(self):
        usage = {"input_tokens": 10, "output_tokens": 40,
                 "output_tokens_details": {"reasoning_tokens": 30}}
        with self.capture(lambda req: _completed("hi", usage=usage)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}])
        # output_tokens already includes the reasoning tokens:
        # completion_tokens is output_tokens verbatim.
        self.assertEqual(result["usage"]["completion_tokens"], 40)
        self.assertEqual(
            result["usage"]["completion_tokens_details"],
            {"reasoning_tokens": 30})

    def test_usage_none_yields_none(self):
        payload = {"status": "completed", "usage": None, "output": []}
        with self.capture(lambda req: _ok_response(payload)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}])
        self.assertIsNone(result["usage"])

    def test_usage_absent_yields_none(self):
        with self.capture(lambda req: _completed("hi")):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hello"}])
        self.assertIsNone(result["usage"])

    def test_multiple_text_parts_concatenate(self):
        payload = {"status": "completed",
                   "output": [{"type": "message", "content": [
                       {"type": "text", "text": "a"},
                       {"type": "text", "text": "b"}]}]}
        with self.capture(lambda req: _ok_response(payload)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "ab")

    def test_reasoning_items_are_not_surfaced(self):
        payload = {"status": "completed", "output": [
            {"type": "reasoning", "content": "secret chain"},
            {"type": "message",
             "content": [{"type": "text", "text": "visible"}]}]}
        with self.capture(lambda req: _ok_response(payload)):
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["content"], "visible")


class RetryTests(_CapturingChatMixin, unittest.TestCase):
    def test_retryable_http_code_then_success(self):
        responses = [_http_error(429), _completed("ok")]
        with mock.patch.object(
                responses_client.urllib.request, "urlopen",
                side_effect=responses) as urlopen:
            result = responses_client.chat(
                "http://fake", "key", "model-x",
                [{"role": "user", "content": "hi"}], clock=self.clock)
        self.assertEqual(result["content"], "ok")
        self.assertEqual(urlopen.call_count, 2)
        # One backoff sleep of 1s after the first failure.
        self.assertEqual(self.clock.sleeps, [1])

    def test_all_retryable_codes_are_retried(self):
        for code in (429, 500, 502, 503, 504):
            with self.subTest(code=code):
                self.clock = FakeClock()
                responses = [_http_error(code)] * 3 + [_completed("ok")]
                with mock.patch.object(
                        responses_client.urllib.request, "urlopen",
                        side_effect=responses):
                    result = responses_client.chat(
                        "http://fake", "key", "model-x",
                        [{"role": "user", "content": "hi"}],
                        clock=self.clock)
                self.assertEqual(result["content"], "ok")

    def test_non_retryable_http_code_fails_immediately(self):
        with mock.patch.object(
                responses_client.urllib.request, "urlopen",
                side_effect=_http_error(404)) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                responses_client.chat(
                    "http://fake", "key", "model-x",
                    [{"role": "user", "content": "hi"}], clock=self.clock)
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(self.clock.sleeps, [])
        self.assertIn("HTTP 404", str(ctx.exception))

    def test_network_errors_exhaust_after_four_attempts(self):
        with mock.patch.object(
                responses_client.urllib.request, "urlopen",
                side_effect=ConnectionError("refused")) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                responses_client.chat(
                    "http://fake", "key", "model-x",
                    [{"role": "user", "content": "hi"}], clock=self.clock)
        self.assertEqual(urlopen.call_count, 4)
        # Backoff sleeps: 1, 2, 4 seconds between the four attempts.
        self.assertEqual(self.clock.sleeps, [1, 2, 4])
        self.assertIn("refused", str(ctx.exception))


class ModelResolutionTests(_CapturingChatMixin, unittest.TestCase):
    def test_empty_model_resolves_via_v1_models_and_caches(self):
        responses = [_ok_response({"data": [{"id": "first-model"}]}),
                     _completed("hi"), _completed("hi")]
        with mock.patch.object(
                responses_client.urllib.request, "urlopen",
                side_effect=responses) as urlopen:
            responses_client.chat(
                "http://fake", "key", "",
                [{"role": "user", "content": "hello"}], clock=self.clock)
            # A second call must not re-query /v1/models.
            result2 = responses_client.chat(
                "http://fake", "key", "",
                [{"role": "user", "content": "hello"}], clock=self.clock)
        self.assertEqual(result2["content"], "hi")
        urls = [call.args[0].full_url for call in urlopen.call_args_list]
        self.assertEqual(urls, ["http://fake/v1/models",
                                "http://fake/v1/responses",
                                "http://fake/v1/responses"])

    def test_no_models_available_raises(self):
        with mock.patch.object(
                responses_client.urllib.request, "urlopen",
                return_value=_ok_response({"data": []})):
            with self.assertRaises(responses_client.ModelResolutionError):
                responses_client.resolve_model("http://fake", "key", "")

    def test_requested_model_wins_over_resolution(self):
        with self.capture(lambda req: _completed("hi")):
            responses_client.chat(
                "http://fake", "key", "explicit-model",
                [{"role": "user", "content": "hello"}], clock=self.clock)
        self.assertEqual(self.captured["body"]["model"], "explicit-model")
        self.assertEqual(self.captured["url"], "http://fake/v1/responses")


if __name__ == "__main__":
    unittest.main()
