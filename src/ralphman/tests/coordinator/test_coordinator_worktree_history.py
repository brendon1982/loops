#!/usr/bin/env python3
"""History-row scenarios for the worktree hook's creation episodes.

Every successful creation episode appends exactly one
``worktree_created`` row to the feature's history
(``card_history`` with the feature id as ``card_id``), carrying the
branch and worktree path as a JSON ``detail``. Covers:

* the fresh create writes one row with the episode's detail;
* a re-entry (directory already present) writes nothing;
* the stale-branch deletion-and-recreate and the unmerged-branch
  reuse outcomes each write one row;
* the linked-shared adoption writes one row;
* the checkout-moved REPAIR path (no new worktree) writes nothing;
* N episodes accumulate as N rows in order.

Same fakes-at-every-boundary discipline as the sibling worktree
modules: the create/branch-state/dir-existence seams are injected
callables, so no real git ever runs here.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_worktree_history -v
"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "migrations"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from coordinator_helpers import CoordinatorTestBase  # noqa: E402

FAKE_BASE_SHA = "a" * 40


class WorktreeHistoryTest(CoordinatorTestBase):
    """One worktree_created history row per successful episode."""

    def setUp(self):
        super().setUp()
        self.create_calls = []
        self.reuse_calls = []
        base = os.path.join(self.tmpdir, "base")
        root = os.path.join(self.tmpdir, "worktrees")
        self.base = base
        self.root = root
        # Fake presence registry: the fakes record creation/removal,
        # the ``worktree_dir_exists`` seam reads it back.
        self.dir_exists = {}

        def fake_create(*, base_repo, worktree_root, branch, base_ref):
            self.create_calls.append(branch)
            target = os.path.join(worktree_root, branch)
            self.dir_exists[target] = True
            return target

        def fake_create_reuse(*, base_repo, worktree_root, branch):
            self.reuse_calls.append(branch)
            target = os.path.join(worktree_root, branch)
            self.dir_exists[target] = True
            return target

        def fake_remove(path, base_repo):
            self.dir_exists[path] = False

        self.coordinator = type(self.coordinator)(
            self.store,
            board_path=self.board_path,
            workspace=self.tmpdir,
            refresh_interval=0.02,
            source_base=base,
            worktree_root=root,
            worktree_create=fake_create,
            worktree_create_reuse=fake_create_reuse,
            worktree_remove=fake_remove,
            worktree_branch_exists=lambda repo, branch: False,
            worktree_dir_exists=lambda path: bool(self.dir_exists.get(path)),
            head_sha=lambda repo: FAKE_BASE_SHA)
        self.coordinator.stop()  # replace the base's un-injected instance

    def _creation_rows(self, feature_id):
        return [row for row in self.store.feature_history(feature_id)
                if row["reason"] == "worktree_created"]

    # -- fresh create ---------------------------------------------------------

    def test_fresh_create_writes_one_history_row_with_detail(self):
        feature = self.make_feature()
        self.coordinator.ensure_feature_worktree(feature["id"])
        rows = self._creation_rows(feature["id"])
        self.assertEqual(len(rows), 1)
        branch = "feature/" + feature["id"].lower()
        self.assertEqual(json.loads(rows[0]["detail"]),
                         {"branch": branch,
                          "worktree_path": os.path.join(self.root, branch)})

    def test_reentry_with_present_directory_writes_no_row(self):
        feature = self.make_feature()
        self.coordinator.ensure_feature_worktree(feature["id"])
        # The second call finds the directory present: a re-entry
        # no-op, not a creation episode — no second row.
        self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(len(self._creation_rows(feature["id"])), 1)
        self.assertEqual(len(self.create_calls), 1)

    # -- branch-state policy outcomes -----------------------------------------

    def test_merged_branch_recreate_writes_one_row(self):
        feature = self.make_feature()
        branch = "feature/" + feature["id"].lower()
        self.coordinator._worktree_branch_exists_fn = (
            lambda repo, br: True)
        self.coordinator._worktree_branch_is_ancestor_fn = (
            lambda repo, br, other: True)
        self.coordinator._worktree_branch_delete_fn = (
            lambda repo, br: None)
        self.coordinator.ensure_feature_worktree(feature["id"])
        rows = self._creation_rows(feature["id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0]["detail"])["branch"], branch)

    def test_unmerged_branch_reuse_writes_one_row(self):
        feature = self.make_feature()
        branch = "feature/" + feature["id"].lower()
        self.store.update_feature(feature["id"], branch=branch)
        self.coordinator._worktree_branch_exists_fn = (
            lambda repo, br: True)
        self.coordinator._worktree_branch_is_ancestor_fn = (
            lambda repo, br, other: False)
        self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(len(self.reuse_calls), 1)
        rows = self._creation_rows(feature["id"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0]["detail"])["worktree_path"],
                         os.path.join(self.root, branch))

    def test_creation_failure_writes_no_row(self):
        # A failed creation episode logs and returns None: no history
        # row (the row records SUCCESSFUL episodes only).
        def failing_create(**kwargs):
            import ralphman.coordinator.worktree_hooks as hooks
            raise hooks.WorktreeError("git said no")

        self.coordinator._worktree_create_fn = failing_create
        feature = self.make_feature()
        self.assertIsNone(
            self.coordinator.ensure_feature_worktree(feature["id"]))
        self.assertEqual(self._creation_rows(feature["id"]), [])

    # -- linked-shared adoption -------------------------------------------------

    def test_linked_shared_adoption_writes_one_row(self):
        root_feature = self.make_feature("Root")
        self.coordinator.ensure_feature_worktree(root_feature["id"])
        linked = self.make_feature("Linked")
        self.store.add_feature_link(linked["id"], root_feature["id"],
                                    "depends_on")
        updated = self.coordinator.ensure_feature_worktree(linked["id"])
        self.assertEqual(len(self.create_calls), 1)  # nothing new created
        rows = self._creation_rows(linked["id"])
        self.assertEqual(len(rows), 1)
        detail = json.loads(rows[0]["detail"])
        self.assertEqual(detail["branch"], updated["branch"])
        self.assertEqual(detail["worktree_path"], updated["worktree_path"])

    # -- the repair path writes nothing -----------------------------------------

    def test_checkout_moved_repair_writes_no_row(self):
        # The stale-column repair (the canonical location exists) is
        # not a creation episode: the row is re-pointed, no history
        # row is appended.
        feature = self.make_feature()
        branch = "feature/" + feature["id"].lower()
        canonical = os.path.join(self.root, branch)
        self.store.update_feature(
            feature["id"],
            worktree_path=os.path.join(self.tmpdir, "old-checkout", branch),
            branch=branch)
        self.coordinator._worktree_dir_exists_fn = (
            lambda path: path == canonical)
        updated = self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(updated["worktree_path"],
                         os.path.normpath(canonical))
        self.assertEqual(self._creation_rows(feature["id"]), [])

    # -- accumulation ------------------------------------------------------------

    def test_multiple_episodes_accumulate_in_order(self):
        # Two episodes (create, then remove + re-create) produce two
        # rows: the table is append-only, so N episodes are N rows.
        feature = self.make_feature()
        self.coordinator.ensure_feature_worktree(feature["id"])
        self.coordinator.remove_feature_worktree(feature["id"])
        self.coordinator.ensure_feature_worktree(feature["id"])
        rows = self._creation_rows(feature["id"])
        self.assertEqual(len(rows), 2)
        self.assertEqual([json.loads(r["detail"])["worktree_path"]
                          for r in rows],
                         [os.path.join(self.root, "feature/"
                                       + feature["id"].lower())] * 2)


if __name__ == "__main__":
    unittest.main()
