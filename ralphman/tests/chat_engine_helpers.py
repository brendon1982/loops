#!/usr/bin/env python3
"""Shared helpers for the chat engine test modules.

Split out of the former ``test_chat_engine.py`` (goal: split by area).
The model is faked via the ``chat_fn`` injection point; tool execution
uses the real chat tool registry (``tools.chat_support.chat_registry``) against a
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

try:
    import paths  # sandboxable runtime paths (tests redirect the store)
except ImportError:  # ralphman/ itself on sys.path (server layout)
    import ralphman.paths as paths  # type: ignore


def sandbox_board_file(testcase):
    """Redirect ``paths.BOARD_DB_FILE`` into the test's tmpdir.

    Board tools dispatched from chat turns receive the server board
    path explicitly (so they stay server-scoped regardless of the
    chat's file scope); tests that seed a board for a turn must point
    that path at their throwaway dir. Returns a stop callable the
    caller must invoke in ``tearDown``.
    """
    original = paths.BOARD_DB_FILE
    sandboxed = os.path.join(testcase.tmpdir, "server-board.db")
    paths.BOARD_DB_FILE = sandboxed

    def restore():
        paths.BOARD_DB_FILE = original

    return restore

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


def _patch_chat_store(module, store):
    """Point ``module.get_chat_store`` at ``store`` for the duration.

    Returns the started ``unittest.mock.patch`` object; the caller must
    ``.stop()`` it in ``tearDown``.
    """
    import unittest.mock

    patcher = unittest.mock.patch.object(module, "get_chat_store",
                                         return_value=store)
    patcher.start()
    return patcher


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
        # Some tool paths (e.g. the chat_rename helper in chat_api)
        # resolve the store through ``paths.get_chat_store()``; without
        # this they would construct a store against the *live* data
        # dir (a leaked flush thread and a real-data read).
        self._paths_patch = _patch_chat_store(paths, self.store)
        # Board tools dispatched from turns get the server board path;
        # sandbox it into the tmpdir so no test can reach the live
        # data dir through that kwarg.
        self._restore_board_file = sandbox_board_file(self)
        self.chat = self.store.create_chat("Engine")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def tearDown(self):
        self._paths_patch.stop()
        self._restore_board_file()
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
