"""Inference-trace tests: ``finish_reason`` surfacing and the
per-call trace toggle at the shared chokepoint.

Covers the three contracts added by the observability work:

1. Both clients attach ``finish_reason`` to the returned message dict
   (additive — callers reading only ``content``/``tool_calls`` are
   unaffected), with the anthropic path also keeping its dialect-
   native ``stop_reason`` spelling.
2. When :mod:`shared.inference_trace` is enabled,
   :func:`shared.api_router.chat` emits one skeleton record before
   the call and one summary record after it on the
   ``ralphman.inference_trace`` logger.
3. The skeleton never includes raw message content — only role,
   content size, and tool-call identity.

Every test runs under the shared fail-fast network guard; the client
tests patch ``urllib.request.urlopen`` on the client module and the
router tests patch the clients' ``chat`` directly.
"""

import json
import logging
import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/context/test_inference_trace.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import anthropic_client, api_client, api_router, inference_trace

SECRET = "TOP-SECRET prompt content must never appear in the trace"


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


class FinishReasonOpenAIClientTests(unittest.TestCase):
    """``shared.api_client.chat`` attaches ``finish_reason``."""

    def _chat_with_choice(self, choice: dict) -> dict:
        def fake_urlopen(request, timeout=None):
            return _ok_response({"choices": [choice]})
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            return api_client.chat("http://fake/v1", "key", "model-x",
                                   [{"role": "user", "content": "hi"}], [])

    def test_finish_reason_attached_from_choice(self):
        choice = {"message": {"role": "assistant", "content": "hi"},
                  "finish_reason": "length"}
        result = self._chat_with_choice(choice)
        self.assertEqual(result["finish_reason"], "length")
        # The existing additive contract is untouched.
        self.assertEqual(result["content"], "hi")
        self.assertIn("usage", result)

    def test_finish_reason_stop_passes_through(self):
        choice = {"message": {"role": "assistant", "content": "hi",
                              "tool_calls": [
                                  {"id": "c1", "type": "function",
                                   "function": {"name": "read_file",
                                                "arguments": "{}"}}]},
                  "finish_reason": "tool_calls"}
        result = self._chat_with_choice(choice)
        self.assertEqual(result["finish_reason"], "tool_calls")
        self.assertEqual(result["tool_calls"],
                         choice["message"]["tool_calls"])

    def test_finish_reason_absent_yields_none(self):
        choice = {"message": {"role": "assistant", "content": "hi"}}
        result = self._chat_with_choice(choice)
        self.assertIn("finish_reason", result)
        self.assertIsNone(result["finish_reason"])


