#!/usr/bin/env python3
"""Turn-handling tests for the chat engine (ralphman/chat_engine.py):
plain replies, usage persistence, context_usage events, system prompt
resolution, history hydration, and settings plumbing.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.test_chat_engine_turn -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chat_engine  # noqa: E402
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
        """Goal 47: usage from the model call is persisted on the message."""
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
        """Goal 47: a fake without usage stores no usage key at all."""
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        self._turn(chat_fn)
        messages = self.store.list_messages(self.chat["id"])
        assistant = [m for m in messages if m["role"] == "assistant"][0]
        self.assertNotIn("usage", assistant)

    def test_context_usage_event_after_each_model_call(self):
        """Goal 48: every model call with usage publishes context_usage."""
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
        """Goal 48: the window comes from the settings dict."""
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

    def test_no_context_usage_event_without_usage(self):
        """Goal 48: a fake without usage publishes nothing."""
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
        # The configured prompt leads; the chat context line (goal 5)
        # is appended after it.
        self.assertTrue(calls["messages"][0]["content"].startswith(
            "You are a pirate."))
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

    def test_system_prompt_mentions_compact_tool(self):
        # Goal F4: the compact-tool note rides on every system message,
        # even a user-configured prompt, so the model always knows the
        # tool exists (the user-initiated "compact this conversation"
        # path). The configured prompt must still lead the message.
        settings = dict(SETTINGS, chatSystemPrompt="Answer in French.")
        chat = self.store.create_chat("Compact note")
        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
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
        system = calls["messages"][0]["content"]
        self.assertTrue(system.startswith("Answer in French."))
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
        # The configured prompt leads; the chat context line (goal 5)
        # is appended after it.
        self.assertTrue(calls["messages"][0]["content"].startswith(
            "Answer in French."))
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

    def test_api_key_defaults_to_environment(self):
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