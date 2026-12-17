"""Call-site wiring tests: every surface dispatches through the resolver.

Each production surface (chat turn, v2 loop binding, agent runner, chat
classifier) must route its default model call through
:mod:`shared.api_router`, so the ``provider`` setting switches the
endpoint for all of them. The tests patch the two clients' ``chat``
with fakes (no HTTP — the shared network guard is installed on top)
and assert:

* ``provider="anthropic"`` in the surface's settings reaches
  ``shared.anthropic_client.chat`` (with the ANTHROPIC_API_KEY-first
  key resolution);
* the default (openai-compatible) settings reach
  ``shared.api_client.chat``;
* an injected fake (``chat_fn`` / ``chat`` parameter, or the
  classifier's ``_test_chat_fn`` seam) still wins over the resolver.

Run with:  python -m unittest ralphman.tests.test_provider_wiring -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))

# Per-module guards (network + chat-store flush), installed below.
from shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import chat_api  # noqa: E402
import chat_engine  # noqa: E402
import paths  # noqa: E402
from chats import ChatStore  # noqa: E402

from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.agent.tests.runner_test_base import (  # noqa: E402
    GOAL, INSTRUCTIONS,
)
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from chat_engine_helpers import SETTINGS, TEST_POLL_INTERVAL  # noqa: E402

import chat_classifier  # noqa: E402
from shared import anthropic_client, api_client  # noqa: E402

_REPLY = {"content": "ok", "tool_calls": []}

#: The loop engine completes on this exact reply text.
_LOOP_REPLY = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}


class _ClientRecorder:
    """Patch target for one client's ``chat``: records calls, replies."""

    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return dict(_REPLY)


class _AnthropicKeyPatch:
    """Pins the anthropic key resolution to a known value."""

    def __enter__(self):
        self._patch = mock.patch.object(
            anthropic_client, "api_key_from_env",
            return_value="env-anthropic-key")
        self._patch.start()
        return self

    def __exit__(self, *exc_info):
        self._patch.stop()
        return False


class ChatTurnProviderWiringTests(unittest.TestCase):
    """``ralphman/chat_engine/turn.py`` default ``chat_fn``."""

    def setUp(self):
        self.tmpdir = None
        self.store = None

    def tearDown(self):
        if self.store is not None:
            self.store.close()
        import shutil
        if self.tmpdir is not None:
            shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run_turn(self, settings):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        chat = self.store.create_chat("Wiring")
        return chat_engine.run_chat_turn(
            store=self.store, chat_id=chat["id"], user_text="hello",
            settings=settings, workspace=self.tmpdir,
            shell=["sh", "-c"] if os.name != "nt" else ["cmd", "/c"],
            shell_kind="posix" if os.name != "nt" else "cmd",
            command_timeout=30, max_output=102400,
            api_key="", poll_interval=TEST_POLL_INTERVAL)

    def test_anthropic_setting_routes_to_anthropic_client(self):
        anthropic = _ClientRecorder()
        openai = _ClientRecorder()
        settings = dict(SETTINGS, provider="anthropic")
        with mock.patch.object(anthropic_client, "chat", anthropic), \
                mock.patch.object(api_client, "chat", openai), \
                _AnthropicKeyPatch():
            self._run_turn(settings)
        self.assertEqual(len(anthropic.calls), 1)
        self.assertEqual(len(openai.calls), 0)
        args, _ = anthropic.calls[0]
        # The resolver fills the empty caller key from the env helper.
        self.assertEqual(args[1], "env-anthropic-key")

    def test_default_settings_route_to_openai_client(self):
        anthropic = _ClientRecorder()
        openai = _ClientRecorder()
        with mock.patch.object(anthropic_client, "chat", anthropic), \
                mock.patch.object(api_client, "chat", openai):
            self._run_turn(SETTINGS)
        self.assertEqual(len(openai.calls), 1)
        self.assertEqual(len(anthropic.calls), 0)

    def test_injected_chat_fn_still_wins(self):
        calls = []

        def fake_chat_fn(base_url, api_key, model, messages, **kwargs):
            calls.append(messages)
            return dict(_REPLY)

        settings = dict(SETTINGS, provider="anthropic")
        anthropic = _ClientRecorder()
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        chat = self.store.create_chat("Wiring")
        with mock.patch.object(anthropic_client, "chat", anthropic):
            chat_engine.run_chat_turn(
                store=self.store, chat_id=chat["id"], user_text="hello",
                settings=settings, workspace=self.tmpdir,
                shell=["sh", "-c"] if os.name != "nt" else ["cmd", "/c"],
                shell_kind="posix" if os.name != "nt" else "cmd",
                command_timeout=30, max_output=102400, api_key="",
                chat_fn=fake_chat_fn, poll_interval=TEST_POLL_INTERVAL)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(anthropic.calls), 0)


