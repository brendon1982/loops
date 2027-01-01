#!/usr/bin/env python3
"""Shutdown drain tests: no chat message may be lost to a write-after-close
race when ``shutdown_all()`` runs while a turn worker is still alive.

Covers:
* the shutdown flag (``turns.shutdown_event``) is treated like cancellation
  by the turn worker (wired in ``chat_api.send_chat_message``);
* a straggling worker's late write hits ``ChatStoreClosedError`` (a clear
  error) instead of a closed-database crash, and the worker catches it;
* a cancelled turn's already-persisted messages are intact after shutdown.

Run with:  python -m unittest ralphman.tests.server.test_shutdown_drain -v

DB-template classification: in every test here ``paths.configure()`` is
incidental setup (the subject is the shutdown/drain race, not the
configure() path resolution), so the module runs on the
``PathsTemplateMixin`` harness. The ``journal_mode="OFF"`` test seam is
kept exactly as before (the mixin default); the board store the durable
event log and the turn workers touch still comes from the real
configure() lifecycle — only the board *file* is seeded from a
pre-migrated template copy, so the shutdown path exercises the same
store lifecycle on the same file ``paths.BOARD_DB_FILE`` points at.
"""

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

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


# The tree root hosts the shared helper modules (db_template,
# chat_support, paths_snapshot); the per-file discover run only puts
# this subfolder on sys.path.
_TREE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _TREE_ROOT)

import ralphman.chat_api  # noqa: E402
chat_api = ralphman.chat_api  # noqa: F811
import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.processes  # noqa: E402
processes = ralphman.processes  # noqa: F811
from ralphman.chat_support import turns  # noqa: E402
from ralphman.chats import (ChatNotFoundError, ChatStore,  # noqa: E402
                   ChatStoreClosedError, chat_db_path)
from db_template import PathsTemplateMixin  # noqa: E402
from tools.support.test_db import inspect_connect  # noqa: E402

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "commandTimeout": 30,
    "maxOutput": 102400,
}

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
# ``chat_classifier`` publishes via the dual-import pattern; set the
# default log on both module objects.
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402


