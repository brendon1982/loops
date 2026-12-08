#!/usr/bin/env python3
"""Unit tests for the chat engine (ralphman/chat_engine.py).

The model is faked via the ``chat_fn`` injection point; tool execution
uses the real tools registry against a temporary workspace.

Run with:  python -m unittest ralphman.tests.test_chat_engine -v
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import chat_engine  # noqa: E402
from chats import ChatStore  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "maxIterations": 100,
    "maxSteps": 250,
    "progressSteps": 5,
    "commandTimeout": 120,
    "maxOutput": 102400,
    "interval": 1,
    "verbose": True,
}


def fake_chat_fn(responses):
    """Build a chat_fn that returns the given responses in order."""
    calls = {"count": 0, "messages": []}

    def chat_fn(base_url, api_key, model, messages):
        calls["count"] += 1
        calls["messages"] = messages
        return responses[min(calls["count"] - 1, len(responses) - 1)]

    return chat_fn, calls


class ChatEngineTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("Engine")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _turn(self, chat_fn, text="hello"):
        return chat_engine.run_chat_turn(
            store=self.store,
            chat_id=self.chat["id"],
            user_text=text,
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=self.shell,
            shell_kind=self.shell_kind,
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )

    def test_plain_reply_is_stored(self):
        chat_fn, _ = fake_chat_fn([{"content": "hi there"}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "hi there")
        messages = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["role"] for m in messages],
                         ["user", "assistant"])
        self.assertEqual(messages[0]["content"], "hello")
        self.assertEqual(messages[1]["content"], "hi there")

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
        self.assertEqual(calls["messages"][0]["content"], "You are a pirate.")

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
        self.assertEqual(calls["messages"][0]["content"], "Answer in French.")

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
        roles = [m["role"] for m in calls["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "user"])

    def test_tool_call_is_executed_and_appended(self):
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "write_file",
                             "arguments": '{"path": "note.txt", "content": "hi"}'},
            }]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        messages = self.store.list_messages(self.chat["id"])
        roles = [m["role"] for m in messages]
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant"])
        tool_message = messages[2]
        self.assertEqual(tool_message["tool_call_id"], "call1")
        with open(os.path.join(self.tmpdir, "note.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hi")
        # The tool result must be sent back to the model.
        tool_sent = [m for m in calls["messages"] if m["role"] == "tool"]
        self.assertEqual(len(tool_sent), 1)

    def test_tool_rounds_are_not_limited(self):
        # The chat must not cap the number of tool-call rounds: a turn with
        # more than the old limit (8) of tool rounds must still complete.
        rounds = 20
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call%d" % i,
                "type": "function",
                "function": {"name": "read_file",
                             "arguments": '{"path": "missing.txt"}'},
            }]} for i in range(rounds)
        ] + [{"content": "finally done"}]
        chat_fn, calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "finally done")
        self.assertEqual(calls["count"], rounds + 1)
        messages = self.store.list_messages(self.chat["id"])
        tool_messages = [m for m in messages if m["role"] == "tool"]
        self.assertEqual(len(tool_messages), rounds)

    def test_invalid_tool_arguments_produce_error_result(self):
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1",
                "type": "function",
                "function": {"name": "read_file", "arguments": "not json"},
            }]},
            {"content": "sorry"},
        ]
        chat_fn, _ = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "sorry")
        messages = self.store.list_messages(self.chat["id"])
        self.assertIn("not valid JSON", messages[2]["content"])

    def test_empty_model_response_still_stores_assistant_message(self):
        chat_fn, _ = fake_chat_fn([{"content": ""}])
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "")
        messages = self.store.list_messages(self.chat["id"])
        self.assertEqual(messages[-1]["role"], "assistant")

    def test_model_and_base_url_come_from_settings(self):
        seen = {}

        def chat_fn(base_url, api_key, model, messages):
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

            def chat_fn(base_url, api_key, model, messages):
                seen["api_key"] = api_key
                return {"content": "ok"}

            self._turn(chat_fn)
            self.assertEqual(seen["api_key"], "env-key")
        finally:
            del os.environ["RALPH_API_KEY"]


if __name__ == "__main__":
    unittest.main()