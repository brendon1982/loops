#!/usr/bin/env python3
"""Shared helpers for the chat engine test modules.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
The model is faked via the ``chat_fn`` injection point; tool execution
uses the real chat tool registry (``tools.chat_registry``) against a
temporary workspace.
"""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import chat_engine  # noqa: E402,F401  (re-exported for the test modules)
from chats import ChatStore  # noqa: E402,F401  (re-exported for the test modules)

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "maxIterations": 100,
    "maxSteps": 250,
    "progressSteps": 5,
    "commandTimeout": 120,
    "maxOutput": 102400,
    "contextWindow": 128000,
    "interval": 1,
    "verbose": True,
}


#: Subprocess poll interval for tests. Production uses 0.25s; tests run
#: fake chat functions and instant tool calls, so a small value keeps the
#: suite fast without changing what is asserted.
TEST_POLL_INTERVAL = 0.01


def fake_chat_fn(responses):
    """Build a chat_fn that returns the given responses in order."""
    calls = {"count": 0, "messages": [], "all_messages": []}

    def chat_fn(base_url, api_key, model, messages, **kwargs):
        calls["count"] += 1
        # Snapshot: the engine mutates the list between calls.
        calls["messages"] = list(messages)
        calls["all_messages"].append(list(messages))
        return responses[min(calls["count"] - 1, len(responses) - 1)]

    return chat_fn, calls


class ChatEngineTestCase(unittest.TestCase):
    """Shared harness: throwaway workspace + chat store + turn helper."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("Engine")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _turn(self, chat_fn, text="hello", **overrides):
        kwargs = {
            "store": self.store,
            "chat_id": self.chat["id"],
            "user_text": text,
            "settings": SETTINGS,
            "workspace": self.tmpdir,
            "shell": self.shell,
            "shell_kind": self.shell_kind,
            "command_timeout": 30,
            "max_output": 102400,
            "chat_fn": chat_fn,
            # Tests use fake chat_fn and instant tool calls, so the
            # production subprocess poll cadence only adds latency.
            "poll_interval": TEST_POLL_INTERVAL,
        }
        kwargs.update(overrides)
        return chat_engine.run_chat_turn(**kwargs)