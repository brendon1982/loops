"""Usage-surfacing tests for ``shared.api_client`` (extracted from
``test_api_client.py`` by area: the retry/resolution/chat-transport
tests stay there; the usage-dict mapping lives here).

The OpenAI-compatible path must never recompute usage: ``prompt_tokens``
already includes cached tokens and the whole ``usage`` dict is attached
verbatim (or ``None`` when the response omits it).
"""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python shared/tests/clients/test_api_client_usage.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import api_client


class _FakeResponse:
    """Minimal stand-in for the urlopen context manager."""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")
        self._stream = None

    def __enter__(self):
        import io
        self._stream = io.BytesIO(self._body)
        return self._stream

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(payload)


class UsageMappingTests(unittest.TestCase):

    def test_usage_captured_when_response_includes_it(self):
        """The raw ``usage`` dict is attached to the returned message."""
        usage = {"prompt_tokens": 1200, "completion_tokens": 34,
                 "total_tokens": 1234}
        message = {"role": "assistant", "content": "hi"}

        def fake_urlopen(request, timeout=None):
            return _ok_response({"choices": [{"message": message}],
                                 "usage": usage})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = api_client.chat("http://fake/v1", "key", "model-x",
                                     [{"role": "user", "content": "hello"}],
                                     [])

        # The raw dict is attached verbatim: every key survives.
        self.assertEqual(result["usage"], usage)
        self.assertEqual(set(result["usage"]), set(usage))
        # The message fields are untouched.
        self.assertEqual(result["content"], "hi")
        self.assertEqual(result["role"], "assistant")

    def test_usage_with_cached_breakdown_passes_through_verbatim(self):
        """The OpenAI-compatible path never recomputes usage.

        OpenAI-compatible endpoints already report ``prompt_tokens``
        inclusive of cached tokens and carry the breakdown as
        ``prompt_tokens_details.cached_tokens``; the client must pass
        the whole dict through untouched (no Anthropic-style summing).
        """
        usage = {"prompt_tokens": 80, "completion_tokens": 7,
                 "total_tokens": 87,
                 "prompt_tokens_details": {"cached_tokens": 55}}
        message = {"role": "assistant", "content": "hi"}

        def fake_urlopen(request, timeout=None):
            return _ok_response({"choices": [{"message": message}],
                                 "usage": usage})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = api_client.chat("http://fake/v1", "key", "model-x",
                                     [{"role": "user", "content": "hello"}],
                                     [])

        self.assertEqual(result["usage"], usage)
        self.assertEqual(result["usage"]["prompt_tokens"], 80)
        self.assertEqual(
            result["usage"]["prompt_tokens_details"]["cached_tokens"], 55)

    def test_usage_absent_yields_none_and_message_unchanged(self):
        """A response without ``usage`` yields ``usage=None``; the message
        itself is unchanged."""
        message = {"role": "assistant", "content": "hi",
                   "tool_calls": [{"id": "c1", "type": "function",
                                   "function": {"name": "read_file",
                                                "arguments": "{}"}}]}

        def fake_urlopen(request, timeout=None):
            return _ok_response({"choices": [{"message": message}]})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = api_client.chat("http://fake/v1", "key", "model-x",
                                     [{"role": "user", "content": "hello"}],
                                     [])

        self.assertIsNone(result["usage"])
        self.assertEqual(result["role"], "assistant")
        self.assertEqual(result["content"], "hi")
        self.assertEqual(result["tool_calls"], message["tool_calls"])


if __name__ == "__main__":
    unittest.main()
