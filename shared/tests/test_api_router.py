"""Tests for ``shared.api_router``: provider dispatch and key resolution.

The resolver is thin, so the tests only verify routing decisions:
which client receives the call, which API key it gets, and how
``tools``/kwargs pass through. Both clients' ``chat`` are patched with
fakes (no HTTP, no network — the shared network guard is installed on
top of that).
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/test_api_router.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import api_router

MESSAGES = [{"role": "user", "content": "hi"}]


class _Recorder:
    """Records one call and returns a canned assistant message."""

    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return {"content": "ok", "tool_calls": []}


class ApiRouterDispatchTests(unittest.TestCase):
    def test_openai_compatible_routes_to_api_client(self):
        recorder = _Recorder()
        with mock.patch.object(api_router.api_client, "chat", recorder):
            api_router.chat("http://base/v1", "key", "model", MESSAGES,
                            provider="openai-compatible")
        self.assertEqual(len(recorder.calls), 1)
        args, kwargs = recorder.calls[0]
        self.assertEqual(args, ("http://base/v1", "key", "model", MESSAGES))
        # The openai-compatible client requires ``tools`` positionally:
        # the resolver must hand it ``[]`` when the caller passed none.
        self.assertEqual(kwargs.get("tools"), [])

    def test_anthropic_routes_to_anthropic_client(self):
        recorder = _Recorder()
        with mock.patch.object(api_router.anthropic_client, "chat", recorder), \
                mock.patch.object(api_router.anthropic_client,
                                  "api_key_from_env",
                                  return_value="env-anthropic-key"):
            api_router.chat("http://base/v1", "", "model", MESSAGES,
                            provider="anthropic")
        self.assertEqual(len(recorder.calls), 1)
        args, kwargs = recorder.calls[0]
        self.assertEqual(args, ("http://base/v1", "env-anthropic-key",
                                "model", MESSAGES))
        self.assertIsNone(kwargs.get("tools"))

    def test_anthropic_prefers_caller_key_over_env(self):
        recorder = _Recorder()
        with mock.patch.object(api_router.anthropic_client, "chat", recorder), \
                mock.patch.object(api_router.anthropic_client,
                                  "api_key_from_env",
                                  return_value="env-anthropic-key"):
            api_router.chat("http://base/v1", "caller-key", "model",
                            MESSAGES, provider="anthropic")
        args, _ = recorder.calls[0]
        self.assertEqual(args[1], "caller-key")

    def test_unknown_provider_falls_back_to_openai(self):
        openai_recorder = _Recorder()
        anthropic_recorder = _Recorder()
        with mock.patch.object(api_router.api_client, "chat",
                               openai_recorder), \
                mock.patch.object(api_router.anthropic_client, "chat",
                                  anthropic_recorder):
            api_router.chat("http://base/v1", "key", "model", MESSAGES,
                            provider="some-future-dialect")
        self.assertEqual(len(openai_recorder.calls), 1)
        self.assertEqual(len(anthropic_recorder.calls), 0)

    def test_missing_provider_falls_back_to_openai(self):
        openai_recorder = _Recorder()
        anthropic_recorder = _Recorder()
        with mock.patch.object(api_router.api_client, "chat",
                               openai_recorder), \
                mock.patch.object(api_router.anthropic_client, "chat",
                                  anthropic_recorder):
            api_router.chat("http://base/v1", "key", "model", MESSAGES)
        self.assertEqual(len(openai_recorder.calls), 1)
        self.assertEqual(len(anthropic_recorder.calls), 0)

    def test_kwargs_pass_through_to_selected_client(self):
        openai_recorder = _Recorder()
        anthropic_recorder = _Recorder()
        with mock.patch.object(api_router.api_client, "chat",
                               openai_recorder), \
                mock.patch.object(api_router.anthropic_client, "chat",
                                  anthropic_recorder):
            api_router.chat("http://base/v1", "key", "model", MESSAGES,
                            tools=[{"name": "t"}], max_tokens=99,
                            provider="anthropic")
            api_router.chat("http://base/v1", "key", "model", MESSAGES,
                            tools=[{"name": "t"}], max_tokens=99)
        _, anthropic_kwargs = anthropic_recorder.calls[0]
        _, openai_kwargs = openai_recorder.calls[0]
        for kwargs in (anthropic_kwargs, openai_kwargs):
            self.assertEqual(kwargs.get("tools"), [{"name": "t"}])
            self.assertEqual(kwargs.get("max_tokens"), 99)

    def test_return_shape_is_passed_through(self):
        with mock.patch.object(api_router.api_client, "chat",
                               return_value={"content": "reply",
                                             "tool_calls": []}):
            result = api_router.chat("http://base/v1", "key", "model",
                                     MESSAGES)
        self.assertEqual(result, {"content": "reply", "tool_calls": []})


if __name__ == "__main__":
    unittest.main()
