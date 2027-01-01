#!/usr/bin/env python3
"""Shared-worktree scenarios for linked feature groups.

Covers the ``WorktreeMixin`` behaviour when a feature carries a
``depends_on`` feature-link: a linked feature whose predecessor already
has a worktree ADOPTS the predecessor's path/branch/base_sha triple
and creates nothing (the whole linked group commits to one branch),
and an explicit removal is refused while an unfinished linked feature
still references the same worktree.

Same fakes-at-every-boundary discipline as the base worktree tests:
the create/remove/head-sha seams are injected callables, so no real
git ever runs here.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_shared_worktree -v
"""

import logging
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "migrations"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from coordinator_helpers import (  # noqa: E402
    CoordinatorTestBase,
)

FAKE_BASE_SHA = "b" * 40


class SharedWorktreeTest(CoordinatorTestBase):
    """Linked features commit to the predecessor's branch, not a new one."""

    def setUp(self):
        super().setUp()
        self.create_calls = []
        self.remove_calls = []
        base = os.path.join(self.tmpdir, "base")
        root = os.path.join(self.tmpdir, "worktrees")
        self.base = base
        self.root = root

        self.dir_exists = {}  # fake presence registry: path -> bool

        def fake_create(*, base_repo, worktree_root, branch, base_ref):
            self.create_calls.append(
                {"base_repo": base_repo, "worktree_root": worktree_root,
                 "branch": branch, "base_ref": base_ref})
            # No directory is materialized: the ``worktree_dir_exists``
            # seam answers presence from this registry, so the fake's
            # bookkeeping is the record of creation.
            target = os.path.join(worktree_root, branch)
            self.dir_exists[target] = True
            return target

        def fake_remove(path, base_repo):
            self.remove_calls.append((path, base_repo))
            self.dir_exists[path] = False

        def fake_dir_exists(path):
            return bool(self.dir_exists.get(path, False))

        self.coordinator = type(self.coordinator)(
            self.store,
            board_path=self.board_path,
            workspace=self.tmpdir,
            refresh_interval=0.02,
            source_base=base,
            worktree_root=root,
            worktree_create=fake_create,
            worktree_remove=fake_remove,
            worktree_branch_exists=lambda repo, branch: False,
            worktree_dir_exists=fake_dir_exists,
            head_sha=lambda repo: FAKE_BASE_SHA)
        self.coordinator.stop()

    # -- sharing on creation ------------------------------------------------

    def test_linked_feature_shares_the_predecessor_worktree(self):
        root_feature = self.make_feature("Root")
        self.coordinator.ensure_feature_worktree(root_feature["id"])
        self.assertEqual(len(self.create_calls), 1)
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], root_feature["id"],
                                    "depends_on")
        updated = self.coordinator.ensure_feature_worktree(linked["id"])
        # Nothing new was created: the linked row copies the
        # predecessor's triple verbatim.
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(updated["worktree_path"],
                         self.store.get_feature(root_feature["id"])
                         ["worktree_path"])
        self.assertEqual(updated["branch"],
                         self.store.get_feature(root_feature["id"])
                         ["branch"])
        self.assertEqual(updated["base_sha"], FAKE_BASE_SHA)
        # The row is persisted, so the hook's re-entry guard holds.
        stored = self.store.get_feature(linked["id"])
        self.assertEqual(stored["worktree_path"], updated["worktree_path"])
        self.assertEqual(stored["branch"], updated["branch"])

    def test_linked_feature_without_predecessor_worktree_creates(self):
        # The chain root (or a predecessor without a worktree yet) does
        # NOT block creation: the linked feature creates as today.
        predecessor = self.make_feature("Predecessor")
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], predecessor["id"],
                                    "depends_on")
        updated = self.coordinator.ensure_feature_worktree(linked["id"])
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(updated["branch"], "feature/" + linked["id"].lower())
        self.assertEqual(
            updated["worktree_path"],
            os.path.join(self.root, updated["branch"]))
        self.assertIsNone(self.store.get_feature(predecessor["id"])
                          ["worktree_path"])

    def test_hook_path_shares_the_predecessor_worktree(self):
        # The end-to-end shape: the root feature's first goal creates
        # the worktree; the linked feature's first goal adopts it
        # through the on_card_started hook (no second create call).
        root_feature = self.make_feature("Root")
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], root_feature["id"],
                                    "depends_on")
        self.coordinator.on_card_started({"feature_id": root_feature["id"]})
        self.assertEqual(len(self.create_calls), 1)
        self.coordinator.on_card_started({"feature_id": linked["id"]})
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(
            self.store.get_feature(linked["id"])["worktree_path"],
            self.store.get_feature(root_feature["id"])["worktree_path"])

    def test_vanished_predecessor_does_not_break_creation(self):
        # A link row whose predecessor feature no longer exists must
        # not break the hook: the feature creates its own worktree.
        linked = self.make_feature("Linked")
        ghost = self.make_feature("Ghost")
        self.store.add_feature_link(linked["id"], ghost["id"], "depends_on")
        with self.store._board() as conn:
            conn.execute("DELETE FROM features WHERE id = ?", (ghost["id"],))
        updated = self.coordinator.ensure_feature_worktree(linked["id"])
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(updated["branch"], "feature/" + linked["id"].lower())

    def test_related_to_link_does_not_share(self):
        # Only ``depends_on`` links share the worktree; ``related_to``
        # is descriptive and must not couple the branches.
        other = self.make_feature("Other")
        self.coordinator.ensure_feature_worktree(other["id"])
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], other["id"], "related_to")
        updated = self.coordinator.ensure_feature_worktree(linked["id"])
        self.assertEqual(len(self.create_calls), 2)
        self.assertEqual(updated["branch"], "feature/" + linked["id"].lower())

    def test_inbound_link_does_not_share(self):
        # A link pointing AT this feature (this feature is the
        # predecessor, i.e. the ``to_id``) never shares: only outbound
        # depends_on links make a feature adopt ANOTHER feature's
        # worktree. Here the feature is linked-to, so it creates its
        # own worktree and the follower (linked later) shares it.
        feature = self.make_feature("Feature")
        follower = self.make_feature("Follower")
        self.store.add_feature_link(follower["id"], feature["id"],
                                    "depends_on")
        updated = self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(updated["branch"], "feature/" + feature["id"].lower())
        self.coordinator.ensure_feature_worktree(follower["id"])
        # The follower shares the feature's worktree (outbound link);
        # no second worktree is created.
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(
            self.store.get_feature(follower["id"])["worktree_path"],
            self.store.get_feature(feature["id"])["worktree_path"])

    # -- removal refusal while shared ---------------------------------------

    def test_removal_refused_while_an_unfinished_feature_shares(self):
        root_feature = self.make_feature("Root")
        self.coordinator.ensure_feature_worktree(root_feature["id"])
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], root_feature["id"],
                                    "depends_on")
        self.coordinator.ensure_feature_worktree(linked["id"])
        worktree = self.store.get_feature(root_feature["id"])["worktree_path"]
        with self.assertLogs("ralphman.coordinator", level=logging.WARNING) \
                as captured:
            updated = self.coordinator.remove_feature_worktree(
                root_feature["id"])
        self.assertEqual(self.remove_calls, [])
        self.assertEqual(updated["worktree_path"], worktree)
        self.assertTrue(any(root_feature["id"] in line
                            for line in captured.output))

    def test_removal_allowed_once_every_sharer_is_complete(self):
        root_feature = self.make_feature("Root")
        self.coordinator.ensure_feature_worktree(root_feature["id"])
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], root_feature["id"],
                                    "depends_on")
        self.coordinator.ensure_feature_worktree(linked["id"])
        self.store.update_feature(linked["id"], status="complete")
        updated = self.coordinator.remove_feature_worktree(root_feature["id"])
        self.assertEqual(len(self.remove_calls), 1)
        self.assertIsNone(updated["worktree_path"])

    def test_removal_of_an_unshared_worktree_still_removes(self):
        # The refusal must not regress the plain single-feature case.
        feature = self.make_feature("Solo")
        self.coordinator.ensure_feature_worktree(feature["id"])
        updated = self.coordinator.remove_feature_worktree(feature["id"])
        self.assertEqual(len(self.remove_calls), 1)
        self.assertIsNone(updated["worktree_path"])


if __name__ == "__main__":
    unittest.main()
