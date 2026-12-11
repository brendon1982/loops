#!/usr/bin/env python3
"""Tests for the Goal 30 chat-engine pieces.

Two behaviours are covered:

* **Resume entry point** (``chat_api.resume_chat_turn``): a turn that
  starts from persisted history ending in a dispatcher-appended tool
  pair (assistant message with the copied watch call + its tool
  result), with no new user text. The model sees the tool result and
  the turn completes normally.
* **Placeholder injection** (``chat_engine`` user path): when a turn
  starts and the *last* assistant message has a dangling tool call, a
  synthetic ``tool`` result is persisted immediately after that
  assistant message — before the user message — with the settled
  wording (subscription id, target, condition, do-not-re-register).

The model is faked via the ``chat_fn`` injection point; the board
store is a real ``BoardStore`` (template-backed) so the pending
subscription lookup is real.

Run with:  python -m unittest ralphman.tests.test_chat_resume -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chat_api  # noqa: E402
import chat_classifier  # noqa: E402
import chat_engine  # noqa: E402
import paths  # noqa: E402
import turns as turn_manager_module  # noqa: E402
from db_template import BoardTemplateMixin  # noqa: E402
from tools import watch_support  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "commandTimeout": 120,
    "maxOutput": 102400,
    "maxTokens": 1024,
    "pollInterval": 0.01,
    "killGraceTimeout": 1,
    "taskkillTimeout": 1,
    "maxWriteSize": 1024,
    "maxEditHunks": 10,
    "boardQueryLimit": 100,
    "boardSearchLimit": 100,
}


def fake_chat_fn(responses):
    """Build a chat_fn that returns the given responses in order."""
    calls = {"count": 0, "messages": []}

    def chat_fn(base_url, api_key, model, messages, **kwargs):
        calls["count"] += 1
        calls["messages"] = messages
        return responses[min(calls["count"] - 1, len(responses) - 1)]

    return chat_fn, calls


def wait_until(predicate, timeout=5.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class EngineResumeTest(unittest.TestCase):
    """The engine-level resume path: history ending in a tool pair."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        from chats import ChatStore
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("Resume")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _turn(self, chat_fn, **overrides):
        kwargs = {
            "store": self.store,
            "chat_id": self.chat["id"],
            "user_text": None,
            "settings": SETTINGS,
            "workspace": self.tmpdir,
            "shell": self.shell,
            "shell_kind": self.shell_kind,
            "command_timeout": 30,
            "max_output": 102400,
            "chat_fn": chat_fn,
        }
        kwargs.update(overrides)
        return chat_engine.run_chat_turn(**kwargs)

    def test_resume_from_tool_pair_runs_without_user_text(self):
        # The dispatcher-appended pair: an assistant message carrying
        # the copied watch call, then its tool result.
        call_id = "watch_deadbeef"
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": '{"goal_id": "goal-1", "until": "done"}'},
        }]
        self.store.add_message(self.chat["id"], "assistant", "",
                               tool_calls=tool_calls)
        self.store.add_message(self.chat["id"], "tool",
                               "Watch fired: goal goal-1 reached 'done'.",
                               tool_call_id=call_id)

        chat_fn, calls = fake_chat_fn([{"content": "The goal is done."}])
        result = self._turn(chat_fn)

        self.assertEqual(result["reply"], "The goal is done.")
        # The model saw the persisted tool result (no user text).
        roles = [m["role"] for m in calls["messages"]]
        self.assertEqual(roles, ["system", "assistant", "tool"])
        self.assertEqual(calls["messages"][2]["tool_call_id"], call_id)
        self.assertIn("Watch fired", calls["messages"][2]["content"])
        # The turn completed normally: the reply is stored.
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["role"] for m in stored],
                         ["assistant", "tool", "assistant"])
        self.assertEqual(stored[-1]["content"], "The goal is done.")


