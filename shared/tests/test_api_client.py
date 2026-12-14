"""Tests for ``shared.api_client``: retry/backoff, model resolution, chat.

The transport (``urllib.request.urlopen``) is faked by patching
``shared.api_client.urllib.request.urlopen``; ``time.sleep`` is patched so
the backoff does not actually wait.
"""

import io
import json
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python shared/tests/test_api_client.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import api_client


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
        "http://fake/v1/path", code, "err", {}, io.BytesIO(detail.encode("utf-8"))
    )


class ApiRequestTests(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(api_client.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_success_returns_parsed_json(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response({"ok": True}),
        ) as urlopen:
            result = api_client.api_request(
                "http://fake/v1", "/models", "key", {"a": 1}
            )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(urlopen.call_count, 1)

    def test_retryable_http_code_then_success(self):
        responses = [_http_error(503), _ok_response({"ok": True})]
        with mock.patch.object(
            api_client.urllib.request, "urlopen", side_effect=responses
        ) as urlopen:
            result = api_client.api_request("http://fake/v1", "/models", "key")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(urlopen.call_count, 2)
        # One backoff sleep after the first failure.
        self.assertEqual(self.sleep.call_count, 1)
        self.assertEqual(self.sleep.call_args_list[0], mock.call(2 ** 0))

    def test_all_retryable_codes_are_retried(self):
        for code in (429, 500, 502, 503, 504):
            with self.subTest(code=code):
                self.sleep.reset_mock()
                responses = [_http_error(code)] * 3 + [_ok_response({"ok": True})]
                with mock.patch.object(
                    api_client.urllib.request, "urlopen", side_effect=responses
                ):
                    result = api_client.api_request(
                        "http://fake/v1", "/models", "key"
                    )
                self.assertEqual(result, {"ok": True})

    def test_non_retryable_http_code_fails_immediately(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            side_effect=_http_error(404),
        ) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                api_client.api_request("http://fake/v1", "/models", "key")
        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(self.sleep.call_count, 0)
        self.assertIn("HTTP 404", str(ctx.exception))

    def test_network_error_then_success(self):
        responses = [urllib.error.URLError("down"), _ok_response({"ok": True})]
        with mock.patch.object(
            api_client.urllib.request, "urlopen", side_effect=responses
        ) as urlopen:
            result = api_client.api_request("http://fake/v1", "/models", "key")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(urlopen.call_count, 2)

    def test_network_errors_exhaust_after_four_attempts(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            side_effect=ConnectionError("refused"),
        ) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                api_client.api_request("http://fake/v1", "/models", "key")
        self.assertEqual(urlopen.call_count, 4)
        # Backoff sleeps: 1, 2, 4 seconds between the four attempts.
        self.assertEqual(
            self.sleep.call_args_list,
            [mock.call(1), mock.call(2), mock.call(4)],
        )
        self.assertIn("refused", str(ctx.exception))

    def test_retryable_http_exhaustion(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            side_effect=_http_error(500),
        ) as urlopen:
            with self.assertRaises(RuntimeError) as ctx:
                api_client.api_request("http://fake/v1", "/models", "key")
        self.assertEqual(urlopen.call_count, 4)
        self.assertIn("HTTP 500", str(ctx.exception))

    def test_socket_timeout_is_retried(self):
        responses = [socket.timeout("slow"), _ok_response({"ok": True})]
        with mock.patch.object(
            api_client.urllib.request, "urlopen", side_effect=responses
        ):
            result = api_client.api_request("http://fake/v1", "/models", "key")
        self.assertEqual(result, {"ok": True})


class ResolveModelTests(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(api_client.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_requested_model_wins_without_calling_api(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen"
        ) as urlopen:
            self.assertEqual(
                api_client.resolve_model("http://fake/v1", "key", "gpt-x"),
                "gpt-x",
            )
        urlopen.assert_not_called()

    def test_first_model_from_data_key(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response({"data": [{"id": "first"}, {"id": "second"}]}),
        ):
            self.assertEqual(
                api_client.resolve_model("http://fake/v1", "key", ""), "first"
            )

    def test_first_model_from_models_key(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response({"models": [{"id": "only"}]}),
        ):
            self.assertEqual(
                api_client.resolve_model("http://fake/v1", "key", ""), "only"
            )

    def test_no_models_raises_model_resolution_error(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response({"data": []}),
        ):
            with self.assertRaises(api_client.ModelResolutionError) as ctx:
                api_client.resolve_model("http://fake/v1", "key", "")
        # Readable message: names the endpoint and the fix.
        self.assertIn("http://fake/v1", str(ctx.exception))
        self.assertIn("configure a model", str(ctx.exception))
        # Never SystemExit: a library must not kill the caller's thread.
        self.assertNotIsInstance(ctx.exception, SystemExit)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(api_client.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def test_tools_sent_verbatim_and_message_returned(self):
        tools = [
            {"type": "function",
             "function": {"name": "run_command",
                          "description": "run", "parameters": {}}},
            {"type": "function",
             "function": {"name": "read_file",
                          "description": "read", "parameters": {}}},
        ]
        message = {"role": "assistant", "content": "hi"}
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["method"] = request.get_method()
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response({"choices": [{"message": message}]})

        messages = [{"role": "user", "content": "hello"}]
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = api_client.chat(
                "http://fake/v1", "key", "model-x", messages, tools
            )

        # The message comes back unchanged, plus a ``usage`` key (None
        # here: the fake response omits usage).
        self.assertEqual(result, dict(message, usage=None))
        self.assertEqual(captured["url"], "http://fake/v1/chat/completions")
        self.assertEqual(captured["method"], "POST")
        # The caller's tool list appears verbatim in the payload.
        self.assertEqual(captured["body"]["tools"], tools)
        self.assertEqual(captured["body"]["messages"], messages)
        self.assertEqual(captured["body"]["model"], "model-x")
        self.assertEqual(captured["body"]["tool_choice"], "auto")
        self.assertEqual(captured["body"]["temperature"], 0)
        self.assertEqual(captured["body"]["max_tokens"], 16384)

    def test_tool_message_attachments_are_stripped(self):
        # A tool-role message carrying ``attachments`` (the engines'
        # image channel) must never reach the wire in an unsupported
        # shape: the strip removes the key and keeps the text.
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        messages = [
            {"role": "user", "content": "look"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "read_image",
                                          "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1",
             "content": "image attached",
             "attachments": [{"name": "pic.png",
                              "mime": "image/png",
                              "data": "QUJD"}]},
        ]
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            with self.assertLogs("shared.api_client", level="DEBUG") as logs:
                api_client.chat("http://fake/v1", "key", "model-x",
                                messages, [])
        sent = captured["body"]["messages"]
        self.assertEqual(len(sent), 3)
        self.assertNotIn("attachments", sent[2])
        self.assertEqual(sent[2]["content"], "image attached")
        # The caller's own message list is never mutated.
        self.assertIn("attachments", messages[2])
        self.assertTrue(any("tool-result image" in r.getMessage()
                            for r in logs.records))

    def test_content_array_tool_images_are_flattened_to_text(self):
        # The chat resume view rebuilds a stored tool message into the
        # OpenAI-shaped multimodal array (image_url parts, no
        # attachments key): the defensive strip must see that shape
        # too and flatten it to the text parts.
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        messages = [
            {"role": "tool", "tool_call_id": "c1",
             "content": [
                 {"type": "text", "text": "image attached"},
                 {"type": "image_url",
                  "image_url": {"url": "data:image/png;base64,QUJD"}},
             ]},
        ]
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            with self.assertLogs("shared.api_client", level="DEBUG") as logs:
                api_client.chat("http://fake/v1", "key", "model-x",
                                messages, [])
        sent = captured["body"]["messages"]
        self.assertEqual(sent[0]["content"], "image attached")
        self.assertNotIn("QUJD", json.dumps(captured["body"]))
        self.assertTrue(any("tool-result image" in r.getMessage()
                            for r in logs.records))

    def test_text_only_content_array_is_untouched(self):
        # No image parts: the array is not the image path, the strip
        # leaves it alone (no logging, no re-shaping).
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        content = [{"type": "text", "text": "file contents"}]
        messages = [{"role": "tool", "tool_call_id": "c1",
                     "content": content}]
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            api_client.chat("http://fake/v1", "key", "model-x",
                            messages, [])
        self.assertEqual(captured["body"]["messages"][0]["content"],
                         content)

    def test_plain_messages_pass_through_unchanged(self):
        # The strip is a no-op on ordinary messages: no extra keys,
        # no reordering, no logging.
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        messages = [{"role": "user", "content": "hello"},
                    {"role": "assistant", "content": "hi"}]
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            api_client.chat("http://fake/v1", "key", "model-x",
                            messages, [])
        self.assertEqual(captured["body"]["messages"], messages)

    def test_tools_argument_is_required(self):
        with self.assertRaises(TypeError):
            api_client.chat("http://fake/v1", "key", "model-x", [])

    def test_empty_model_resolves_via_models_endpoint(self):
        """``model=""`` resolves the first model from /v1/models."""
        captured = []

        def fake_urlopen(request, timeout=None):
            captured.append(request.full_url)
            if request.full_url.endswith("/models"):
                return _ok_response({"data": [{"id": "first"},
                                              {"id": "second"}]})
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            api_client.chat("http://fake/v1", "key", "",
                            [{"role": "user", "content": "hello"}], [])

        self.assertEqual(captured, ["http://fake/v1/models",
                                    "http://fake/v1/chat/completions"])

    def test_empty_model_with_no_models_raises_resolution_error(self):
        api_client.clear_model_cache()
        self.addCleanup(api_client.clear_model_cache)
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response({"data": []}),
        ):
            with self.assertRaises(api_client.ModelResolutionError):
                api_client.chat("http://fake/v1", "key", "", [], [])

    def test_empty_model_cache_hits_models_endpoint_once(self):
        """Two ``chat()`` calls with ``model=""`` hit /models only once."""
        api_client.clear_model_cache()
        self.addCleanup(api_client.clear_model_cache)
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request.full_url)
            if request.full_url.endswith("/models"):
                return _ok_response({"data": [{"id": "cached-model"}]})
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        messages = [{"role": "user", "content": "hello"}]
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            api_client.chat("http://fake/v1", "key", "", messages, [])
            api_client.chat("http://fake/v1", "key", "", messages, [])

        self.assertEqual(calls.count("http://fake/v1/models"), 1)
        self.assertEqual(calls.count("http://fake/v1/chat/completions"), 2)

    def test_configured_model_never_calls_models_endpoint(self):
        """With a model configured the payload is unchanged: no /models."""
        api_client.clear_model_cache()
        self.addCleanup(api_client.clear_model_cache)
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["body"] = json.loads(request.data.decode("utf-8"))
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            api_client.chat("http://fake/v1", "key", "model-x",
                            [{"role": "user", "content": "hello"}], [])

        self.assertEqual(captured["url"], "http://fake/v1/chat/completions")
        self.assertEqual(captured["body"]["model"], "model-x")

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

    def test_no_choices_raises(self):
        with mock.patch.object(
            api_client.urllib.request, "urlopen",
            return_value=_ok_response({"choices": []}),
        ):
            with self.assertRaises(RuntimeError):
                api_client.chat("http://fake/v1", "key", "m", [], [])


class RegistryNeutralityTests(unittest.TestCase):
    def test_module_has_no_registry_or_package_imports(self):
        """``shared/api_client.py`` must not import any registry or any of
        ``ralph/``, ``ralphman/`` (including ``ralphman.loop``)
        (checked via the AST so docstring mentions of the provenance
        are fine). The one allowed ``tools`` import is the pure
        derivation helper ``tools.core.api_spec`` (no registry, no
        I/O); any other ``tools`` import fails."""
        import ast

        path = Path(__file__).resolve().parent.parent / "api_client.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
        for name in imported:
            root = name.split(".")[0]
            if root == "tools":
                self.assertEqual(
                    name, "tools.core.api_spec",
                    f"api_client.py may only import tools.core.api_spec, "
                    f"not {name!r}")
                continue
            self.assertNotIn(root, ("ralph", "ralphman"),
                             f"api_client.py must not import {name!r}")
            self.assertNotIn("registry", name,
                             f"api_client.py must not import {name!r}")


if __name__ == "__main__":
    unittest.main()