class LoopBindingProviderWiringTests(unittest.TestCase):
    """``ralphman/loop/api.py`` binding + ``ralphman/loop/engine.py``."""

    def test_loop_binding_routes_by_provider_kwarg(self):
        import ralphman.loop.api as loop_api

        anthropic = _ClientRecorder()
        openai = _ClientRecorder()
        messages = [{"role": "user", "content": "hi"}]
        with mock.patch.object(anthropic_client, "chat", anthropic), \
                mock.patch.object(api_client, "chat", openai), \
                _AnthropicKeyPatch():
            loop_api.chat("http://base/v1", "", "model", messages,
                          provider="anthropic")
            loop_api.chat("http://base/v1", "key", "model", messages)
        self.assertEqual(len(anthropic.calls), 1)
        self.assertEqual(len(openai.calls), 1)
        # The v2 tool registry stays bound for both providers.
        self.assertTrue(anthropic.calls[0][1].get("tools"))
        self.assertTrue(openai.calls[0][1].get("tools"))

    def test_engine_default_chat_passes_provider_setting(self):
        anthropic = _ClientRecorder()
        openai = _ClientRecorder()
        settings = Settings(provider="anthropic")
        with mock.patch.object(anthropic_client, "chat", anthropic), \
                mock.patch.object(api_client, "chat", openai), \
                _AnthropicKeyPatch():
            from ralphman.loop.engine import _make_default_chat
            default_chat = _make_default_chat(settings)
            default_chat([{"role": "user", "content": "hi"}])
        self.assertEqual(len(anthropic.calls), 1)
        self.assertEqual(len(openai.calls), 0)

    def test_injected_chat_still_wins(self):
        import tempfile
        from pathlib import Path

        tmpdir = tempfile.mkdtemp()
        try:
            anthropic = _ClientRecorder()
            with mock.patch.object(anthropic_client, "chat", anthropic):
                result = run_loop(
                    "goal", Path(tmpdir), MemorySink(),
                    Settings(provider="anthropic"),
                    chat=lambda messages: dict(_LOOP_REPLY))
            self.assertEqual(result.status, "complete")
            self.assertEqual(len(anthropic.calls), 0)
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)


class AgentRunnerProviderWiringTests(unittest.TestCase):
    """``ralphman/agent/runner.py`` ``_make_default_chat``."""

    def test_anthropic_setting_routes_to_anthropic_client(self):
        import tempfile
        from pathlib import Path

        tmpdir = tempfile.mkdtemp()
        try:
            anthropic = _ClientRecorder()
            openai = _ClientRecorder()
            settings = Settings(provider="anthropic", max_iterations=1,
                                max_steps=2, interval=0.0)
            with mock.patch.object(anthropic_client, "chat", anthropic), \
                    mock.patch.object(api_client, "chat", openai), \
                    _AnthropicKeyPatch():
                run_agent(GOAL, INSTRUCTIONS, MemorySink(), settings,
                          workspace=Path(tmpdir),
                          shell=["sh", "-c"], shell_kind="posix",
                          shell_label="sh -c")
            self.assertEqual(len(anthropic.calls), 1)
            self.assertEqual(len(openai.calls), 0)
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_injected_chat_still_wins(self):
        import tempfile
        from pathlib import Path

        tmpdir = tempfile.mkdtemp()
        try:
            anthropic = _ClientRecorder()
            with mock.patch.object(anthropic_client, "chat", anthropic):
                result = run_agent(
                    GOAL, INSTRUCTIONS, MemorySink(),
                    Settings(provider="anthropic", max_iterations=1,
                             max_steps=2, interval=0.0),
                    workspace=Path(tmpdir),
                    chat=lambda messages: dict(_REPLY),
                    shell=["sh", "-c"], shell_kind="posix",
                    shell_label="sh -c")
            self.assertEqual(result.status, "complete")
            self.assertEqual(len(anthropic.calls), 0)
        finally:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)


class ChatClassifierProviderWiringTests(unittest.TestCase):
    """``ralphman/chat_classifier.py`` default ``chat_fn``."""

    def setUp(self):
        self.tmpdir = None
        self.store = None
        self._orig_seam = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None
        # classify_chat renames through chat_api.rename_chat, which
        # resolves the store via paths.get_chat_store(): point that at
        # this test's own store so the success path never builds the
        # live default store (a leaked flush timer + live data read).
        self._saved_store = paths.chat_store
        paths.chat_store = None  # set per-test once self.store exists

    def tearDown(self):
        chat_classifier._test_chat_fn = self._orig_seam
        if self.store is not None:
            self.store.close()
        paths.chat_store = self._saved_store
        import shutil
        if self.tmpdir is not None:
            shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _classify(self, settings):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        paths.chat_store = self.store
        chat = self.store.create_chat("Untitled")
        self.store.add_message(chat["id"], "user", "hello")
        return chat_classifier.classify_chat(self.store, chat["id"],
                                             settings, api_key="")

    def test_anthropic_setting_routes_to_anthropic_client(self):
        anthropic = _ClientRecorder()
        openai = _ClientRecorder()
        settings = dict(SETTINGS, provider="anthropic")
        with mock.patch.object(anthropic_client, "chat", anthropic), \
                mock.patch.object(api_client, "chat", openai), \
                _AnthropicKeyPatch():
            self._classify(settings)
        self.assertEqual(len(anthropic.calls), 1)
        self.assertEqual(len(openai.calls), 0)

    def test_default_settings_route_to_openai_client(self):
        anthropic = _ClientRecorder()
        openai = _ClientRecorder()
        with mock.patch.object(anthropic_client, "chat", anthropic), \
                mock.patch.object(api_client, "chat", openai):
            self._classify(SETTINGS)
        self.assertEqual(len(openai.calls), 1)
        self.assertEqual(len(anthropic.calls), 0)

    def test_test_seam_still_wins(self):
        calls = []

        def seam_chat_fn(base_url, api_key, model, messages, **kwargs):
            calls.append(messages)
            return dict(_REPLY)

        chat_classifier._test_chat_fn = seam_chat_fn
        anthropic = _ClientRecorder()
        settings = dict(SETTINGS, provider="anthropic")
        with mock.patch.object(anthropic_client, "chat", anthropic):
            self._classify(settings)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(anthropic.calls), 0)


if __name__ == "__main__":
    unittest.main()
