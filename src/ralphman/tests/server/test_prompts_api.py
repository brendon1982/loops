#!/usr/bin/env python3
"""Endpoint tests for the prompt inventory API.

Covers the two read-only endpoints:

* ``GET /api/prompts`` — the catalog lists all four kinds, each with
  its section structure and per-kind base info.
* ``GET /api/prompts/<kind>?variant=current|default`` — the full
  renders, proving the section-recipe contract (tag-wrapped sections
  joined == the composed prompt) for both variants, the default/current
  divergence under customized settings, the stale-prompt flag, and the
  setting-vs-default base resolution.

Follows the ``test_health_api.py`` harness pattern: a real
``RalphManServer`` over ``RalphManHandler``, with the data dir
sandboxed to a temp directory (AGENTS.md: the server never boots
against the real ``ralphman/data/``) and the durable event log pointed
at a throwaway database.

Run with:  python -m unittest ralphman.tests.server.test_prompts_api -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)
sys.path.insert(0, os.path.dirname(sys_path_hack))  # repo root, for shared/

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.events_log  # noqa: E402
events_log = ralphman.events_log  # noqa: F811
import tools.sqlite_conn as sqlite_conn  # noqa: E402
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.server  # noqa: E402
server = ralphman.server  # noqa: F811

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server_helpers import TEST_POLL_INTERVAL  # noqa: E402
from paths_snapshot import (  # noqa: E402
    restore_paths,
    snapshot_paths,
)
from db_template import PathsTemplateMixin  # noqa: E402
from ralphman.shared.prompt_composer import wrap_section  # noqa: E402

ALL_KINDS = ("chat", "loop", "subagent", "classifier")


def wrapped_join(sections) -> str:
    """The render the composer produces from a list of section views."""
    return "\n\n".join(wrap_section(section["name"], section["text"])
                       for section in sections)


class PromptsApiTest(PathsTemplateMixin, unittest.TestCase):
    """HTTP-level tests for /api/prompts and /api/prompts/<kind>."""

    @classmethod
    def setUpClass(cls):
        # The template mixin owns the class temp dir; start it first so
        # the HTTP server below can share the class lifecycle.
        super().setUpClass()
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.thread = threading.Thread(
            target=cls.httpd.serve_forever,
            kwargs={"poll_interval": TEST_POLL_INTERVAL},
            daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        # The mixin's setUp copies the class-level board template into
        # this test's subdirectory (removed in its tearDown).
        super().setUp()
        self._paths_saved = snapshot_paths()
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-prompts-api-")
        # Point the durable event log at a throwaway database (both
        # module objects production code can bind) and sandbox the
        # data dir: no render may touch the real ralphman/data/.
        self.log = events_log.EventLog(
            os.path.join(self.tmpdir, "events-log.db"),
            journal_mode="OFF")
        events_log.set_default_log(self.log)
        _pkg = sys.modules.get("ralphman.events_log")
        if _pkg is not None:
            _pkg.set_default_log(self.log)
        # Sandbox the data dir over a copy of the pre-migrated board
        # template (the mixin's journal-mode seam, "OFF" — throwaway
        # databases) instead of re-running migrations per test.
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=self.tmpdir)
        # Drop the class-shared board/chat store singletons: they would
        # hold connections to the class-template databases and ignore
        # the per-test sandbox above (get_board_store/get_chat_store
        # memoize on first use). Tests that need a store rebuild one
        # against the fresh data dir.
        paths.board_store = None
        paths.chat_store = None

    def tearDown(self):
        events_log.set_default_log(None)
        _pkg = sys.modules.get("ralphman.events_log")
        if _pkg is not None:
            _pkg.set_default_log(None)
        restore_paths(self._paths_saved)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # -- helpers -------------------------------------------------------------

    def _get(self, path: str):
        with urllib.request.urlopen(self.base + path) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _get_status(self, path: str) -> int:
        try:
            with urllib.request.urlopen(self.base + path) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def _settings_path(self) -> str:
        return paths.settings_store.path

    def _write_settings(self, **overrides) -> None:
        from ralphman.settings.defaults import default_settings
        data = default_settings()
        data.update(overrides)
        with open(self._settings_path(), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    # -- catalog -------------------------------------------------------------

    def test_catalog_lists_all_kinds(self):
        body = self._get("/api/prompts")
        self.assertEqual(set(body["kinds"]), set(ALL_KINDS))
        for kind, entry in body["kinds"].items():
            self.assertTrue(entry["sections"], kind)
            self.assertGreater(entry["total_chars"], 0, kind)
            for section in entry["sections"]:
                self.assertIn("name", section)
                self.assertIn("provenance", section)
                self.assertIn("condition", section)
                self.assertIn("chars", section)
                self.assertIn("preview", section)
                self.assertLessEqual(
                    len(section["preview"]), 163,
                    "preview must stay a snippet (chars + ellipsis)")

    def test_unknown_kind_is_404(self):
        self.assertEqual(self._get_status("/api/prompts/nonsense"), 404)

    def test_invalid_variant_is_400(self):
        self.assertEqual(
            self._get_status("/api/prompts/chat?variant=other"), 400)

    def test_missing_variant_defaults_to_current(self):
        body = self._get("/api/prompts/chat")
        self.assertEqual(body["kind"], "chat")
        self.assertEqual(body["variant"], "current")

    # -- recipe contract (tag-wrapped sections == composed prompt) -----------

    def test_joined_sections_reproduce_the_composed_prompt(self):
        for kind in ALL_KINDS:
            body = self._get("/api/prompts/%s?variant=current" % kind)
            self.assertEqual(body["kind"], kind)
            for message in body["messages"]:
                sections = message.get("sections")
                if sections is None:
                    continue
                joined = wrapped_join(sections)
                self.assertEqual(joined, message["text"],
                                 "%s sections must join to the "
                                 "composed text" % kind)

    def test_sections_render_inside_their_tags(self):
        # The composed text carries one XML-style tag pair per captured
        # section, named after the section; the section views themselves
        # keep the raw (untagged) text.
        for kind in ALL_KINDS:
            body = self._get("/api/prompts/%s?variant=current" % kind)
            for message in body["messages"]:
                sections = message.get("sections")
                if sections is None:
                    continue
                for section in sections:
                    self.assertIn("<%s>\n" % section["name"],
                                  message["text"], kind)
                    self.assertNotIn("<%s>" % section["name"],
                                     section["text"], kind)

    def test_default_variant_also_satisfies_the_join_contract(self):
        for kind in ("chat", "loop", "subagent", "classifier"):
            body = self._get("/api/prompts/%s?variant=default" % kind)
            for message in body["messages"]:
                sections = message.get("sections")
                if sections is None:
                    continue
                joined = wrapped_join(sections)
                self.assertEqual(joined, message["text"],
                                 "%s default sections must join" % kind)

    def test_classifier_carries_the_trailing_instruction(self):
        body = self._get("/api/prompts/classifier?variant=current")
        roles = [message["role"] for message in body["messages"]]
        self.assertEqual(roles[0], "system")
        self.assertEqual(roles[-1], "user")
        self.assertEqual(body["messages"][-1]["name"],
                         "classify_instruction")
        from ralphman.chat_support.chat_classifier import CLASSIFY_PROMPT
        self.assertEqual(body["messages"][-1]["text"], CLASSIFY_PROMPT)

    def test_sections_carry_the_included_flag(self):
        # Every captured section is part of the composed text (the
        # builder only appends sections whose condition holds), so the
        # payload marks each one ``included`` and the client can render
        # the marker from the flag alone.
        for kind in ALL_KINDS:
            body = self._get("/api/prompts/%s?variant=current" % kind)
            for message in body["messages"]:
                self.assertTrue(message["included"],
                                "%s message views carry included" % kind)
                for section in message.get("sections") or []:
                    self.assertTrue(section["included"], kind)

    # -- loop run context ------------------------------------------------------

    def test_loop_current_prefers_the_canonical_goal_db_over_a_stale_hint(self):
        # The stored cards.goal_db column is a hint, not the authority:
        # when it points at a missing path but the canonical
        # goals/goal-<card_id>.db exists, resolve_goal_db wins and the
        # render carries the goal text (production parity with the
        # scheduler's loop runner).
        board_store = paths.get_board_store()
        feature = board_store.create_feature(
            "Run-context feature", description="d")
        card = board_store.create_card(
            "Run-context card", feature_id=feature["id"])
        canonical = os.path.join(board_store.directory,
                                 "goal-%s.db" % card["id"])
        self.assertTrue(os.path.isfile(canonical))
        with sqlite_conn.connection(canonical,
                                    journal_mode="OFF") as conn:
            conn.execute(
                "INSERT OR REPLACE INTO goal (id, title, body) "
                "VALUES (1, ?, ?)",
                ("Canonical goal title", "Canonical goal body."))
        # Make the stored hint stale: a path that does not exist.
        stale = os.path.join(self.tmpdir, "moved-away", "goal.db")
        with board_store._board() as conn:
            conn.execute("UPDATE cards SET goal_db = ? WHERE id = ?",
                         (stale, card["id"]))
        body = self._get("/api/prompts/loop?variant=current")
        text = body["messages"][0]["text"]
        self.assertIn("Canonical goal title", text)
        self.assertIn("Canonical goal body.", text)

    # -- variant divergence ---------------------------------------------------

    def test_default_differs_from_current_when_settings_customized(self):
        self._write_settings(
            chatSystemPrompt="Custom chat prompt for the test.",
            loopPrompt="Custom loop prompt for the test.")
        for kind in ("chat", "loop"):
            current = self._get("/api/prompts/%s?variant=current" % kind)
            default = self._get("/api/prompts/%s?variant=default" % kind)
            current_text = current["messages"][0]["text"]
            default_text = default["messages"][0]["text"]
            self.assertNotEqual(current_text, default_text, kind)
            # The current render carries the customized base text;
            # the default render carries the built-in one.
            if kind == "chat":
                self.assertIn("Custom chat prompt for the test.",
                              current_text)
                from ralphman.chat_engine.prompt_constants import (
                    CHAT_SYSTEM_PROMPT)
                self.assertIn(CHAT_SYSTEM_PROMPT.splitlines()[0],
                              default_text)
            else:
                self.assertIn("Custom loop prompt for the test.",
                              current_text)
                from ralphman.shared.prompts import DEFAULT_PROMPT
                self.assertTrue(default_text.startswith("<base>\n"
                                                        + DEFAULT_PROMPT.strip()[:60]))

    # -- stale flag -----------------------------------------------------------

    def test_stale_flag_fires_for_a_legacy_loop_prompt(self):
        from ralphman.settings.stale_prompts import (
            LEGACY_LOOP_PROMPT, STALE_LOOP_PROMPTS)
        self._write_settings(loopPrompt=LEGACY_LOOP_PROMPT)
        entry = self._get("/api/prompts")["kinds"]["loop"]
        base = entry["base"]
        self.assertTrue(base["stale"])
        self.assertEqual(base["source"], "setting")
        # And the flag is off for a non-stale configured prompt.
        self._write_settings(loopPrompt="A brand-new loop prompt.")
        entry = self._get("/api/prompts")["kinds"]["loop"]
        self.assertFalse(entry["base"]["stale"])
        # Sanity: every stale generation is flagged, not just the first.
        for legacy in STALE_LOOP_PROMPTS:
            self._write_settings(loopPrompt=legacy)
            entry = self._get("/api/prompts")["kinds"]["loop"]
            self.assertTrue(entry["base"]["stale"])

    # -- flat base payload ------------------------------------------------------

    def test_loop_base_reports_setting_vs_default(self):
        # Default: no loopPrompt configured -> the built-in default is
        # the base.
        entry = self._get("/api/prompts")["kinds"]["loop"]
        base = entry["base"]
        self.assertEqual(base["source"], "default")
        self.assertFalse(base["configured"])
        # The stored setting carries the default text, so chars counts
        # it; a custom value counts its own length instead.
        self.assertGreater(base["chars"], 0)
        self._write_settings(loopPrompt="Custom base prompt.")
        entry = self._get("/api/prompts")["kinds"]["loop"]
        base = entry["base"]
        self.assertEqual(base["source"], "setting")
        self.assertTrue(base["configured"])
        self.assertEqual(base["chars"], len("Custom base prompt."))

    def test_chat_base_reports_setting_vs_default(self):
        entry = self._get("/api/prompts")["kinds"]["chat"]
        base = entry["base"]
        self.assertEqual(base["source"], "default")
        self.assertFalse(base["configured"])
        self.assertFalse(base["stale"])
        self._write_settings(chatSystemPrompt="Custom chat prompt.")
        entry = self._get("/api/prompts")["kinds"]["chat"]
        base = entry["base"]
        self.assertEqual(base["source"], "setting")
        self.assertTrue(base["configured"])

    def test_builder_kinds_carry_no_configured_base(self):
        body = self._get("/api/prompts")
        for kind in ("subagent", "classifier"):
            base = body["kinds"][kind]["base"]
            self.assertEqual(base["source"], "builder")
            self.assertNotIn("configured", base)
            self.assertNotIn("stale", base)


if __name__ == "__main__":
    unittest.main()
