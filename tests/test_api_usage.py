"""``ralph.api.chat`` surfaces the response's ``usage`` object.

The v1 loop has its own vendored API client (``ralph/api.py``); it must
attach the response's ``usage`` to the returned message the same way
``shared/api_client.py`` does, so the ``assistant`` JSONL event (goal
66) records real token numbers and the Runs view can sum them per
iteration. ``urllib.request.urlopen`` is stubbed; no network.
"""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python tests/test_api_usage.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ralph.api
from tests.network_guard import setUpModule, tearDownModule  # noqa: F401


def fake_response(payload):
    """A context-manager stand-in for the urlopen response."""
    body = json.dumps(payload).encode("utf-8")

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return body

    return Response()


class ApiUsageTests(unittest.TestCase):
    def call_chat(self, payload):
        with mock.patch.object(ralph.api.urllib.request, "urlopen",
                               return_value=fake_response(payload)):
            return ralph.api.chat("http://example.invalid/v1", "key",
                                  "model", [])

    def test_usage_is_attached_to_the_message(self):
        message = self.call_chat({
            "choices": [{"message": {"role": "assistant",
                                     "content": "hi", "tool_calls": []}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                      "total_tokens": 120},
        })
        self.assertEqual(message["usage"],
                         {"prompt_tokens": 100, "completion_tokens": 20,
                          "total_tokens": 120})
        self.assertEqual(message["content"], "hi")

    def test_usage_is_none_when_the_response_omits_it(self):
        message = self.call_chat({
            "choices": [{"message": {"role": "assistant",
                                     "content": "hi", "tool_calls": []}}],
        })
        self.assertIsNone(message["usage"])


if __name__ == "__main__":
    unittest.main()