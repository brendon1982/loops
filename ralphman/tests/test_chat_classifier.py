#!/usr/bin/env python3
"""Tests for the chat auto-classifier (goal 2).

Covers the trigger point (``chat_api.send_chat_message``'s worker calls
``chat_classifier.maybe_classify_chat`` after a successful turn), the
once-per-chat guard (the ``classified`` DB column plus the
default-title check), the rename path (goal 1's shared helper: store
rename + ``chat_updated`` SSE event) and the failure behaviour (title
unchanged, claim released so a later turn can retry).

The classifier's model call is faked by passing ``chat_fn`` through
``chat_api.chat_classifier``'s dispatch seam; the turn itself is faked
by replacing ``chat_api.chat_engine.run_chat_turn`` (the same seam
``test_chat_endpoints.py`` uses).

Run with:  python -m unittest ralphman.tests.test_chat_classifier -v
"""

import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

import chat_api  # noqa: E402
import chat_classifier  # noqa: E402
import events as event_bus_module  # noqa: E402
import paths  # noqa: E402

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store")


def _wait_until(predicate, timeout=5.0, interval=0.01):
    """Poll ``predicate`` until True or the timeout expires."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class ChatClassifierTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_turn = chat_api.chat_engine.run_chat_turn
        # ``journal_mode="OFF"`` is the test-only seam (see
        # ``tools/sqlite_conn.py``): throwaway databases skip the WAL
        # close-time checkpoint.
        paths.configure(root=self.tmpdir,
                        data_dir=os.path.join(self.tmpdir, "data"),
                        journal_mode="OFF")
        # Test seam: the classifier's model call. Tests replace it with a
        # fake; the default would hit the network.
        self._orig_classify_fn = chat_classifier._test_chat_fn
        chat_classifier._test_chat_fn = None

    def tearDown(self):
        chat_api.chat_engine.run_chat_turn = self._orig_turn
        chat_classifier._test_chat_fn = self._orig_classify_fn
        chat_api.turn_manager_module.manager._turns.clear()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        if paths.chat_store is not None:
            paths.chat_store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def _fake_turn(self, reply="fake reply"):
        """Replace run_chat_turn with a fake that stores a canned reply."""
        def fake_turn(*, store, chat_id, user_text, **kwargs):
            store.add_message(chat_id, "user", user_text)
            store.add_message(chat_id, "assistant", reply)
            return {"reply": reply}
        chat_api.chat_engine.run_chat_turn = fake_turn

    def _wait_turn(self, chat_id, timeout=5.0):
        """Wait until no turn is running for ``chat_id``. True if it ended."""
        return _wait_until(
            lambda: not chat_api.turn_manager_module.manager.is_running(chat_id),
            timeout=timeout)

    def _send(self, chat_id, text="hello there"):
        return chat_api.send_chat_message(chat_id, text)

    # -- tests -------------------------------------------------------------

    def test_first_turn_classifies_once_and_publishes_chat_updated(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        self._fake_turn()
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append({"messages": messages, "tools": tools})
            return {"content": "Fix the login bug"}

        chat_classifier._test_chat_fn = fake_chat
        # Subscribe BEFORE the turn so the rename event cannot be missed.
        q = event_bus_module.bus.subscribe(chat_id)

        def _renamed_event():
            """Drain the queue; True once the chat_updated event is seen."""
            try:
                while True:
                    event = q.get_nowait()
                    if (event["type"] == "chat_updated"
                            and event["payload"]["title"] == "Fix the login bug"):
                        return True
            except Exception:  # queue.Empty
                return False

        try:
            self._send(chat_id)
            self.assertTrue(self._wait_turn(chat_id))
            # The classifier runs on a daemon thread: wait for the rename
            # AND its chat_updated event (the publish follows the store
            # write, so the event can land a moment after the title).
            self.assertTrue(
                _wait_until(lambda: store.get_chat(chat_id)["title"]
                            == "Fix the login bug" and _renamed_event()),
                "chat was not renamed (or the event not published)")
        finally:
            event_bus_module.bus.unsubscribe(chat_id, q)
        # Exactly one model call, with no tools.
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tools"], [])
        # The classified flag is set (survives restarts).
        self.assertTrue(store.is_classified(chat_id))

    def test_second_turn_does_not_reclassify(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        self._fake_turn()
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "First Title"}

        chat_classifier._test_chat_fn = fake_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        self.assertTrue(
            _wait_until(lambda: store.get_chat(chat_id)["title"] == "First Title"))
        self.assertEqual(len(calls), 1)
        # A second turn must not trigger classification again.
        self._send(chat_id, "another question")
        self.assertTrue(self._wait_turn(chat_id))
        time.sleep(0.2)  # give a stray classifier thread a chance to run
        self.assertEqual(len(calls), 1)
        self.assertEqual(store.get_chat(chat_id)["title"], "First Title")

    def test_model_failure_leaves_title_unchanged_and_allows_retry(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        original_title = chat["title"]
        self._fake_turn()
        calls = []

        def failing_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            raise RuntimeError("model exploded")

        chat_classifier._test_chat_fn = failing_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        # The classifier ran and failed; the turn is unaffected.
        self.assertTrue(_wait_until(lambda: len(calls) == 1))
        time.sleep(0.2)
        self.assertEqual(store.get_chat(chat_id)["title"], original_title)
        turn = chat_api.turn_manager_module.manager.get_turn(chat_id)
        self.assertEqual(turn.state, "completed")
        # The claim was released so a later turn can retry.
        self.assertFalse(store.is_classified(chat_id))
        # A later turn with a working model renames the chat.
        def working_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Retry Title"}

        chat_classifier._test_chat_fn = working_chat
        self._send(chat_id, "second try")
        self.assertTrue(self._wait_turn(chat_id))
        self.assertTrue(
            _wait_until(lambda: store.get_chat(chat_id)["title"] == "Retry Title"))
        self.assertEqual(len(calls), 2)

    def test_manually_renamed_chat_is_not_classified(self):
        store = paths.get_chat_store()
        chat = store.create_chat("My Own Title")
        chat_id = chat["id"]
        self._fake_turn()
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Should Not Happen"}

        chat_classifier._test_chat_fn = fake_chat
        self._send(chat_id)
        self.assertTrue(self._wait_turn(chat_id))
        time.sleep(0.2)
        self.assertEqual(calls, [])
        self.assertEqual(store.get_chat(chat_id)["title"], "My Own Title")
        self.assertFalse(store.is_classified(chat_id))

    def test_empty_chat_is_not_classified(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        calls = []

        def fake_chat(base_url, api_key, model, messages, tools, **kwargs):
            calls.append(messages)
            return {"content": "Nope"}

        chat_classifier._test_chat_fn = fake_chat
        # Direct dispatch on a chat with zero messages: no classification.
        self.assertFalse(
            chat_classifier.maybe_classify_chat(store, chat_id, {}))
        self.assertEqual(calls, [])

    def test_classified_flag_survives_store_reopen(self):
        store = paths.get_chat_store()
        chat = store.create_chat()
        chat_id = chat["id"]
        store.mark_classified(chat_id)
        self.assertTrue(store.is_classified(chat_id))
        # Reopen the catalogue: the flag is a DB column, not memory.
        from chats import ChatStore
        store.close()
        paths.chat_store = None
        reopened = ChatStore(paths.CHAT_DB_FILE,
                             journal_mode="OFF")
        try:
            self.assertTrue(reopened.is_classified(chat_id))
            # And the claim is not granted twice.
            self.assertFalse(reopened.claim_classification(chat_id))
        finally:
            reopened.close()

    def test_clean_title_normalises_model_output(self):
        self.assertEqual(chat_classifier.clean_title('  "Fix the bug"  '),
                         "Fix the bug")
        self.assertEqual(chat_classifier.clean_title("A title.\n"), "A title")
        self.assertEqual(chat_classifier.clean_title("   "), "")
        self.assertEqual(chat_classifier.clean_title(""), "")
        self.assertEqual(len(chat_classifier.clean_title("x" * 200)), 80)

    def test_is_default_title(self):
        self.assertTrue(chat_classifier.is_default_title("New Chat"))
        self.assertTrue(chat_classifier.is_default_title("Chat 3"))
        self.assertTrue(chat_classifier.is_default_title(""))
        self.assertFalse(chat_classifier.is_default_title("Real Title"))


if __name__ == "__main__":
    unittest.main()