"""Request-shape tests for ``shared.responses_client``.

Cohesive split area from the responses-client test module: the wire
request the client builds — URL/method/headers, input translation,
max_output_tokens, temperature, tools/tool_choice, system messages,
the function-call tool loop, images, and reasoning_effort. Response
normalisation lives in ``responses_client_normalization.py``; retry
and model resolution in ``responses_client_transport.py``. Shared
fixtures come from ``responses_client_helpers.py``.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly
# (`python shared/tests/clients/test_responses_client.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import reasoning, responses_client
from shared.tests.clients.responses_client_helpers import (  # noqa: F401
    _CapturingChatMixin,
    _completed,
    _http_error,
    _ok_response,
)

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



if __name__ == "__main__":
    unittest.main()
