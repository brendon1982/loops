#!/usr/bin/env python3
"""The working-with-the-board skill states the feature-link mechanics.

Feature-level ``depends_on`` links gate the whole dependent feature
and the linked group shares one worktree/branch. The skill is the
authoritative machine-readable copy of the board playbooks, so its
claims are pinned here: the old card-only framing (``depends_on``
exists only between goals, cross-feature gating is manual with no
link mechanism) must not return silently.

Run with:  python -m unittest ralphman.tests.board.test_board_skill_feature_links -v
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

import ralphman.shared.skills as skills_module  # noqa: E402

_SKILL_NAME = "working-with-the-board"


def _read_skill() -> str:
    """The built-in skill's text (resolved through the shared resolver)."""
    content, origin, _dir = skills_module.read_skill_text(_SKILL_NAME,
                                                          workspace=None)
    assert origin == skills_module.ORIGIN_BUILT_IN, (
        "built-in %s skill must resolve" % _SKILL_NAME)
    return content


class SkillFeatureLinkClaimsTest(unittest.TestCase):
    def test_skill_states_feature_level_gating(self):
        text = _read_skill()
        self.assertIn("predecessor feature completes", text)

    def test_skill_states_the_shared_worktree_mechanics(self):
        text = _read_skill()
        self.assertIn("ADOPTS", text)
        self.assertIn("merges once", text)

    def test_skill_states_the_linked_group_composition_recipe(self):
        # The linked path must be documented as collapsing the
        # orchestrator's job: create both, link, watch the dependent,
        # merge the group once. The manual gate must stay framed as
        # the unlinked fallback only.
        text = _read_skill()
        self.assertIn("the short composition recipe", text)
        self.assertIn("feature_watch` the DEPENDENT feature", text)
        self.assertIn("merge choreography once for the whole", text)
        self.assertIn("manual gate exists ONLY for dependencies you",
                      text)

    def test_skill_states_the_trunk_identity_check(self):
        # The reconciled suite proves the reconciled state, not that
        # the trunk is still at the commit it ran against; the skill
        # must mandate the identity check before the trunk merge.
        text = _read_skill()
        self.assertIn("Trunk-identity check", text)
        self.assertIn("git rev-parse", text)
        self.assertIn("re-verify the identity before merging", text)
        self.assertIn("not that the trunk is", text)

    def test_skill_states_the_post_merge_fast_gates(self):
        # Post-merge static gates on the trunk, with failure treated
        # as an immediate follow-up rather than silence.
        text = _read_skill()
        self.assertIn("Post-merge fast gates on the trunk", text)
        self.assertIn("ruff, semgrep", text)
        self.assertIn("file-size guardrail", text)
        self.assertIn("immediate follow-up fix, never a silently broken trunk", text)

    def test_skill_keeps_the_manual_gate_as_fallback(self):
        # The manual gate survives as the fallback for UNLINKED
        # features — it must be framed as the fallback, not the
        # default, and must not claim feature links do not exist.
        text = _read_skill()
        self.assertIn("manual gate is the fallback", text)
        self.assertNotIn("links exist only between goals", text)
        self.assertNotIn("not between features", text)


if __name__ == "__main__":
    unittest.main()