class FinishReasonAnthropicClientTests(unittest.TestCase):
    """``shared.anthropic_client.chat`` surfaces ``finish_reason``."""

    def test_finish_reason_mirrors_stop_reason(self):
        payload = {"content": [{"type": "text", "text": "ok"}],
                   "stop_reason": "tool_use"}

        def fake_urlopen(request, timeout=None):
            return _ok_response(payload)

        with mock.patch.object(anthropic_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hi"}])
        self.assertEqual(result["finish_reason"], "tool_use")
        # The dialect-native key keeps its historical spelling.
        self.assertEqual(result["stop_reason"], "tool_use")

    def test_finish_reason_none_when_response_omits_stop_reason(self):
        payload = {"content": [{"type": "text", "text": "ok"}]}

        def fake_urlopen(request, timeout=None):
            return _ok_response(payload)

        with mock.patch.object(anthropic_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = anthropic_client.chat(
                "http://fake", "key", "claude-x",
                [{"role": "user", "content": "hi"}])
        self.assertIsNone(result["finish_reason"])


class _TraceCapture(unittest.TestCase):
    """Base that captures records on the inference-trace logger and
    guarantees the toggle is restored to disabled afterwards."""

    def setUp(self):
        self.records = []

        class _Handler(logging.Handler):
            def __init__(self, sink):
                super().__init__()
                self.sink = sink

            def emit(self, record):
                self.sink.append(record.getMessage())

        self.handler = _Handler(self.records)
        # INFO records only get emitted when the logger's effective
        # level allows them; force INFO for the duration of the test
        # and restore the previous level afterwards.
        self.trace_logger = logging.getLogger(inference_trace.LOGGER_NAME)
        self._original_level = self.trace_logger.level
        self.trace_logger.setLevel(logging.INFO)
        self.trace_logger.addHandler(self.handler)
        self._original_enabled = inference_trace.is_enabled()

    def tearDown(self):
        self.trace_logger.removeHandler(self.handler)
        self.trace_logger.setLevel(self._original_level)
        inference_trace.set_enabled(self._original_enabled)


class TraceEnabledTests(_TraceCapture):
    """Enabled: one skeleton record before, one summary after."""

    def _call_router(self):
        messages = [
            {"role": "system", "content": SECRET},
            {"role": "user", "content": SECRET},
            {"role": "assistant", "content": SECRET,
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "read_file",
                                          "arguments": '{"path": "a"}'}}]},
            {"role": "tool", "tool_call_id": "call_1", "content": SECRET},
        ]
        with mock.patch.object(api_router.api_client, "chat",
                               return_value={"content": "ok",
                                             "tool_calls": [],
                                             "finish_reason": "stop",
                                             "usage": {
                                                 "total_tokens": 42}}):
            result = api_router.chat("http://base/v1", "key", "model-x",
                                     messages,
                                     tools=[{"function": {"name": "t"}}])
        return result

    def test_one_skeleton_then_one_summary_when_enabled(self):
        inference_trace.set_enabled(True)
        self._call_router()
        self.assertEqual(len(self.records), 2)
        self.assertIn("call start", self.records[0])
        self.assertIn("call end", self.records[1])

    def test_skeleton_carries_identity_not_content(self):
        inference_trace.set_enabled(True)
        self._call_router()
        skeleton = self.records[0]
        self.assertIn("model=model-x", skeleton)
        self.assertIn("tools=1", skeleton)
        self.assertIn("openai-compatible", skeleton)
        # Roles, sizes, and tool-call identity are present...
        self.assertIn("read_file", skeleton)
        self.assertIn("call_1", skeleton)
        self.assertIn("'role': 'system'", skeleton)
        self.assertIn("'tool_call_id': 'call_1'", skeleton)
        # ...but no prompt text ever reaches the record.
        self.assertNotIn(SECRET, skeleton)

    def test_summary_carries_finish_reason_and_usage(self):
        inference_trace.set_enabled(True)
        self._call_router()
        summary = self.records[1]
        self.assertIn("finish_reason=stop", summary)
        self.assertIn("tool_calls=0", summary)
        self.assertIn("total_tokens", summary)

    def test_tool_call_count_reflects_the_result(self):
        inference_trace.set_enabled(True)
        with mock.patch.object(api_router.api_client, "chat",
                               return_value={"content": "",
                                             "tool_calls": [
                                                 {"id": "c1",
                                                  "type": "function",
                                                  "function": {
                                                      "name": "t",
                                                      "arguments": "{}"}},
                                                 {"id": "c2",
                                                  "type": "function",
                                                  "function": {
                                                      "name": "u",
                                                      "arguments": "{}"}}],
                                             "finish_reason": "tool_calls",
                                             "usage": None}):
            api_router.chat("http://base/v1", "key", "model-x",
                            [{"role": "user", "content": "hi"}])
        self.assertIn("tool_calls=2", self.records[1])
        self.assertIn("finish_reason=tool_calls", self.records[1])

    def test_anthropic_dialect_labelled_in_skeleton(self):
        inference_trace.set_enabled(True)
        with mock.patch.object(api_router.anthropic_client, "chat",
                               return_value={"content": "ok",
                                             "tool_calls": None,
                                             "finish_reason": "end_turn",
                                             "usage": None}), \
                mock.patch.object(api_router.anthropic_client,
                                  "api_key_from_env",
                                  return_value="k"):
            api_router.chat("http://base/v1", "key", "claude-x",
                            [{"role": "user", "content": "hi"}],
                            provider="anthropic")
        self.assertIn("anthropic", self.records[0])
        self.assertEqual(len(self.records), 2)

    def test_content_array_reduced_to_part_count(self):
        inference_trace.set_enabled(True)
        with mock.patch.object(api_router.api_client, "chat",
                               return_value={"content": "ok",
                                             "tool_calls": None,
                                             "finish_reason": "stop",
                                             "usage": None}):
            api_router.chat("http://base/v1", "key", "model-x",
                            [{"role": "user",
                              "content": [{"type": "text",
                                           "text": SECRET}]}])
        self.assertIn("'content_parts': 1", self.records[0])
        self.assertNotIn(SECRET, self.records[0])


class TraceDisabledTests(_TraceCapture):
    """Disabled (the default): nothing is logged."""

    def test_nothing_logged_when_disabled(self):
        inference_trace.set_enabled(False)
        with mock.patch.object(api_router.api_client, "chat",
                               return_value={"content": "ok",
                                             "tool_calls": None,
                                             "finish_reason": "stop",
                                             "usage": None}):
            api_router.chat("http://base/v1", "key", "model-x",
                            [{"role": "user", "content": SECRET}])
        self.assertEqual(self.records, [])


class ToggleSemanticsTests(unittest.TestCase):
    """The env-var-driven toggle and its in-process setter."""

    def test_env_var_enables_at_import_time(self):
        with mock.patch.dict("os.environ",
                             {inference_trace.ENV_VAR: "1"}):
            self.assertTrue(inference_trace._enabled_from_env())

    def test_unset_or_non_truthy_env_var_leaves_it_disabled(self):
        for value in ("", "0", "no", "off", "maybe"):
            with mock.patch.dict("os.environ",
                                 {inference_trace.ENV_VAR: value}):
                self.assertFalse(inference_trace._enabled_from_env())

    def test_set_enabled_round_trips(self):
        original = inference_trace.is_enabled()
        try:
            inference_trace.set_enabled(True)
            self.assertTrue(inference_trace.is_enabled())
            inference_trace.set_enabled(False)
            self.assertFalse(inference_trace.is_enabled())
        finally:
            inference_trace.set_enabled(original)


if __name__ == "__main__":
    unittest.main()
