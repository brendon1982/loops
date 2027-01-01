#!/usr/bin/env python3
"""Endpoint tests for the skills settings surface.

Covers ``GET /api/skills`` (every skill resolvable for this workspace,
enabled or not, with ``enabled`` from the current ``skills`` settings
key) and the ``skills`` map round-tripping through
``POST /api/settings`` -> ``GET /api/settings``.

Follows the ``test_server_status.py`` harness pattern: a real
``ThreadingHTTPServer`` over ``RalphManHandler`` with sandboxed
``paths``. The workspace root is a temp dir seeded with one
workspace skill; the built-in root is redirected to a fake root so
the listing is fully deterministic.

Run with:  python -m unittest ralphman.tests.server.test_skills_api -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

# Per-module guards (network + chat-store flush), installed below.
# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared import chat_store_guard, network_guard


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from ralphman.tests.server_helpers import (
    TEST_POLL_INTERVAL,
    paths,
    server,
)
from ralphman.tests.db_template import PathsTemplateMixin
from ralphman.tests.paths_snapshot import (
    snapshot_paths,
    restore_paths,
)
import ralphman.shared.skills as skills_module

#: The real built-in root, saved/restored around the per-test redirect
#: to a fake root (deterministic listing).
_BUILT_IN_ROOT = skills_module.BUILT_IN_ROOT


def _write_skill(root, name, description):
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SKILL.md"), "w",
              encoding="utf-8") as handle:
        handle.write("---\ndescription: %s\n---\n\nBody text.\n"
                     % description)


class SkillsApiTest(PathsTemplateMixin, unittest.TestCase):
    """``GET /api/skills`` and the settings round-trip over real HTTP."""

    @classmethod
    def setUpClass(cls):
        # Class-level board template for the shared harness (see
        # ``db_template.PathsTemplateMixin``); must run before any test.
        super().setUpClass()
        cls._saved = snapshot_paths()
        cls._saved_root_dir = paths.ROOT_DIR
        cls.tmpdir = tempfile.mkdtemp()
        # Sandbox every path before the server boots: the workspace
        # root is the temp dir itself (seeded with one workspace skill
        # below), the data dir keeps settings/chats out of the real
        # data directory. ``configure_paths`` runs ``paths.configure()``
        # and swaps in a store opened over a copy of the pre-migrated
        # template; it is an instance method (the per-test copy lives
        # on the instance), so it runs through a throwaway mixin
        # instance here.
        cls._configured_by = SkillsApiTest()
        cls._configured_by._board_copy_dir = tempfile.mkdtemp(
            prefix="test-", dir=cls._template_tmpdir)
        cls._configured_by._board_copy_path = os.path.join(
            cls._configured_by._board_copy_dir, "board.db")
        shutil.copyfile(cls._template_path,
                        cls._configured_by._board_copy_path)
        cls._configured_by.configure_paths(
            paths,
            root=cls.tmpdir,
            instance="alpha",
            data_dir=os.path.join(cls.tmpdir, "data"))
        _write_skill(os.path.join(cls.tmpdir, ".skills"),
                     "deploy-checklist",
                     "Pre-flight checks before deploying")
        cls.httpd = server.RalphManServer(
            ("127.0.0.1", 0), server.RalphManHandler)
        cls.httpd.bound_host, cls.httpd.bound_port = \
            cls.httpd.server_address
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
        if paths.chat_store is not None:
            paths.chat_store.close()
        restore_paths(cls._saved)
        # ``restore_paths`` resets ROOT_DIR to its import-time value;
        # put the sandbox root back before the temp dir is removed.
        paths.ROOT_DIR = cls._saved_root_dir
        shutil.rmtree(cls._configured_by._board_copy_dir,
                      ignore_errors=True)
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def setUp(self):
        # The route resolves skills against ``paths.ROOT_DIR`` at
        # request time; point it at this test's sandbox (configure()
        # does not always rebind it — the endpoint reads it per call).
        paths.ROOT_DIR = self.tmpdir
        # Reset the skills key before every test so one test's save
        # cannot leak into the next.
        self._post_settings({"skills": {}})
        self._orig_built_in_root = _BUILT_IN_ROOT
        self._fake_built_in_root = tempfile.mkdtemp(
            prefix="built-in-", dir=self.tmpdir)
        _write_skill(self._fake_built_in_root, "goal-drafting",
                     "Draft a goal from a board card")
        skills_module.BUILT_IN_ROOT = self._fake_built_in_root

    def tearDown(self):
        skills_module.BUILT_IN_ROOT = self._orig_built_in_root
        shutil.rmtree(self._fake_built_in_root, ignore_errors=True)
        self._post_settings({"skills": {}})

    # -- helpers ---------------------------------------------------------

    def _get_json(self, path):
        with urllib.request.urlopen(self.base + path) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _post_settings(self, body):
        request = urllib.request.Request(
            self.base + "/api/settings",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        with urllib.request.urlopen(request) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _skills_response(self):
        return self._get_json("/api/skills")

    def _skills_listing(self):
        return self._skills_response()["skills"]

    # -- tests -----------------------------------------------------------

    def test_listing_includes_workspace_and_built_in_skills(self):
        listing = self._skills_listing()
        by_name = {entry["name"]: entry for entry in listing}
        self.assertIn("deploy-checklist", by_name)
        self.assertEqual(by_name["deploy-checklist"]["origin"],
                         "workspace")
        self.assertIn("goal-drafting", by_name)
        self.assertEqual(by_name["goal-drafting"]["origin"],
                         "built-in")
        for entry in listing:
            self.assertTrue(entry["enabled_chat"], entry)
            self.assertIsInstance(entry["description"], str)

    def test_listing_carries_per_consumer_enabled_flags(self):
        # Both columns reflect the consumer defaults: chat on for
        # everything; the loop default-off for the board-orchestration
        # skills (goal-drafting), on for the rest.
        listing = self._skills_listing()
        by_name = {entry["name"]: entry for entry in listing}
        self.assertTrue(by_name["goal-drafting"]["enabled_chat"])
        self.assertFalse(by_name["goal-drafting"]["enabled_loop"])
        self.assertTrue(by_name["deploy-checklist"]["enabled_chat"])
        self.assertTrue(by_name["deploy-checklist"]["enabled_loop"])
        # Every entry carries all three flags (no stale two-column shape).
        for entry in listing:
            self.assertIn("enabled_chat", entry)
            self.assertIn("enabled_loop", entry)
            self.assertIn("enabled_subagent", entry)

    def test_builtin_skills_are_disabled_by_default_for_subagent(self):
        # The subagent consumer starts with every built-in skill OFF;
        # they stay listed so the user can re-enable them.
        listing = self._skills_listing()
        by_name = {entry["name"]: entry for entry in listing}
        self.assertIn("goal-drafting", by_name)
        self.assertFalse(by_name["goal-drafting"]["enabled_subagent"])
        # A workspace skill is not a built-in, so it is on by default
        # for the subagent like every other consumer.
        self.assertTrue(by_name["deploy-checklist"]["enabled_subagent"])

    def test_response_carries_the_effective_per_consumer_maps(self):
        # ``maps`` mirrors the listing: every skill name, effective
        # per consumer, so a client never recomputes the defaults.
        response = self._skills_response()
        maps = response["maps"]
        self.assertEqual(set(maps), {"chat", "loop", "subagent"})
        for entry in response["skills"]:
            self.assertTrue(maps["chat"][entry["name"]])
            self.assertEqual(
                maps["loop"][entry["name"]], entry["enabled_loop"])
            self.assertEqual(
                maps["subagent"][entry["name"]],
                entry["enabled_subagent"])

    def test_disabled_skill_is_listed_but_disabled(self):
        self._post_settings({"skills": {"chat": {
            "goal-drafting": False}}})
        listing = self._skills_listing()
        by_name = {entry["name"]: entry for entry in listing}
        self.assertIn("goal-drafting", by_name)
        self.assertFalse(by_name["goal-drafting"]["enabled_chat"])
        self.assertTrue(by_name["deploy-checklist"]["enabled_chat"])
        # The loop and subagent columns are unaffected by a chat-only
        # disable.
        self.assertFalse(by_name["goal-drafting"]["enabled_loop"])
        self.assertTrue(by_name["deploy-checklist"]["enabled_loop"])
        self.assertFalse(by_name["goal-drafting"]["enabled_subagent"])

    def test_skills_map_round_trips_through_settings_api(self):
        saved = self._post_settings({"skills": {
            "chat": {
                "goal-drafting": "false",   # string form disables
                "gone-skill": False,        # unknown-but-safe is kept
            },
            "loop": {},
            "subagent": {"goal-drafting": True},
        }})
        self.assertEqual(saved["settings"]["skills"], {
            "chat": {"goal-drafting": False, "gone-skill": False},
            "loop": {},
            "subagent": {"goal-drafting": True},
        })
        # Re-read through the load path: the map survives the file.
        reloaded = self._get_json("/api/settings")["settings"]
        self.assertEqual(reloaded["skills"], {
            "chat": {"goal-drafting": False, "gone-skill": False},
            "loop": {},
            "subagent": {"goal-drafting": True},
        })

    def test_unsafe_skill_name_is_rejected_with_400(self):
        request = urllib.request.Request(
            self.base + "/api/settings",
            data=json.dumps({"skills": {"chat": {
                "../escape": False}}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request)
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
