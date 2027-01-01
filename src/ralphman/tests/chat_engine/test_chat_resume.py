#!/usr/bin/env python3
"""Tests for the chat-engine resume pieces.

Two behaviours are covered:

* **Resume entry point** (``chat_api.resume_chat_turn``): a turn that
  starts from persisted history ending in a dispatcher-appended tool
  pair (assistant message with the copied watch call + its tool
  result), with no new user text. The model sees the tool result and
  the turn completes normally.
* **Watch parking** (watch parking): a watch tool call parks the turn —
  the assistant message carrying the call is persisted with NO tool
  result, no second model call runs, and the turn completes with
  ``parked=True``. While the call dangles, ``chat_api.send_chat_message``
  enqueues the user message (the busy path; the dispatcher defers the
  drain while parked); once the dispatcher-appended result lands the
  queued message dispatches. The placeholder machinery is deleted.

The model is faked via the ``chat_fn`` injection point; the board
store is a real ``BoardStore`` (template-backed) so the pending
subscription lookup is real.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_resume -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))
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


import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
from ralphman.chat_support import chat_classifier  # noqa: E402
import ralphman.chat_engine as chat_engine  # noqa: E402
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from ralphman.chat_support import turns as turn_manager_module  # noqa: E402
from db_template import BoardTemplateMixin  # noqa: E402
from paths_snapshot import (  # noqa: E402
    restore_paths,
    snapshot_paths,
)
from tools.feature_board import watch_support  # noqa: E402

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


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]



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
        self._paths_saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp()
        from ralphman.chats import ChatStore
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"))
        self.chat = self.store.create_chat("Resume")
        self.shell = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
        self.shell_kind = "posix" if os.name != "nt" else "cmd"

    def tearDown(self):
        self.store.close()
        restore_paths(self._paths_saved)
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
                         "arguments": '{"goal_id": "g1", "until": "done"}'},
        }]
        self.store.add_message(self.chat["id"], "assistant", "",
                               tool_calls=tool_calls)
        self.store.add_message(self.chat["id"], "tool",
                               "Watch fired: goal reached 'done'.",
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
        self._paths_saved = snapshot_paths()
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
        restore_paths(self._paths_saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_resume_turn_runs_engine_over_persisted_history(self):
        store = paths.get_chat_store()
        chat_id = store.create_chat("Resume")["id"]
        call_id = "watch_cafe"
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": '{"goal_id": "g9", "until": "any"}'},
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


class WatchParkingTest(BoardTemplateMixin, unittest.TestCase):
    """Watch parking: the engine parks on a watch call; sends queue."""

    def setUp(self):
        super().setUp()
        self._paths_saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp()
        paths.configure(root=self.tmpdir,
                        data_dir=os.path.join(self.tmpdir, "data"),
                        journal_mode="OFF")
        # The engine's watch tool resolves the board store through
        # ``paths``: point it at this test's template-backed board
        # store (the documented replacement seam).
        paths.board_store = self.store
        # The engine's tool dispatch resolves the board store from
        # ``<workspace>/ralphman/data/board.db`` (the same convention
        # as ``test_chat_engine_tools.py``): build the board store
        # there so the real ``goal_watch`` registration lands in the
        # database the test asserts against.
        from ralphman.board import BoardStore
        board_dir = os.path.join(self.tmpdir, "ralphman", "data")
        os.makedirs(board_dir, exist_ok=True)
        self.engine_workspace = self.tmpdir
        board_db = os.path.join(board_dir, "board.db")
        self.store = BoardStore(board_db, journal_mode="OFF")
        paths.board_store = self.store
        # Chat-tool dispatch also passes the server board path
        # explicitly (so board tools stay server-scoped under a chat's
        # file scope); point that path at this test's board too, or the
        # registration lands in a database the test never asserts on.
        paths.BOARD_DB_FILE = board_db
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
        # The dispatcher's armed set is module state: a parked send
        # arms the chat, and the hook's registration is manager state
        # cleared above — empty the set so this test's arming cannot
        # suppress a later test's (same discipline as
        # ``queue_dispatch_helpers.QueueDispatchTest.tearDown``).
        from ralphman.queue_dispatch import _armed
        _armed.clear()
        if paths.chat_store is not None:
            paths.chat_store.close()
        # Restore every paths global this test overrode (configure(),
        # BOARD_DB_FILE, board_store). Restore directly rather than via
        # configure(): a rebuild would lazily recreate a store against
        # the dir about to be deleted and leak its flush thread.
        restore_paths(self._paths_saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_card(self, title="Ship the widget") -> dict:
        return self.store.create_card(title, column="wip", feature_id=_fid(self.store))

    def subscribe(self, chat_id, kind, target_id, condition=None):
        sub_id, error = watch_support.register_subscription(
            self.store, chat_id, kind, target_id, condition)
        self.assertIsNone(error)
        return sub_id

    def append_dangling_watch_call(self, chat_id, call_id="watch_dangle",
                                   goal_id="g"):
        """Persist an assistant message with an unmatched watch call."""
        return self._append_dangling_call(chat_id, call_id, "goal_watch",
                                          {"goal_id": goal_id,
                                           "until": "done"})

    def _append_dangling_call(self, chat_id, call_id, tool_name,
                              arguments):
        """Persist an assistant message with one unmatched tool call."""
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": tool_name,
                         "arguments": json.dumps(arguments)},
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
            workspace=self.engine_workspace,
            shell=["sh", "-c"] if os.name != "nt" else ["cmd", "/c"],
            shell_kind="posix" if os.name != "nt" else "cmd",
            command_timeout=30,
            max_output=102400,
            chat_fn=chat_fn,
        )

    # -- tests -------------------------------------------------------------

    def test_watch_call_parks_the_turn(self):
        # The engine parks on the watch call: the assistant message
        # carrying the call is persisted, NO tool result is appended,
        # no second model call runs, and the turn completes with
        # ``parked=True``. The subscription registers for real.
        chat_id = self.chat_store.create_chat("Watch")["id"]
        card = self.make_card(title="Ship the widget")
        call_id = "watch_park01"
        tool_calls = [{
            "id": call_id,
            "type": "function",
            "function": {"name": "goal_watch",
                         "arguments": json.dumps(
                             {"goal_id": card["id"], "until": "done"})},
        }]

        chat_fn, calls = fake_chat_fn([{"content": "watching",
                                        "tool_calls": tool_calls}])
        result = self._engine_turn(chat_fn, chat_id, text="watch this")

        self.assertEqual(result["parked"], True)
        self.assertEqual(result["reply"], "")
        # Exactly one model call: the turn ended without a second one.
        self.assertEqual(calls["count"], 1)
        # The assistant message with the call is stored; no tool result.
        stored = self.chat_store.list_messages(chat_id)
        self.assertEqual([m["role"] for m in stored],
                         ["user", "assistant"])
        self.assertEqual(stored[1]["tool_calls"][0]["id"], call_id)
        # The subscription registered against the real board store.
        with self.store._board() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT * FROM watch_subscriptions WHERE chat_id = ?",
                (chat_id,)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(dict(rows[0])["target_id"], card["id"])

    def test_send_message_enqueues_while_watch_pending(self):
        # A dangling watch call sends the message down the busy path:
        # the row joins the queue (never wedged between the call and
        # its result) and NO turn is spawned — the dispatcher's watch
        # guard defers the drain until the watch fires or is cancelled.
        chat_id = self.chat_store.create_chat("Watch")["id"]
        card = self.make_card(title="Ship the widget")
        self.append_dangling_watch_call(chat_id, goal_id=card["id"])

        chat_api.send_chat_message(chat_id, "hello")

        queued = self.chat_store.list_queued(chat_id)
        self.assertEqual([item["text"] for item in queued], ["hello"])
        # No turn was started for the chat.
        self.assertFalse(
            turn_manager_module.manager.is_running(chat_id))

    def test_send_message_succeeds_after_result_lands(self):
        # A parked send enqueues and defers; once the dispatcher-
        # appended result answers the dangling call and a turn
        # completes, the queued message dispatches.
        chat_id = self.chat_store.create_chat("Watch")["id"]
        call_id = self.append_dangling_watch_call(chat_id)
        chat_api.send_chat_message(chat_id, "hello")
        self.assertEqual(
            [item["text"] for item in self.chat_store.list_queued(chat_id)],
            ["hello"])

        self.chat_store.add_message(chat_id, "tool", "Watch fired.",
                                    tool_call_id=call_id)

        seen = {}

        def fake_turn(*, store, chat_id, user_text, **kwargs):
            seen["user_text"] = user_text
            store.add_message(chat_id, "assistant", "noted")
            return {"reply": "noted"}

        chat_api.chat_engine.run_chat_turn = fake_turn
        # Drain the queue exactly as the completion hook does (the
        # parked send armed it). The spawn is faked at the same seam
        # the hook's spawn rides (``_spawn_turn``): one dispatched
        # turn carrying "hello" — the batch's records, never None.
        spawned = []

        def fake_spawn(chat_id_, store_, items):
            spawned.append([item["text"] for item in items])

        from ralphman.queue_dispatch import dispatch_queued
        self.assertTrue(dispatch_queued(self.chat_store, chat_id,
                                        fake_spawn))
        self.assertEqual(spawned, [["hello"]])
        self.assertEqual(self.chat_store.list_queued(chat_id), [])
        self.assertIsNone(seen.get("user_text"))

    def test_get_chat_reports_watch_pending_flag(self):
        # The server-provided UI flag: ``watchPending`` is True while a
        # watch call dangles, False once the result lands.
        chat_id = self.chat_store.create_chat("Watch")["id"]
        self.assertFalse(chat_api.get_chat(chat_id)["watchPending"])
        call_id = self.append_dangling_watch_call(chat_id)
        self.assertTrue(chat_api.get_chat(chat_id)["watchPending"])
        self.chat_store.add_message(chat_id, "tool", "Watch fired.",
                                    tool_call_id=call_id)
        self.assertFalse(chat_api.get_chat(chat_id)["watchPending"])

    def test_get_chat_reports_parked_flag_for_subagent_call(self):
        # The flag is the parkable set, not the watch family: a
        # dangling subagent call parks the chat the same way a watch
        # does (the UI's waiting banner and stop affordances are
        # family-neutral), and the delivered result clears it.
        chat_id = self.chat_store.create_chat("Parked on a subagent")["id"]
        self.assertFalse(chat_api.get_chat(chat_id)["watchPending"])
        call_id = self._append_dangling_call(
            chat_id, "sub_dangle", "subagent", {"brief": "Audit it."})
        self.assertTrue(chat_api.get_chat(chat_id)["watchPending"])
        self.chat_store.add_message(chat_id, "tool", "Subagent digest.",
                                    tool_call_id=call_id)
        self.assertFalse(chat_api.get_chat(chat_id)["watchPending"])

    def test_matched_pair_is_not_parked(self):
        # A history whose watch call is already answered is not parked:
        # the user path is unblocked and no placeholder is injected.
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
