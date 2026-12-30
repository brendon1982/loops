"""Tests for ``shared.anthropic_client``: tool-spec translation, model
resolution, and API key resolution.

The transport (``urllib.request.urlopen``) is faked by patching
``shared.anthropic_client.urllib.request.urlopen``, and any retry
backoff is driven by an injected ``FakeClock`` (the client's ``clock=``
seam) so no backoff actually waits. No real network is used (the shared
network guard is installed on top of that).
"""

import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/clients/test_anthropic_resolution.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import anthropic_client, api_client
from tools.feature_board.board_search import TOOL_SPEC_SEARCH
from tools.core.api_spec import api_spec
from tools.file_tools.read_file import TOOL_SPEC as READ_FILE_SPEC


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


def _text_response(text: str = "hi"):
    return _ok_response({"content": [{"type": "text", "text": text}],
                         "stop_reason": "end_turn"})


class _CapturingChatMixin:
    """Patch urlopen with a responder that records the request.

    ``self.clock`` is a per-test ``FakeClock``; ``chat`` calls here
    must pass ``clock=self.clock`` so the retry backoff never falls
    back to the process-wide ``time.sleep``.
    """

    def setUp(self):
        from shared.testing import FakeClock
        self.clock = FakeClock()
        self.captured = []

    def capture(self, responder):
        def fake_urlopen(request, timeout=None):
            # GET requests carry no body; record method/URL/body instead.
            self.captured.append({
                "method": request.get_method(),
                "url": request.full_url,
                "body": (json.loads(request.data.decode("utf-8"))
                         if request.data is not None else None),
            })
            return responder(request)
        return mock.patch.object(
            anthropic_client.urllib.request, "urlopen",
            side_effect=fake_urlopen)


class ToolSpecTranslationTests(_CapturingChatMixin, unittest.TestCase):
    """Core and board tool specs round-trip through the translation."""

    def _chat_with_tools(self, tools):
        with self.capture(lambda req: _text_response()):
            anthropic_client.chat(
                "http://fake/v1", "key", "claude-x",
                [{"role": "user", "content": "hello"}], tools=tools,
                clock=self.clock,
            )
        return self.captured[0]["body"]

    def test_core_tool_spec_translated(self):
        body = self._chat_with_tools([api_spec(READ_FILE_SPEC)])
        self.assertEqual(len(body["tools"]), 1)
        tool = body["tools"][0]
        self.assertEqual(tool["name"], "read_file")
        self.assertIn("Read a text file", tool["description"])
        self.assertEqual(tool["input_schema"]["type"], "object")
        self.assertIn("path", tool["input_schema"]["properties"])
        # Internal-only spec keys never leak into the API payload.
        self.assertNotIn("short_description", tool)
        self.assertNotIn("nudge_section", tool)
        self.assertNotIn("type", tool)

    def test_board_tool_spec_round_trip(self):
        body = self._chat_with_tools([api_spec(TOOL_SPEC_SEARCH)])
        tool = body["tools"][0]
        self.assertEqual(tool["name"], "board_search")
        self.assertIn("Full-text search", tool["description"])
        schema = tool["input_schema"]
        self.assertEqual(schema["type"], "object")
        self.assertIn("query", schema["properties"])
        self.assertEqual(schema["required"], ["query"])
        # The parameters schema survives verbatim as input_schema.
        self.assertEqual(schema, TOOL_SPEC_SEARCH["function"]["parameters"])

    def test_spec_without_parameters_gets_empty_object_schema(self):
        tools = [{"type": "function",
                  "function": {"name": "no_params"}}]
        body = self._chat_with_tools(tools)
        self.assertEqual(body["tools"][0]["input_schema"],
                         {"type": "object", "properties": {}})


