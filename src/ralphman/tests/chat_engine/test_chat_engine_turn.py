#!/usr/bin/env python3
"""Turn-handling tests for the chat engine (ralphman/chat_engine.py):
plain replies, usage persistence, context_usage events, system prompt
resolution, history hydration, and settings plumbing.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_turn -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    TEST_POLL_INTERVAL,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ChatEngineTurnTest(ChatEngineTestCase):

    def test_plain_reply_is_stored(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "hi there")
        messages = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["role"] for m in messages],
                         ["user", "assistant"])
        self.assertEqual(messages[0]["content"], "hello")
        self.assertEqual(messages[1]["content"], "hi there")

    def test_usage_is_stored_on_assistant_messages(self):
        """Usage from the model call is persisted on the message."""
        usage = {"prompt_tokens": 50, "completion_tokens": 10,
                 "total_tokens": 60}
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        self._turn(chat_fn)
        messages = self.store.list_messages(self.chat["id"])
        assistants = [m for m in messages if m["role"] == "assistant"]
        self.assertEqual(len(assistants), 2)
        for message in assistants:
            self.assertEqual(message["usage"], usage)

    def test_missing_usage_stores_nothing(self):
        """A fake without usage stores no usage key at all."""
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        self._turn(chat_fn)
        messages = self.store.list_messages(self.chat["id"])
        assistant = [m for m in messages if m["role"] == "assistant"][0]
        self.assertNotIn("usage", assistant)

    def test_context_usage_event_after_each_model_call(self):
        """Every model call with usage publishes context_usage."""
        usage = {"prompt_tokens": 42133, "completion_tokens": 512,
                 "total_tokens": 42645}
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "run_command",
                              "arguments": '{"command": "echo hi"}'}},
            ], "usage": usage},
            {"content": "done", "usage": usage},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events = []
        self._turn(chat_fn,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        usage_events = [p for t, p in events if t == "context_usage"]
        # One event per model call within the turn (the series is the point).
        self.assertEqual(len(usage_events), 2)
        for payload in usage_events:
            self.assertEqual(payload, {
                "chatId": self.chat["id"],
                "promptTokens": 42133,
                "completionTokens": 512,
                "contextWindow": 128000,
                "percent": 33,
            })

    def test_context_usage_uses_the_settings_window(self):
        """The window comes from the settings dict."""
        usage = {"prompt_tokens": 1000, "completion_tokens": 10}
        chat_fn, _ = fake_chat_fn([{"content": "ok", "usage": usage}])
        events = []
        settings = dict(SETTINGS, contextWindow=2000)
        self._turn(chat_fn,
                   settings=settings,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        usage_events = [p for t, p in events if t == "context_usage"]
        self.assertEqual(len(usage_events), 1)
        self.assertEqual(usage_events[0]["contextWindow"], 2000)
        self.assertEqual(usage_events[0]["percent"], 50)

    def test_context_usage_percent_reflects_cached_usage_sum(self):
        """The percent reflects the full (cache-summed) prompt, not 25.

        The anthropic gateway splits the prompt across
        ``input_tokens`` (25) and ``cache_read_input_tokens`` (55);
        the shared client normalises ``prompt_tokens`` to the sum (80).
        With a 100-token window the emitted percent must be 80, not 25.
        A two-call turn shows the percent growing as the cached
        conversation is replayed. The extra
        ``prompt_tokens_details.cached_tokens`` key rides along and is
        ignored by the emitter.
        """
        responses = [
            {"content": "",
             "tool_calls": [
                 {"id": "c1", "type": "function",
                  "function": {"name": "run_command",
                               "arguments": '{"command": "echo hi"}'}},
             ],
             "usage": {"prompt_tokens": 80, "completion_tokens": 4,
                       "total_tokens": 84,
                       "prompt_tokens_details": {"cached_tokens": 55}}},
            {"content": "done",
             "usage": {"prompt_tokens": 100, "completion_tokens": 6,
                       "total_tokens": 106,
                       "prompt_tokens_details": {"cached_tokens": 90}}},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        events = []
        settings = dict(SETTINGS, contextWindow=100)
        self._turn(chat_fn,
                   settings=settings,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        usage_events = [p for t, p in events if t == "context_usage"]
        self.assertEqual(len(usage_events), 2)
        self.assertEqual(usage_events[0]["promptTokens"], 80)
        self.assertEqual(usage_events[0]["percent"], 80)
        self.assertEqual(usage_events[1]["promptTokens"], 100)
        self.assertEqual(usage_events[1]["percent"], 100)
        # The percent grows across the turn as the context grows.
        self.assertGreater(usage_events[1]["percent"],
                           usage_events[0]["percent"])

    def test_no_context_usage_event_without_usage(self):
        """A fake without usage publishes nothing."""
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        events = []
        self._turn(chat_fn,
                   emit=lambda event_type, payload: events.append(
                       (event_type, payload)))
        self.assertNotIn("context_usage", [t for t, _ in events])

    def test_system_prompt_is_sent_first(self):
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        self.assertEqual(calls["messages"][0]["role"], "system")
        self.assertIn("RalphMan chat", calls["messages"][0]["content"])

    def test_configured_system_prompt_is_sent_first(self):
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        self.assertEqual(calls["messages"][0]["role"], "system")
        # The configured prompt leads (inside the base section's tags);
        # the chat context line is appended after it.
        self.assertTrue(calls["messages"][0]["content"].startswith(
            "<base>\nYou are a pirate."))
        self.assertIn('Current chat: "Engine"', calls["messages"][0]["content"])

    def test_blank_system_prompt_setting_falls_back_to_default(self):
        settings = dict(SETTINGS, chatSystemPrompt="   ")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        self.assertIn("RalphMan chat", calls["messages"][0]["content"])

    def test_system_prompt_mentions_the_compact_tool(self):
        # The system message carries the compact-tool
        # note so the model knows the tool exists (user-initiated path).
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn)
        system = calls["messages"][0]["content"]
        self.assertIn("compact tool", system)

    def test_system_prompt_note_rides_on_configured_prompt(self):
        # The note is appended even when chatSystemPrompt is custom,
        # and the configured prompt still leads the message.
        settings = dict(SETTINGS, chatSystemPrompt="You are a pirate.")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._turn(chat_fn, settings=settings)
        system = calls["messages"][0]["content"]
        self.assertTrue(system.startswith("<base>\nYou are a pirate."))
        self.assertIn("compact tool", system)
        self.assertIn(chat_engine.COMPACT_TOOL_NOTE, system)

    def test_new_chat_uses_configured_system_prompt(self):
        # A brand-new chat (no stored messages) must still flow the
        # configured system prompt to the model.
        settings = dict(SETTINGS, chatSystemPrompt="Answer in French.")
        chat = self.store.create_chat("Fresh")
        chat_fn, calls = fake_chat_fn([{"content": "bonjour"}])
        chat_engine.run_chat_turn(
            store=self.store,
            chat_id=chat["id"],
            user_text="hello",
            settings=settings,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )
        # The configured prompt leads (inside the base section's tags);
        # the chat context line is appended after it.
        self.assertTrue(calls["messages"][0]["content"].startswith(
            "<base>\nAnswer in French."))
        self.assertIn('Current chat: "Fresh"', calls["messages"][0]["content"])

    def test_chat_system_prompt_helper(self):
        self.assertEqual(
            chat_engine.chat_system_prompt({"chatSystemPrompt": " hi "}), "hi")
        self.assertEqual(
            chat_engine.chat_system_prompt({"chatSystemPrompt": ""}),
            chat_engine.CHAT_SYSTEM_PROMPT)
        self.assertEqual(
            chat_engine.chat_system_prompt({}),
            chat_engine.CHAT_SYSTEM_PROMPT)
        self.assertEqual(
            chat_engine.chat_system_prompt(None),
            chat_engine.CHAT_SYSTEM_PROMPT)

    def test_history_is_sent_to_the_model(self):
        chat_fn, calls = fake_chat_fn([{"content": "first"}, {"content": "second"}])
        self._turn(chat_fn, "one")
        self._turn(chat_fn, "two")
        # The second turn's hydrated history: the first turn's user +
        # assistant messages, then the new user message.
        roles = [m["role"] for m in calls["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])
        self.assertEqual(calls["messages"][-1]["content"], "two")

    def test_empty_model_response_still_stores_assistant_message(self):
        chat_fn, _ = fake_chat_fn([{"content": ""}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "")
        messages = self.store.list_messages(self.chat["id"])
        self.assertEqual(messages[-1]["role"], "assistant")

    def test_model_and_base_url_come_from_settings(self):
        seen = {}

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            seen["base_url"] = base_url
            seen["model"] = model
            return {"content": "ok"}

        self._turn(chat_fn)
        self.assertEqual(seen["base_url"], "http://127.0.0.1:8080/v1")
        self.assertEqual(seen["model"], "test-model")

    def test_set_mode_callable_receives_the_expected_sequence(self):
        """A provided ``set_mode`` sees the phase sequence the client
        would see: thinking before every model call, executing per
        executed call. The default (no ``set_mode``) is covered by every
        other call site in this suite (they pass none)."""
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "write_file",
                              "arguments":
                                  '{"path": "p.txt", "content": "x"}'}},
            ]},
            {"content": "done"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        modes = []
        self._turn(chat_fn, set_mode=modes.append)
        self.assertEqual(modes, ["thinking", "executing", "thinking"])

    def test_api_key_defaults_to_environment(self):
        """Only ``RALPH_API_KEY`` is read; empty when unset."""
        from chat_engine.context import api_key_from_env
        os.environ["RALPH_API_KEY"] = "env-key"
        try:
            self.assertEqual(api_key_from_env(), "env-key")
            # Provider-specific key vars set in the environment are
            # ignored: the old fallbacks are gone.
            os.environ["OPENAI_API_KEY"] = "openai-key"
            os.environ["ANTHROPIC_API_KEY"] = "anthropic-key"
            self.assertEqual(api_key_from_env(), "env-key")
            del os.environ["OPENAI_API_KEY"]
            del os.environ["ANTHROPIC_API_KEY"]
        finally:
            del os.environ["RALPH_API_KEY"]
        # Unset -> empty string, even with the other key vars set.
        os.environ["OPENAI_API_KEY"] = "openai-key"
        os.environ["ANTHROPIC_API_KEY"] = "anthropic-key"
        try:
            self.assertEqual(api_key_from_env(), "")
        finally:
            del os.environ["OPENAI_API_KEY"]
            del os.environ["ANTHROPIC_API_KEY"]
        # The turn itself passes the resolved env key through.
        os.environ["RALPH_API_KEY"] = "env-key"
        try:
            seen = {}

            def chat_fn(base_url, api_key, model, messages, **kwargs):
                seen["api_key"] = api_key
                return {"content": "ok"}

            self._turn(chat_fn)
            self.assertEqual(seen["api_key"], "env-key")
        finally:
            del os.environ["RALPH_API_KEY"]


if __name__ == "__main__":
    unittest.main()