class ApiResumeTest(unittest.TestCase):
    """``chat_api.resume_chat_turn``: the dispatcher's entry point."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        paths.configure(root=self.tmpdir,
                        data_dir=os.path.join(self.tmpdir, "data"),
                        journal_mode="OFF")
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None

    def tearDown(self):
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        chat_classifier._test_chat_fn = self._orig_classify_fn
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_resume_turn_runs_engine_over_persisted_history(self):
        store = paths.get_chat_store()
        chat_id = store.create_chat("Resume")["id"]
        call_id = "watch_cafe"
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": '{"goal_id": "goal-9", "until": "any"}'},
        }]
        store.add_message(chat_id, "assistant", "", tool_calls=tool_calls)
        store.add_message(chat_id, "tool", "Watch fired.", tool_call_id=call_id)

        seen = {}

        def fake_turn(*, store, chat_id, user_text, **kwargs):
            seen["user_text"] = user_text
            seen["messages"] = chat_engine.build_chat_messages(
                store.list_messages(chat_id))
            store.add_message(chat_id, "assistant", "noted")
            return {"reply": "noted"}

        chat_api.chat_engine.run_chat_turn = fake_turn
        chat_api.resume_chat_turn(chat_id)
        self.assertTrue(wait_until(
            lambda: not turn_manager_module.manager.is_running(chat_id)))

        # No user text: the engine ran from the persisted history only.
        self.assertIsNone(seen["user_text"])
        roles = [m["role"] for m in seen["messages"]]
        self.assertEqual(roles, ["system", "assistant", "tool"])
        stored = store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["assistant", "tool", "assistant"])


class PlaceholderInjectionTest(BoardTemplateMixin, unittest.TestCase):
    """The user path: dangling watch call + user message -> placeholder."""

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        paths.configure(root=self.tmpdir,
                        data_dir=os.path.join(self.tmpdir, "data"),
                        journal_mode="OFF")
        # The engine's placeholder lookup resolves the board store
        # through ``paths``: point it at this test's template-backed
        # board store (the documented replacement seam).
        paths.board_store = self.store
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None
        self.chat_store = paths.get_chat_store()

    def tearDown(self):
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        chat_classifier._test_chat_fn = self._orig_classify_fn
        turn_manager_module.manager.cancel_all()
        turn_manager_module.manager.wait_all(timeout=5.0)
        turn_manager_module.manager._turns.clear()
        turn_manager_module.manager._completions.clear()
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_card(self, title="Ship the widget") -> dict:
        return self.store.create_card(title, column="wip")

    def subscribe(self, chat_id, kind, target_id, condition=None):
        sub_id, error = watch_support.register_subscription(
            self.store, chat_id, kind, target_id, condition)
        self.assertIsNone(error)
        return sub_id

    def append_dangling_watch_call(self, chat_id, call_id="watch_dangle"):
        """Persist an assistant message with an unmatched watch call."""
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": '{"goal_id": "g", "until": "done"}'},
        }]
        self.chat_store.add_message(chat_id, "assistant", "",
                                    tool_calls=tool_calls)
        return call_id

    def _engine_turn(self, chat_fn, chat_id, text="unrelated question"):
        return chat_engine.run_chat_turn(
            store=self.chat_store,
            chat_id=chat_id,
            user_text=text,
            settings=SETTINGS,
            workspace=self.tmpdir,
            shell=["sh", "-c"] if os.name != "nt" else ["cmd", "/c"],
            shell_kind="posix" if os.name != "nt" else "cmd",
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )

    # -- tests -------------------------------------------------------------

    def test_placeholder_is_inserted_before_the_user_message(self):
        chat_id = self.chat_store.create_chat("Watch")["id"]
        card = self.make_card()
        self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.append_dangling_watch_call(chat_id)

        chat_fn, calls = fake_chat_fn([{"content": "Sure thing."}])
        result = self._engine_turn(chat_fn, chat_id)
        self.assertEqual(result["reply"], "Sure thing.")

        # Strict ordering: the placeholder tool result directly follows
        # the assistant message carrying the call, before the user text.
        stored = self.chat_store.list_messages(chat_id)
        roles = [m["role"] for m in stored]
        self.assertEqual(roles[:4],
                         ["assistant", "tool", "user", "assistant"])
        self.assertEqual(stored[1]["tool_call_id"], call_id)
        # The model saw the same ordering: the placeholder result
        # directly follows the assistant message carrying the call.
        sent = calls["messages"]
        self.assertEqual([m["role"] for m in sent[:3]],
                         ["system", "assistant", "tool"])
        self.assertEqual(sent[2]["tool_call_id"], call_id)
        self.assertIn("Do not register this watch again.",
                      sent[2]["content"])

    def test_placeholder_wording(self):
        chat_id = self.chat_store.create_chat("Watch")["id"]
        card = self.make_card(title="Ship the widget")
        sub_id = self.subscribe(chat_id, "goal", card["id"], "done")
        self.append_dangling_watch_call(chat_id)

        chat_fn, _ = fake_chat_fn([{"content": "ok"}])
        self._engine_turn(chat_fn, chat_id)

        stored = self.chat_store.list_messages(chat_id)
        placeholder = stored[1]["content"]
        # Subscription id, target kind, title, condition, and the
        # do-not-re-register instruction.
        self.assertIn("subscription #%s" % sub_id, placeholder)
        self.assertIn('goal "Ship the widget"', placeholder)
        self.assertIn("waiting for done", placeholder)
        self.assertIn("Do not register this watch again.", placeholder)

    def test_no_dangling_tool_calls_in_hydrated_history(self):
        chat_id = self.chat_store.create_chat("Watch")["id"]
        card = self.make_card()
        self.subscribe(chat_id, "goal", card["id"], "done")
        self.append_dangling_watch_call(chat_id)

        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._engine_turn(chat_fn, chat_id)

        # Every tool_calls entry in the hydrated history has a matching
        # tool result immediately after the assistant message.
        messages = calls["messages"]
        for index, message in enumerate(messages):
            for call in message.get("tool_calls") or []:
                self.assertTrue(index + 1 < len(messages),
                                "tool call has no result after it")
                following = messages[index + 1]
                self.assertEqual(following["role"], "tool")
                self.assertEqual(following["tool_call_id"], call["id"])

    def test_no_placeholder_without_pending_subscription(self):
        # A dangling call with no pending subscription is left alone:
        # the user message follows the assistant message directly.
        chat_id = self.chat_store.create_chat("Watch")["id"]
        self.append_dangling_watch_call(chat_id)

        chat_fn, calls = fake_chat_fn([{"content": "ok"}])
        self._engine_turn(chat_fn, chat_id)

        stored = self.chat_store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["assistant", "user", "assistant"])

    def test_matched_pair_is_not_replaced(self):
        # A history ending in a *matched* pair gets no placeholder.
        chat_id = self.chat_store.create_chat("Watch")["id"]
        card = self.make_card()
        self.subscribe(chat_id, "goal", card["id"], "done")
        call_id = self.append_dangling_watch_call(chat_id)
        self.chat_store.add_message(chat_id, "tool", "already answered",
                                    tool_call_id=call_id)

        chat_fn, _ = fake_chat_fn([{"content": "ok"}])
        self._engine_turn(chat_fn, chat_id)

        stored = self.chat_store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["assistant", "tool", "user", "assistant"])
        self.assertEqual(stored[1]["content"], "already answered")


if __name__ == "__main__":
    unittest.main()