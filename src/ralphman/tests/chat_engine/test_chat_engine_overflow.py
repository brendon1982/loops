#!/usr/bin/env python3
"""Context-overflow detection tests for the chat engine's turn loop.

The turn never sends a request that provably exceeds the context
window: the pre-flight estimate (the last observed prompt plus the
content appended since, vs. the hard cliff ``contextWindow -
max_tokens``) fails the turn with the legible
``ContextOverflow`` message BEFORE any model call, and a provider
context-exceeded 400 becomes the same failure via the reactive catch.
No automatic recovery is attempted and the stored transcript is never
touched (the UI contract: the user sees the full transcript).

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_overflow -v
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
from ralphman.chat_engine.overflow_guard import ContextOverflow  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)

from ralphman.shared.context_overflow import CONTEXT_EXCEEDED_FAILURE_TEXT  # noqa: E402

#: The turn's response cap and the resulting budget arithmetic:
#: the nudge line is 128000 - 16384 - 512 = 111104 and the hard cliff
#: is 128000 - 16384 = 111616.
DEFAULT_CAP = 16384
CLIFF = SETTINGS["contextWindow"] - DEFAULT_CAP


def _usage(prompt_tokens, completion_tokens=10):
    return {"prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens}


class ChatEngineOverflowTest(ChatEngineTestCase):

    def test_preflight_over_budget_ends_turn_without_model_call(self):
        # The overflow is scripted via the usage: call 1 reports usable
        # usage OVER the cliff (111616) — the call is sent (the
        # estimate had no anchor when the pre-flight ran), and the
        # observation sets the anchor. The next iteration's pre-flight
        # now has an anchor over the cliff and must refuse before the
        # second call — the turn fails legibly. (A realistic crossing
        # is a growth past the cliff; the guard is per-turn, so a
        # previous turn's usage never anchors this one's estimate.)
        responses = [
            {"content": "", "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "read_file",
                              "arguments": '{"path": "missing.txt"}'}},
            ], "usage": _usage(CLIFF + 1)},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        # The second call is over budget: the turn raises before the
        # fake is invoked a second time.
        with self.assertRaises(ContextOverflow) as caught:
            self._turn(chat_fn, text="hello", max_tokens=DEFAULT_CAP)
        self.assertEqual(str(caught.exception),
                         CONTEXT_EXCEEDED_FAILURE_TEXT)
        self.assertEqual(calls["count"], 1)
        # The stored transcript is intact: the turn persisted its user
        # row, the announced-call assistant row, and the batch's tool
        # result — the refusal lands before any SECOND call, never
        # before the rows the first call's batch already persisted.
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["content"] for m in stored
                          if m["role"] == "user"], ["hello"])
        self.assertEqual([m["content"] for m in stored
                          if m["role"] == "assistant"], [""])
        self.assertEqual([m["tool_call_id"] for m in stored
                          if m["role"] == "tool"], ["c1"])

    def test_context_400_converts_to_legible_failure(self):
        # The estimate was wrong (or unusable): the provider still
        # rejects the first request as context-exceeded. The reactive
        # catch converts the raw 400 into the same legible failure;
        # the stored transcript is untouched.
        def failing(base_url, api_key, model, messages, **kwargs):
            raise RuntimeError(
                "HTTP 400 from /chat/completions: this model's maximum "
                "context length is 128000, but you have sent 130000 "
                "tokens — please reduce the length of the prompt")

        with self.assertRaises(ContextOverflow) as caught:
            self._turn(failing, text="hello")
        self.assertEqual(str(caught.exception),
                         CONTEXT_EXCEEDED_FAILURE_TEXT)
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["content"] for m in stored
                          if m["role"] == "user"], ["hello"])
        self.assertEqual([m for m in stored if m["role"] == "assistant"],
                         [])

    def test_non_context_400_propagates_untouched(self):
        # A 400 WITHOUT a context signature is not the engine's to
        # relabel: it propagates untouched (no ContextOverflow).
        exc = RuntimeError(
            "HTTP 400 from /chat/completions: invalid api key")

        def failing(base_url, api_key, model, messages, **kwargs):
            raise exc

        with self.assertRaises(RuntimeError) as caught:
            self._turn(failing, text="hello")
        self.assertIs(caught.exception, exc)

    def test_no_preflight_without_cap_or_window(self):
        # Without a per-turn cap the hard cliff is unresolvable: the
        # pre-flight is skipped even at extreme usage, and the call
        # goes out (the reactive catch still covers it).
        usage = _usage(999999)
        chat_fn, calls = fake_chat_fn([{"content": "done",
                                        "usage": usage}])
        result = self._turn(chat_fn, text="hello", max_tokens=None)
        self.assertEqual(result["reply"], "done")
        self.assertEqual(calls["count"], 1)


if __name__ == "__main__":
    unittest.main()
