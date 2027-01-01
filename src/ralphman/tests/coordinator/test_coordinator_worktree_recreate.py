#!/usr/bin/env python3
"""Re-creation scenarios for the worktree hook's verification guard.

The hook no longer trusts the stored ``worktree_path`` column: when the
recorded worktree is absent (directory gone, or a moved checkout whose
canonical location survives), the stale triple is verified and repaired
before any creation episode runs. Covers each episode outcome:

* stale column + gone directory + branch gone → fresh create;
* gone directory + fully-merged surviving branch → branch deleted,
  fresh create; a deletion failure aborts (never forces);
* gone directory + unmerged surviving branch → reuse WITHOUT ``-b``
  (the commits are never destroyed);
* checkout-moved canonical location → row-only repair, no creation;
* a card without ``feature_id`` never trips the hook.

Same fakes-at-every-boundary discipline as the base worktree tests:
the create/remove/branch-state seams are injected callables, so no
real git ever runs here (real-git coverage lives in ``tests/
test_worktree.py``).

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_worktree_recreate -v
"""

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


class WorktreeRecreationTest(CoordinatorTestBase):
    """Stale-column verification episodes with all git seams faked."""

    def setUp(self):
        super().setUp()
        self.create_calls = []
        self.reuse_calls = []
        base = os.path.join(self.tmpdir, "base")
        root = os.path.join(self.tmpdir, "worktrees")
        self.base = base
        self.root = root
        # Fake presence registry: the fakes record creation/removal,
        # the ``worktree_dir_exists`` seam reads it back (no real
        # directories are needed by the hook).
        self.dir_exists = {}

        def fake_create(*, base_repo, worktree_root, branch, base_ref):
            self.create_calls.append(
                {"base_repo": base_repo, "worktree_root": worktree_root,
                 "branch": branch, "base_ref": base_ref})
            target = os.path.join(worktree_root, branch)
            self.dir_exists[target] = True
            return target

        def fake_create_reuse(*, base_repo, worktree_root, branch):
            self.reuse_calls.append(
                {"base_repo": base_repo, "worktree_root": worktree_root,
                 "branch": branch})
            target = os.path.join(worktree_root, branch)
            self.dir_exists[target] = True
            return target

        self.coordinator = type(self.coordinator)(
            self.store,
            board_path=self.board_path,
            workspace=self.tmpdir,
            refresh_interval=0.02,
            source_base=base,
            worktree_root=root,
            worktree_create=fake_create,
            worktree_create_reuse=fake_create_reuse,
            worktree_branch_exists=lambda repo, branch: False,
            worktree_dir_exists=lambda path: bool(self.dir_exists.get(path)),
            head_sha=lambda repo: FAKE_BASE_SHA)
        self.coordinator.stop()  # replace the base's un-injected instance

    def _hook_worktree_error(self, message):
        """The WorktreeError class the hook's except clause matches.

        The hook binds its own (package-qualified) twin in this
        process; raising the unqualified twin would fall through to
        the generic handler and skip the merge-specific log.
        """
        import ralphman.coordinator.worktree_hooks as hooks
        return hooks.WorktreeError(message)

    # -- stale-column verification episodes ---------------------------------

    def test_stale_column_with_gone_directory_recreates_fresh(self):
        # The common workflow: an agent deleted the worktree with plain
        # ``git worktree remove`` without touching the features row.
        # The truthy-but-dead column must NOT be trusted: the hook
        # verifies the directory and creates again (branch gone).
        feature = self.make_feature()
        dead = os.path.join(self.root, "feature/" + feature["id"].lower())
        self.store.update_feature(feature["id"], worktree_path=dead,
                                  branch="feature/" + feature["id"].lower())
        self.coordinator.on_card_started({"feature_id": feature["id"]})
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(self.reuse_calls, [])
        stored = self.store.get_feature(feature["id"])
        self.assertEqual(stored["worktree_path"], dead)
        self.assertEqual(stored["branch"], "feature/" + feature["id"].lower())
        self.assertEqual(stored["base_sha"], FAKE_BASE_SHA)

    def test_gone_directory_with_fully_merged_branch_deletes_and_recreates(self):
        # The branch survived the worktree deletion and is fully
        # merged (its tip is an ancestor of the base HEAD): the stale
        # ref is deleted and the worktree is created fresh — deleting
        # a fully-merged branch destroys nothing.
        feature = self.make_feature()
        branch = "feature/" + feature["id"].lower()
        delete_calls = []
        self.coordinator._worktree_branch_exists_fn = (
            lambda repo, br: True)
        self.coordinator._worktree_branch_is_ancestor_fn = (
            lambda repo, br, other: True)
        self.coordinator._worktree_branch_delete_fn = (
            lambda repo, br: delete_calls.append((repo, br)))
        updated = self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(delete_calls, [(self.base, branch)])
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(self.reuse_calls, [])
        self.assertEqual(self.create_calls[0]["branch"], branch)
        self.assertEqual(self.create_calls[0]["base_ref"], FAKE_BASE_SHA)
        self.assertEqual(updated["worktree_path"],
                         os.path.join(self.root, branch))

    def test_merged_branch_delete_failure_aborts_creation(self):
        # A failing stale-branch deletion surfaces a logged error and
        # aborts the episode: the target is never overwritten by force.
        feature = self.make_feature()
        self.coordinator._worktree_branch_exists_fn = (
            lambda repo, br: True)
        self.coordinator._worktree_branch_is_ancestor_fn = (
            lambda repo, br, other: True)

        def failing_delete(repo, br):
            raise self._hook_worktree_error("git said no")

        self.coordinator._worktree_branch_delete_fn = failing_delete
        with self.assertLogs("ralphman.coordinator") as captured:
            updated = self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertIsNone(updated)
        self.assertEqual(self.create_calls, [])
        self.assertTrue(any("could not be deleted" in line
                            for line in captured.output))

    def test_gone_directory_with_unmerged_branch_is_reused(self):
        # The branch survives with unmerged commits: the worktree is
        # re-attached WITHOUT ``-b`` (the call shape must not create
        # a branch), preserving the commits; the base_sha column is
        # re-resolved to the current base HEAD like every other
        # creation episode.
        feature = self.make_feature()
        branch = "feature/" + feature["id"].lower()
        self.store.update_feature(feature["id"], branch=branch,
                                  base_sha="c" * 40)
        self.coordinator._worktree_branch_exists_fn = (
            lambda repo, br: True)
        self.coordinator._worktree_branch_is_ancestor_fn = (
            lambda repo, br, other: False)
        updated = self.coordinator.ensure_feature_worktree(feature["id"])
        # The create call shape: no -b, no base_ref — the branch is
        # attached as-is.
        self.assertEqual(self.create_calls, [])
        self.assertEqual(len(self.reuse_calls), 1)
        self.assertEqual(self.reuse_calls[0],
                         {"base_repo": self.base,
                          "worktree_root": self.root,
                          "branch": branch})
        self.assertEqual(updated["worktree_path"],
                         os.path.join(self.root, branch))
        self.assertEqual(updated["branch"], branch)
        self.assertEqual(updated["base_sha"], FAKE_BASE_SHA)

    def test_checkout_moved_canonical_location_repairs_without_creating(self):
        # The recorded path is stale, but the canonical
        # ``<worktree root>/<branch>`` location exists (the branch
        # survives a checkout move): the row is repaired to the
        # canonical location — a repair, NOT a creation episode.
        feature = self.make_feature()
        branch = "feature/" + feature["id"].lower()
        canonical = os.path.join(self.root, branch)
        self.dir_exists.clear()  # the setUp registry must not answer here
        self.coordinator._worktree_dir_exists_fn = (
            lambda path: path == canonical)
        self.store.update_feature(
            feature["id"],
            worktree_path=os.path.join(self.tmpdir, "old-checkout", branch),
            branch=branch)
        updated = self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(self.create_calls, [])
        self.assertEqual(self.reuse_calls, [])
        self.assertEqual(updated["worktree_path"],
                         os.path.normpath(canonical))
        stored = self.store.get_feature(feature["id"])
        self.assertEqual(stored["worktree_path"],
                         os.path.normpath(canonical))
        self.assertEqual(stored["branch"], branch)

    def test_plain_card_never_creates_a_worktree(self):
        # Every card carries a feature (store invariant), but a card
        # without feature_id must not trip the hook.
        self.coordinator.on_card_started({"id": "x"})
        self.assertEqual(self.create_calls, [])


if __name__ == "__main__":
    unittest.main()
