"""Tests for the ``ralphman.loop.api`` thin binding onto ``shared.api_client``.

The binding must (a) contain no HTTP/retry logic of its own, (b) send
the v2 loop's tool registry (``tools.feature_board.loop_registry_v2.TOOLS``: the four
core tools plus ``progress_update``, no board tools) on every chat
call when the caller does not pass its own list, and (c) forward an
explicit ``tools=`` list unchanged (the engine passes the
provider-gated list per turn).
"""

import json
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly (`python ralphman/loop/tests/test_api.py`)
# as well as via discovery from the repository root.

import ralphman.loop.api as loop_api
import ralphman.shared.api_client  # noqa: F401  (dotted access via ralphman.shared.*)
import ralphman.shared.api_client as shared
from tools.core.api_spec import api_spec
from tools.feature_board.loop_registry_v2 import TOOLS


class _FakeResponse:
    """Minimal stand-in for the urlopen context manager."""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._body


class ChatBindingTests(unittest.TestCase):
    def test_chat_sends_v2_tool_registry(self):
        """The binding must send ``loop_registry_v2.TOOLS`` with the
        internal-only spec keys stripped (only ``type`` and ``function``
        reach the API payload)."""
        payload = {"choices": [{"message": {"content": "ok"}}]}
        with mock.patch.object(
                ralphman.shared.api_client.urllib.request, "urlopen",
                return_value=_FakeResponse(payload)) as urlopen:
            message = loop_api.chat(
                "http://fake/v1", "key", "model", [{"role": "user",
                                                    "content": "hi"}])
        # The message comes back unchanged plus the additive ``usage``
        # and ``finish_reason`` keys (None: the fake response omits
        # both).
        self.assertEqual(
            message, {"content": "ok", "usage": None,
                      "finish_reason": None})
        request = urlopen.call_args[0][0]
        sent = json.loads(request.data.decode("utf-8"))
        self.assertEqual(sent["tools"], [api_spec(spec) for spec in TOOLS])

    def test_chat_forwards_an_explicit_tool_list(self):
        """The engine passes the provider-gated list per turn; the
        binding must forward it unchanged instead of falling back to
        the module-level default."""
        payload = {"choices": [{"message": {"content": "ok"}}]}
        with mock.patch.object(
                ralphman.shared.api_client.urllib.request, "urlopen",
                return_value=_FakeResponse(payload)) as urlopen:
            loop_api.chat(
                "http://fake/v1", "key", "model", [{"role": "user",
                                                    "content": "hi"}],
                tools=[{"type": "function",
                        "function": {"name": "read_image",
                                     "parameters": {"type": "object"}}}])
        request = urlopen.call_args[0][0]
        sent = json.loads(request.data.decode("utf-8"))
        self.assertEqual(
            sent["tools"],
            [{"type": "function",
              "function": {"name": "read_image",
                           "parameters": {"type": "object"}}}])

    def test_chat_defaults_to_the_conservative_tool_list(self):
        """Without an explicit ``tools=`` the binding sends the module
        level (conservative) v2 registry — no ``read_image`` slot."""
        payload = {"choices": [{"message": {"content": "ok"}}]}
        with mock.patch.object(
                ralphman.shared.api_client.urllib.request, "urlopen",
                return_value=_FakeResponse(payload)) as urlopen:
            loop_api.chat(
                "http://fake/v1", "key", "model", [{"role": "user",
                                                    "content": "hi"}])
        request = urlopen.call_args[0][0]
        sent = json.loads(request.data.decode("utf-8"))
        names = [tool["function"]["name"] for tool in sent["tools"]]
        self.assertNotIn("read_image", names)
        self.assertEqual(sent["tools"], [api_spec(spec) for spec in TOOLS])

    def test_v2_tool_list_is_core_plus_code_plus_progress_update(self):
        """The v2 registry is the core tools + the six code_* tools +
        progress_update + compact + read_skill + the twelve browser_*
        tools: no board tools (create_card, move_card, ...) leak in."""
        names = [tool["function"]["name"] for tool in TOOLS]
        self.assertEqual(
            sorted(names),
            sorted(["run_command", "read_file", "write_file", "edit_file",
                    "search_file",
                    "code_outline", "code_symbol_at", "code_search_def",
                    "code_search_node", "code_edit_node", "code_wrap_node",
                    "progress_update", "compact", "read_skill",
                    "browser_navigate", "browser_click", "browser_click_at",
                    "browser_drag", "browser_scroll", "browser_type",
                    "browser_press_key",
                    "browser_evaluate", "browser_resize",
                    "browser_screenshot", "browser_release",
                    "browser_status"]),
        )

    def test_binding_reexports_shared_names(self):
        """The engine and tests import these from ``ralphman.loop.api``; they
        must be the shared canonical objects, not local copies."""
        self.assertIs(loop_api.api_request, ralphman.shared.api_client.api_request)
        self.assertIs(loop_api.resolve_model,
                      ralphman.shared.api_client.resolve_model)
        self.assertEqual(loop_api.DEFAULT_MAX_TOKENS,
                         ralphman.shared.api_client.DEFAULT_MAX_TOKENS)
        self.assertEqual(loop_api.DEFAULT_TOOL_CHOICE,
                         ralphman.shared.api_client.DEFAULT_TOOL_CHOICE)

    def test_no_duplicated_http_logic_in_binding(self):
        """``ralphman/loop/api.py`` must not import urllib/socket/time itself:
        all transport logic lives in ``shared.api_client``."""
        import ast

        path = Path(__file__).resolve().parent.parent / "api.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
        for name in imported:
            self.assertNotIn(name.split(".")[0],
                             ("urllib", "socket", "time", "json"),
                             f"api.py must not import {name!r}: the HTTP "
                             "logic belongs to shared.api_client")


if __name__ == "__main__":
    unittest.main()