class ModelResolutionTests(_CapturingChatMixin, unittest.TestCase):
    """Empty model resolves via the Anthropic models-list endpoint."""

    def setUp(self):
        super().setUp()
        anthropic_client.clear_model_cache()
        self.addCleanup(anthropic_client.clear_model_cache)

    def test_empty_model_resolves_first_from_data(self):
        def responder(req):
            return _ok_response(
                {"data": [{"id": "claude-first", "display_name": "First"},
                          {"id": "claude-second"}],
                 "has_more": False})
        with self.capture(responder):
            anthropic_client.chat(
                "http://fake/v1", "key", "",
                [{"role": "user", "content": "hello"}],
                clock=self.clock,
            )
        # First call: the models-list GET; second: the messages POST.
        self.assertEqual(self.captured[0]["method"], "GET")
        self.assertTrue(self.captured[0]["url"].endswith("/models"))
        self.assertEqual(self.captured[1]["body"]["model"], "claude-first")

    def test_configured_model_never_calls_models_endpoint(self):
        with self.capture(lambda req: _text_response()):
            anthropic_client.chat(
                "http://fake/v1", "key", "claude-configured",
                [{"role": "user", "content": "hello"}],
                clock=self.clock,
            )
        self.assertEqual(len(self.captured), 1)
        self.assertTrue(self.captured[0]["url"].endswith("/messages"))
        self.assertEqual(self.captured[0]["body"]["model"],
                         "claude-configured")

    def test_cache_hits_models_endpoint_once(self):
        calls = []

        def responder(req):
            calls.append(req)
            if req.get_method() == "GET":
                return _ok_response({"data": [{"id": "claude-cached"}]})
            return _text_response()

        with self.capture(responder):
            for _ in range(3):
                anthropic_client.chat(
                    "http://fake/v1", "key", "",
                    [{"role": "user", "content": "hello"}],
                    clock=self.clock,
                )
        gets = [r for r in calls if r.get_method() == "GET"]
        self.assertEqual(len(gets), 1)
        self.assertEqual(len(calls), 4)  # 1 models + 3 messages

    def test_cache_is_per_base_url(self):
        def responder(req):
            if req.get_method() == "GET":
                return _ok_response({"data": [{"id": "model-for-" +
                                               req.host}]})
            return _text_response()

        with self.capture(responder):
            anthropic_client.chat(
                "http://one", "key", "",
                [{"role": "user", "content": "hi"}], clock=self.clock)
            anthropic_client.chat(
                "http://two", "key", "",
                [{"role": "user", "content": "hi"}], clock=self.clock)
        gets = [r for r in self.captured if r["method"] == "GET"]
        self.assertEqual(len(gets), 2)
        bodies = [r["body"] for r in self.captured if r["method"] == "POST"]
        self.assertEqual([b["model"] for b in bodies],
                         ["model-for-one", "model-for-two"])

    def test_clear_model_cache_forces_refetch(self):
        def responder(req):
            if req.get_method() == "GET":
                return _ok_response({"data": [{"id": "claude-x"}]})
            return _text_response()

        with self.capture(responder):
            anthropic_client.chat(
                "http://fake/v1", "key", "",
                [{"role": "user", "content": "hi"}], clock=self.clock)
            anthropic_client.clear_model_cache()
            anthropic_client.chat(
                "http://fake/v1", "key", "",
                [{"role": "user", "content": "hi"}], clock=self.clock)
        gets = [r for r in self.captured if r["method"] == "GET"]
        self.assertEqual(len(gets), 2)

    def test_no_models_raises_model_resolution_error(self):
        with self.capture(lambda req: _ok_response({"data": []})):
            with self.assertRaises(anthropic_client.ModelResolutionError):
                anthropic_client.chat(
                    "http://fake/v1", "key", "",
                    [{"role": "user", "content": "hello"}],
                    clock=self.clock,
                )

    def test_resolve_model_returns_requested_without_call(self):
        self.assertEqual(
            anthropic_client.resolve_model("http://fake/v1", "key", "m1"),
            "m1")

    def test_clear_model_cache_clears_only_this_clients_cache(self):
        """The shared model-cache wrapper keeps per-client caches.

        ``anthropic_client.clear_model_cache()`` drops this client's
        resolved-model cache but must not touch another client's
        (``shared.api_client``): both hit their own models-list
        endpoint for the same ``base_url``, so one extra GET after the
        clear proves the caches are distinct objects.
        """
        anthropic_client._model_cache["http://fake/v1"] = "cached-a"
        api_client._model_cache["http://fake/v1"] = "cached-b"
        self.addCleanup(anthropic_client._model_cache.clear)
        self.addCleanup(api_client._model_cache.clear)

        anthropic_client.clear_model_cache()

        self.assertEqual(anthropic_client._model_cache, {})
        self.assertEqual(api_client._model_cache["http://fake/v1"],
                         "cached-b")

        calls = []

        def responder(req):
            calls.append(req)
            if req.get_method() == "GET":
                return _ok_response({"data": [{"id": "claude-fresh"}]})
            return _text_response()

        with self.capture(responder):
            anthropic_client.chat(
                "http://fake/v1", "key", "",
                [{"role": "user", "content": "hi"}], clock=self.clock)
        self.assertEqual(
            [r["method"] for r in self.captured], ["GET", "POST"])
        self.assertEqual(self.captured[1]["body"]["model"], "claude-fresh")


class ApiKeyResolutionTests(unittest.TestCase):
    """``api_key_from_env`` reads only ``RALPH_API_KEY``."""

    def _with_env(self, **env):
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ralph_key_is_used(self):
        self._with_env(RALPH_API_KEY="ralph")
        self.assertEqual(anthropic_client.api_key_from_env(), "ralph")

    def test_empty_when_nothing_set(self):
        self._with_env()
        self.assertEqual(anthropic_client.api_key_from_env(), "")

    def test_anthropic_key_env_var_is_ignored(self):
        # The old ANTHROPIC_API_KEY preference is gone: the fill
        # helper resolves identically to every caller's lookup.
        self._with_env(ANTHROPIC_API_KEY="sk-ant")
        self.assertEqual(anthropic_client.api_key_from_env(), "")

    def test_openai_key_env_var_is_ignored(self):
        # The old OPENAI_API_KEY fallback is gone.
        self._with_env(OPENAI_API_KEY="openai")
        self.assertEqual(anthropic_client.api_key_from_env(), "")


if __name__ == "__main__":
    unittest.main()