class ShutdownDrainTest(PathsTemplateMixin, unittest.TestCase):
    # The module has always configured with journal_mode="OFF" (the
    # test-only seam); the mixin default is the same value, so the
    # template and every store keep the existing journal behaviour.

    def setUp(self):
        # Template harness: per-test board copy that configure_paths()
        # seeds into the configured data dir.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {name: getattr(paths, name) for name in _PATH_ATTRS}
        self._orig_shutdown_done = processes._shutdown_done
        self._orig_shutdown_event = turns.shutdown_event.is_set()
        processes._shutdown_done = False
        turns.shutdown_event.clear()
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        # send_chat_message reads the loop settings; point them at the temp
        # data dir so no real settings file is touched.
        paths.settings_store = paths.get_settings_store()
        # Guard: any durable publish must land in the throwaway board db,
        # never the real data/board.db (GOAL.md test-isolation rule).
        self.log = events_log.EventLog(paths.BOARD_DB_FILE)
        events_log.set_default_log(self.log)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)

    def tearDown(self):
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        # Never leave a worker or a set shutdown flag behind.
        turns.shutdown_event.set()
        turn_manager = turns.manager
        turn_manager.cancel_all()
        turn_manager.wait_all(timeout=5)
        if paths.chat_store is not None:
            paths.chat_store.close()
        for name, value in self._orig.items():
            setattr(paths, name, value)
        processes._shutdown_done = self._orig_shutdown_done
        if self._orig_shutdown_event:
            turns.shutdown_event.set()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        super().tearDown()

    # -- the store guard ----------------------------------------------------

    def test_add_message_after_close_raises_clear_error(self):
        store = paths.get_chat_store()
        chat = store.create_chat("guard")
        store.add_message(chat["id"], "user", "hello")
        store.close()
        with self.assertRaises(ChatStoreClosedError):
            store.add_message(chat["id"], "assistant", "late write")

    def test_worker_catches_store_closed_error(self):
        # A turn worker whose store was closed underneath it (the bounded
        # drain expired) must not let the error escape: the worker catches
        # ChatStoreClosedError, marks the turn errored and logs.
        store = paths.get_chat_store()
        chat = store.create_chat("straggler")
        chat_id = chat["id"]
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "done"}

        def run(turn):
            try:
                chat_engine.run_chat_turn(
                    store=store, chat_id=chat_id, user_text="hello",
                    settings=SETTINGS, workspace=self.tmpdir,
                    shell=["cmd", "/c"], shell_kind="cmd",
                    command_timeout=30, max_output=102400,
                    chat_fn=chat_fn,
                    should_cancel=lambda: (turn.cancel.is_set()
                                           or turns.shutdown_event.is_set()),
                )
                turn.state = "completed"
            except chat_engine.TurnCancelled:
                turn.state = "cancelled"
            except ChatStoreClosedError as exc:
                # Mirrors chat_api.run()'s handling: log, never crash.
                turn.error = str(exc)
                turn.state = "error"

        turn = turns.manager.start_turn(chat_id, run)
        # The user message is persisted before the model call; wait until
        # the worker is inside chat_fn, then close the store underneath it.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                if store.list_messages(chat_id):
                    break
            except Exception:
                pass
            time.sleep(0.02)
        store.close()
        release.set()
        turn.thread.join(timeout=5)
        self.assertFalse(turn.thread.is_alive())
        self.assertEqual(turn.state, "error")
        self.assertIn("closed", turn.error.lower())

    # -- the shutdown flag --------------------------------------------------

    def test_shutdown_event_cancels_worker_via_should_cancel(self):
        # The flag wired into send_chat_message's should_cancel: once
        # turns.shutdown_event is set, the engine stops at its next check
        # exactly like a per-turn cancellation.
        release = threading.Event()

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "done"}

        events_out = []
        chat_id = paths.get_chat_store().create_chat("flag")["id"]
        turn = turns.manager.start_turn(
            chat_id,
            lambda t: self._run_engine(t, chat_fn, events_out))
        self.assertFalse(turns.shutdown_event.is_set())
        turns.shutdown_event.set()
        release.set()
        turns.manager.wait_all(timeout=5)
        self.assertEqual(turn.state, "cancelled")
        self.assertEqual(events_out[-1], "turn_cancelled")

    def _run_engine(self, turn, chat_fn, events_out):
        try:
            chat_engine.run_chat_turn(
                store=paths.get_chat_store(),
                chat_id=turn.chat_id,
                user_text="hello",
                settings=SETTINGS,
                workspace=self.tmpdir,
                shell=["cmd", "/c"],
                shell_kind="cmd",
                command_timeout=30,
                max_output=102400,
                chat_fn=chat_fn,
                emit=lambda event_type, payload: events_out.append(event_type),
                # Exactly the wiring chat_api.send_chat_message uses.
                should_cancel=lambda: (turn.cancel.is_set()
                                       or turns.shutdown_event.is_set()),
            )
            turn.state = "completed"
        except chat_engine.TurnCancelled:
            turn.state = "cancelled"

    # -- shutdown_all() end to end ------------------------------------------

    def test_shutdown_all_drains_turns_before_closing_store(self):
        # A turn worker is still running when shutdown_all() is invoked.
        # After shutdown completes: the worker has been cancelled (via the
        # shutdown flag), no exception escaped it, and its already
        # persisted messages are intact.
        store = paths.get_chat_store()
        chat = store.create_chat("drain")
        chat_id = chat["id"]
        release = threading.Event()
        errors = []

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            release.wait(timeout=5)
            return {"content": "done"}

        def run(turn):
            try:
                chat_engine.run_chat_turn(
                    store=store, chat_id=chat_id, user_text="hello",
                    settings=SETTINGS, workspace=self.tmpdir,
                    shell=["cmd", "/c"], shell_kind="cmd",
                    command_timeout=30, max_output=102400,
                    chat_fn=chat_fn,
                    should_cancel=lambda: (turn.cancel.is_set()
                                           or turns.shutdown_event.is_set()),
                )
                turn.state = "completed"
            except chat_engine.TurnCancelled:
                turn.state = "cancelled"
            except Exception as exc:  # noqa: BLE001 - must not happen
                errors.append(exc)
                turn.state = "error"

        turn = turns.manager.start_turn(chat_id, run)
        # Wait until the user message is persisted, then shut down while
        # the worker is still inside chat_fn.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if store.list_messages(chat_id):
                break
            time.sleep(0.02)
        processes.shutdown_all()
        # The worker observed the shutdown flag and exited; the store is
        # closed but no write-after-close error escaped.
        turn.thread.join(timeout=5)
        release.set()
        self.assertFalse(turn.thread.is_alive())
        self.assertEqual(errors, [])
        # The worker stopped at its next cancel check (the shutdown flag):
        # either it was cancelled mid-flight, or the in-flight model call
        # returned first and the turn completed - both are safe, because
        # every write happened before the store was closed.
        self.assertIn(turn.state, ("cancelled", "completed"))
        # Already-persisted messages are intact after shutdown: the user
        # message is always there, plus at most the in-flight assistant
        # reply (the turn may have completed before the drain expired).
        # Read straight from the database file, not via store.list_messages:
        # the store is closed now, and post-close reads are refused by
        # design (ChatStoreClosedError) — the durability claim is about the
        # rows on disk, which is exactly what this raw read verifies.
        conn = inspect_connect(chat_db_path(chat_id, store.directory))
        try:
            rows = conn.execute(
                "SELECT role FROM messages "
                "WHERE subagent_run_id IS NULL ORDER BY seq ASC").fetchall()
        finally:
            conn.close()
        roles = [row["role"] for row in rows]
        self.assertGreaterEqual(len(roles), 1)
        self.assertEqual(roles[0], "user")
        self.assertTrue(all(role in ("user", "assistant") for role in roles))
        # The store is closed: a late write fails with the clear error.
        with self.assertRaises(ChatStoreClosedError):
            store.add_message(chat_id, "assistant", "too late")

    def test_shutdown_all_sets_shutdown_event(self):
        processes.shutdown_all()
        self.assertTrue(turns.shutdown_event.is_set())


if __name__ == "__main__":
    unittest.main()
