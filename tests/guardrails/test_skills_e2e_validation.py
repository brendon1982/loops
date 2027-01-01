#!/usr/bin/env python3
"""End-to-end validation of the skills mechanism (deterministic core).

Exercises the full user-visible contract through direct calls — the
chat message builder, the ``read_skill`` tool function, and the
shared resolver — against scratch workspaces. No server is booted and
no live data dir is touched (the direct calls are preferred over an
HTTP check for determinism; see the skills validation record under
``docs/multi-workspace-plan/``).

The checks mirror the validation goal, one test per check:

1. a chat offered board tools receives the level-1 skills listing;
2. ``read_skill("goal-drafting")`` returns the built-in recipe and
   ``read_skill("working-with-the-board")`` the playbooks;
3. a workspace ``.skills/<name>/SKILL.md`` override wins, and the
   listing labels it as a workspace override;
4. after scoping to a different (or skill-less) workspace, the
   built-ins still resolve — skills are server-resolved, immune to
   scope;
5. path-traversal names are rejected by ``read_skill``;
6. a chat with no board tools offered still receives the listing
   (skills are not board knowledge), but the classifier path (no
   tool specs) receives none.

Run with:  python -m unittest tests.guardrails.test_skills_e2e_validation -v
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent.parent.parent)
sys.path.insert(0, _ROOT)
# ``chat_engine`` lives under ``ralphman/`` (a non-package directory on
# the import path, per the repo's dual-import convention).
sys.path.insert(0, os.path.join(_ROOT, "src", "ralphman"))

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
from ralphman.shared import skills as skills_module  # noqa: E402
from tools.chat_support.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402
from tools.chat_support.chat_registry import (execute_tool as chat_execute_tool,  # noqa: E402
                                 tool_metadata as chat_tool_metadata)
from tools.chat_support.chat_scope import set_workspace_scope  # noqa: E402
from tools.file_tools.read_skill import read_skill_tool  # noqa: E402

_MARKER = "MARKER: override body wins."


def _make_skill(root: str, name: str, description: str, body: str) -> None:
    """Write ``root/name/SKILL.md`` into the given skill root."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SKILL.md"), "w",
              encoding="utf-8") as handle:
        handle.write("---\nname: %s\ndescription: %s\n---\n\n%s\n"
                     % (name, description, body))


def _set_scope(workspace: str) -> dict:
    """Run the ``set_workspace_scope`` tool against ``workspace``.

    The wired ``set_scope`` callable normally persists to the chat
    row; the engine re-reads the chat's scoped root as the turn's
    workspace each turn, so resolving against the scoped root here is
    exactly what a scoped turn sees.
    """
    result = set_workspace_scope(
        "validation-chat",
        lambda scoped_root: {"scoped_root": scoped_root},
        {"path": workspace})
    if result.startswith("error:"):
        raise AssertionError("set_workspace_scope failed: %s" % result)
    return {}


class SkillsEndToEndValidationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp()
        self._ws_a = tempfile.mkdtemp(dir=self._tmp, prefix="ws-a-")
        self._ws_b = tempfile.mkdtemp(dir=self._tmp, prefix="ws-b-")
        _make_skill(
            os.path.join(self._ws_a, skills_module.WORKSPACE_DIR_NAME),
            "goal-drafting", "Workspace override description.", _MARKER)

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    # -- check 1: listing reaches a chat offered board tools ---------

    def test_chat_with_board_tools_receives_the_listing(self):
        built = chat_engine.build_chat_messages([], workspace=self._ws_b,
                                                tool_specs=CHAT_TOOL_SPECS)
        system = built[0]["content"]
        self.assertIn("Skills available", system)
        self.assertIn("goal-drafting", system)
        self.assertIn("working-with-the-board", system)
        # read_skill itself is in the offered specs (the listing
        # names the tool the model should call).
        names = {s["function"]["name"] for s in CHAT_TOOL_SPECS}
        self.assertIn("read_skill", names)

    # -- check 2: the built-in skills resolve to real content -------

    def test_goal_drafting_returns_the_builtin_recipe(self):
        result = read_skill_tool({"name": "goal-drafting"},
                                 workspace=self._ws_b)
        self.assertIn("[built-in skill: goal-drafting]", result)
        self.assertIn("five parts", result.lower())
        # The header carries the built-in folder's absolute location.
        self.assertIn("directory: %s" % os.path.join(
            skills_module.BUILT_IN_ROOT, "goal-drafting"), result)

    def test_board_skill_returns_the_playbooks(self):
        result = read_skill_tool({"name": "working-with-the-board"},
                                 workspace=self._ws_b)
        self.assertIn("[built-in skill: working-with-the-board]", result)
        # The playbooks the board note used to carry, now skill-owned.
        lowered = result.lower()
        for fragment in ("composition", "depends_on", "worktree"):
            self.assertIn(fragment, lowered)

    # -- check 3: a workspace override wins and is labelled ---------

    def test_workspace_override_wins_and_is_labelled(self):
        _set_scope(self._ws_a)
        result = read_skill_tool({"name": "goal-drafting"},
                                 workspace=self._ws_a)
        self.assertIn("[workspace skill: goal-drafting]", result)
        self.assertIn(_MARKER, result)
        # The level-1 listing labels the override as a workspace skill.
        listing = skills_module.build_skill_listing(
            None, workspace=self._ws_a)
        self.assertIn("- goal-drafting: Workspace override "
                      "description. (workspace)", listing)

    # -- check 4: built-ins survive a scope swap --------------------

    def test_builtins_resolve_after_scope_swap(self):
        # Hop into a workspace with no .skills/ at all.
        _set_scope(self._ws_b)
        result = read_skill_tool({"name": "goal-drafting"},
                                 workspace=self._ws_b)
        self.assertIn("[built-in skill: goal-drafting]", result)
        # Hop into an absolute-path scope the resolver never sees as a
        # path source: even with a bogus workspace the built-ins are
        # server-resolved (the scope moves file tools, not skills).
        result = read_skill_tool({"name": "goal-drafting"},
                                 workspace=None)
        self.assertIn("[built-in skill: goal-drafting]", result)

    # -- check 5: path traversal is rejected ------------------------

    def test_traversal_names_are_rejected_by_the_tool(self):
        for bad in ("../evil", "C:\\evil", "..", "a/b"):
            result = read_skill_tool({"name": bad})
            self.assertTrue(result.startswith("error:"),
                            "expected rejection for %r, got %r"
                            % (bad, result))

    def test_registry_dispatch_rejects_traversal(self):
        # Same contract through the chat registry's dispatch (the
        # shared-resolver fallback path): an error result, not an
        # exception.
        outcome = chat_execute_tool(
            "read_skill", {"name": "..\\..\\secret"},
            workspace=Path(self._tmp), shell=["/bin/sh"],
            shell_kind="posix", timeout=5, max_output=1000)
        self.assertIn("error", outcome.result)

    # -- check 6: presence gating holds ------------------------------

    def test_listing_is_independent_of_the_offered_tool_set(self):
        # A tool set without a board tool still gets the listing:
        # skills are not board knowledge.
        built = chat_engine.build_chat_messages(
            [], workspace=self._ws_a,
            tool_specs=[{"function": {"name": "run_command"}},
                        {"function": {"name": "read_file"}}])
        self.assertIn("Skills available", built[0]["content"])
        # Only the classifier path (no tool specs at all) gets none.
        built = chat_engine.build_chat_messages([], workspace=self._ws_a)
        self.assertNotIn("Skills available", built[0]["content"])


class RegistryValidationTest(unittest.TestCase):
    def test_read_skill_is_in_both_registries(self):
        # read_skill is offered by both consumers: the chat registry
        # (board-context knowledge) and the v2 loop registry (the loop
        # resolves skills against its workspace with the ``loop``
        # consumer's enable map — see ralphman/loop/tool_seams.py).
        from tools.chat_support.chat_registry import TOOLS as CHAT_SPECS
        from tools.feature_board.loop_registry_v2 import TOOLS as V2_SPECS
        self.assertIn("read_skill",
                      {s["function"]["name"] for s in CHAT_SPECS})
        self.assertIn("read_skill",
                      {s["function"]["name"] for s in V2_SPECS})

    def test_dispatch_metadata_labels_the_call_with_the_skill_name(self):
        metadata = chat_tool_metadata("read_skill",
                                      {"name": "goal-drafting"})
        self.assertEqual(metadata["label"],
                         'read_skill "goal-drafting"')


if __name__ == "__main__":
    unittest.main()
