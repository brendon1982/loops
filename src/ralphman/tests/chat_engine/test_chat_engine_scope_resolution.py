#!/usr/bin/env python3
"""Per-turn workspace scope resolution (``turn._resolve_turn_workspace``).

A chat's ``scoped_root`` column is re-read through the store at every
turn start: when set and the directory still exists it becomes the
turn's workspace — ``run_command`` cwd and the workspace-rooted file
tools operate against it, and the workspace note in the system message
reflects it. A NULL scope keeps the caller-passed server default
exactly as before; a stale (missing) scope path degrades gracefully
back to the server default with a debug log record. The scope is not
a sandbox: it moves roots only.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_scope_resolution -v
"""

import logging
import os
import sys
import tempfile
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
from chat_engine.turn import _resolve_turn_workspace  # noqa: E402
from chat_engine_helpers import (  # noqa: E402
    SETTINGS,
    ChatEngineTestCase,
    fake_chat_fn,
)


class ResolveTurnWorkspaceTest(ChatEngineTestCase):
    """Unit-level checks of the resolution helper against the real store."""

    def test_null_scope_keeps_the_passed_workspace(self):
        # NULL scope = server default: the caller-passed workspace is
        # returned unchanged (exactly today's behavior).
        self.store.set_scoped_root(self.chat["id"], None)
        resolved = _resolve_turn_workspace(self.store, self.chat["id"],
                                           self.tmpdir)
        self.assertEqual(str(resolved), os.path.abspath(self.tmpdir))

    def test_set_scope_becomes_the_turn_workspace(self):
        scoped = tempfile.mkdtemp()
        try:
            self.store.set_scoped_root(self.chat["id"], scoped)
            resolved = _resolve_turn_workspace(self.store, self.chat["id"],
                                               self.tmpdir)
            self.assertEqual(str(resolved), os.path.abspath(scoped))
        finally:
            import shutil
            shutil.rmtree(scoped, ignore_errors=True)

    def test_stale_scope_falls_back_with_a_debug_log(self):
        # A scope whose directory no longer exists must never crash a
        # turn: fall back to the passed workspace and log at debug.
        stale = os.path.join(self.tmpdir, "deleted-dir")
        self.store.set_scoped_root(self.chat["id"], stale)
        with self.assertLogs("ralphman.chat_engine.turn",
                             level=logging.DEBUG) as captured:
            resolved = _resolve_turn_workspace(self.store, self.chat["id"],
                                               self.tmpdir)
        self.assertEqual(str(resolved), os.path.abspath(self.tmpdir))
        self.assertTrue(any(stale in line for line in captured.output))

    def test_moved_scope_directory_falls_back_with_a_debug_log(self):
        # Relocation simulation: the scoped directory exists, is set
        # as the scope, then "moves" (copy + remove). A moved checkout
        # is indistinguishable from a deleted directory at resolution
        # time — the turn must degrade gracefully to the server
        # default (the scope is user-supplied, so re-resolving a new
        # location is impossible), logged at debug.
        import shutil

        old_location = os.path.join(self.tmpdir, "scoped-workspace")
        os.makedirs(old_location, exist_ok=True)
        with open(os.path.join(old_location, "marker.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("scoped")
        self.store.set_scoped_root(self.chat["id"], old_location)
        # Before the move, the scope wins.
        self.assertEqual(
            str(_resolve_turn_workspace(self.store, self.chat["id"],
                                        self.tmpdir)),
            os.path.abspath(old_location))
        # "Move" it: copy to a new location, then remove the old one.
        new_location = os.path.join(self.tmpdir, "moved-workspace")
        shutil.copytree(old_location, new_location)
        shutil.rmtree(old_location)
        try:
            with self.assertLogs("ralphman.chat_engine.turn",
                                 level=logging.DEBUG) as captured:
                resolved = _resolve_turn_workspace(self.store,
                                                   self.chat["id"],
                                                   self.tmpdir)
            self.assertEqual(str(resolved), os.path.abspath(self.tmpdir))
            self.assertTrue(any(old_location in line
                                for line in captured.output))
            # The stored column is not rewritten: the fallback is
            # read-side only, so a later valid re-scope (or the user
            # restoring the directory) is never pre-empted.
            self.assertEqual(self.store.get_scoped_root(self.chat["id"]),
                             old_location)
        finally:
            shutil.rmtree(new_location, ignore_errors=True)

    def test_store_without_scope_seam_keeps_the_passed_workspace(self):
        # A store without ``get_scoped_root`` (a fake in a test) keeps
        # the passed workspace — the helper degrades, never crashes.
        class NoScopeStore:
            def get_scoped_root(self, chat_id):
                raise RuntimeError("no scope here")

        with self.assertLogs("ralphman.chat_engine.turn",
                             level=logging.DEBUG) as captured:
            resolved = _resolve_turn_workspace(NoScopeStore(),
                                               self.chat["id"], self.tmpdir)
        self.assertEqual(str(resolved), os.path.abspath(self.tmpdir))
        self.assertTrue(captured.output)


class TurnRespectsScopeTest(ChatEngineTestCase):
    """End-to-end: a real turn's tools and system note follow the scope."""

    def test_scoped_turn_runs_tools_inside_the_scope(self):
        scoped = tempfile.mkdtemp()
        try:
            self.store.set_scoped_root(self.chat["id"], scoped)
            # A decoy file in the passed (server-default) workspace: a
            # leaked default root would find it instead of erroring.
            with open(os.path.join(self.tmpdir, "scoped-marker.txt"),
                      "w", encoding="utf-8") as fh:
                fh.write("default root")
            responses = [
                {"content": "", "tool_calls": [{
                    "id": "call1", "type": "function",
                    "function": {"name": "write_file",
                                 "arguments": (
                                     '{"path": "note.txt", '
                                     '"content": "scoped"}')},
                }]},
                {"content": "done"},
            ]
            chat_fn, calls = fake_chat_fn(responses)
            result = self._turn(chat_fn)
            self.assertEqual(result["reply"], "done")
            # The write landed inside the scoped directory, not the
            # passed workspace.
            with open(os.path.join(scoped, "note.txt"),
                      encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "scoped")
            self.assertFalse(os.path.exists(
                os.path.join(self.tmpdir, "note.txt")))
            # The workspace note in the system message reflects the
            # effective scope, not the passed workspace.
            system = calls["messages"][0]["content"]
            self.assertIn(os.path.abspath(scoped), system)
            self.assertNotIn(os.path.abspath(self.tmpdir), system)
        finally:
            import shutil
            shutil.rmtree(scoped, ignore_errors=True)

    def test_null_scope_turn_is_unchanged(self):
        # NULL scope: the turn behaves exactly as it did before the
        # scope feature — tools land in the passed workspace.
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "write_file",
                             "arguments": (
                                 '{"path": "plain.txt", '
                                 '"content": "default"}')},
            }]},
            {"content": "done"},
        ]
        chat_fn, _calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        with open(os.path.join(self.tmpdir, "plain.txt"),
                  encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "default")

    def test_stale_scope_turn_falls_back_and_completes(self):
        stale = os.path.join(self.tmpdir, "gone")
        self.store.set_scoped_root(self.chat["id"], stale)
        responses = [
            {"content": "", "tool_calls": [{
                "id": "call1", "type": "function",
                "function": {"name": "write_file",
                             "arguments": (
                                 '{"path": "fallback.txt", '
                                 '"content": "default"}')},
            }]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        with self.assertLogs("ralphman.chat_engine.turn",
                             level=logging.DEBUG):
            result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        with open(os.path.join(self.tmpdir, "fallback.txt"),
                  encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "default")
        system = calls["messages"][0]["content"]
        self.assertIn(os.path.abspath(self.tmpdir), system)


class ScopeFreshnessTest(ChatEngineTestCase):
    """A scope swap is visible on the NEXT turn (re-read per turn)."""

    def test_scope_swap_after_a_turn_takes_effect_next_turn(self):
        scoped = tempfile.mkdtemp()
        try:
            responses = [{"content": "ok"}]
            chat_fn, calls = fake_chat_fn(responses)
            self._turn(chat_fn)
            # Turn 1 saw the passed workspace.
            self.assertIn(os.path.abspath(self.tmpdir),
                          calls["messages"][0]["content"])
            # The swap (what ``set_workspace_scope`` writes) happens
            # between turns; turn 2 must see it without a restart.
            self.store.set_scoped_root(self.chat["id"], scoped)
            chat_fn2, calls2 = fake_chat_fn(responses)
            self._turn(chat_fn2, text="again")
            self.assertIn(os.path.abspath(scoped),
                          calls2["messages"][0]["content"])
        finally:
            import shutil
            shutil.rmtree(scoped, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
