"""Response-normalisation tests for ``shared.responses_client``.

Cohesive split area from the responses-client test module: how a
Responses API response envelope becomes the shared contract's
normalised dict — text concatenation, status/incomplete_details ->
``finish_reason``, usage-key mapping, and the decision not to surface
reasoning items into content.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly
# (`python shared/tests/clients/responses_client_normalization.py`) as well as
# via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import responses_client
from shared.tests.clients.responses_client_helpers import (  # noqa: F401
    _CapturingChatMixin,
    _completed,
    _ok_response,
)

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


if __name__ == "__main__":
    unittest.main()
