"""Retry/backoff and model-resolution tests for
``shared.responses_client``.

Cohesive split area from the responses-client test module: the
transport posture (retryable codes, backoff on the FakeClock seam,
attempt exhaustion) and the empty-model resolution via ``/v1/models``
with its cache.
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/clients/responses_client_transport.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import responses_client
from shared.testing import FakeClock
from shared.tests.clients.responses_client_helpers import (  # noqa: F401
    _CapturingChatMixin,
    _completed,
    _http_error,
    _ok_response,
)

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


if __name__ == "__main__":
    unittest.main()
