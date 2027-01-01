#!/usr/bin/env python3
"""Feature-worktree lifecycle tests for the coordinator (Phase 5.3).

Covers the ``WorktreeMixin`` (ralphman/coordinator/worktree_hooks.py)
end to end with fakes at every external boundary — no real git: the
create/remove/head-sha seams are injected callables, so the coordinator
tests never shell out. Real-git coverage lives in the worktree helper
module's own fixture-repo tests.

Scenarios:

* the first goal entering ``wip`` creates the feature's worktree
  exactly once, persisting the worktree_path/branch/base_sha triple;
* a second goal of the same feature does not recreate (re-entry
  safety);
* feature-complete does NOT remove the worktree (the merge agent may
  not have run — settled decision);
* explicit removal (``remove_feature_worktree``) clears the triple;
* the loop runner resolves the card's workspace from the feature's
  ``worktree_path``, falling back to the resolved source checkout;
* the source-root resolution prefers ``RALPH_SOURCE_ROOT`` over
  ``paths.ROOT_DIR`` (the dist/source seam: never trust the dist
  artifact as the worktree base).

Stale-column verification and re-creation episodes live in the sibling
module ``test_coordinator_worktree_recreate.py``.

Run with:  python -m unittest ralphman.tests.coordinator.test_coordinator_worktree -v
"""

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
    FakeResult,
    Scheduler,
)
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
import ralphman.source_root  # noqa: E402
source_root = ralphman.source_root  # noqa: F811
from ralphman.scheduler_service import loop_runner  # noqa: E402

FAKE_BASE_SHA = "a" * 40


class WorktreeCoordinatorTest(CoordinatorTestBase):
    """Coordinator lifecycle scenarios with all git seams faked."""

    def setUp(self):
        super().setUp()
        self.create_calls = []
        self.remove_calls = []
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

        def fake_remove(path, base_repo):
            self.remove_calls.append((path, base_repo))
            self.dir_exists[path] = False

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
            worktree_dir_exists=lambda path: bool(self.dir_exists.get(path)),
            head_sha=lambda repo: FAKE_BASE_SHA)
        self.coordinator.stop()  # replace the base's un-injected instance

    def make_wired_scheduler(self, loop_runner_fn):
        """A scheduler with every coordinator hook wired (as services.py does)."""
        return Scheduler(
            self.store, loop_runner_fn, poll_interval=0.01,
            eligibility=self.coordinator.card_eligible,
            order_key=self.coordinator.feature_order_key,
            on_card_started=self.coordinator.on_card_started,
            on_card_done=self.coordinator.on_card_done,
            on_card_failed=self.coordinator.on_card_failed)

    def run_scheduler_to_done(self, scheduler, card_id):
        scheduler.start()
        try:
            self.assertTrue(self.wait_for(
                lambda: self.store.get_card(card_id)["column"] == "done"))
        finally:
            scheduler.stop()

    # -- creation ----------------------------------------------------------

    def test_first_goal_wip_creates_worktree_once(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="todo")
        scheduler = self.make_wired_scheduler(
            lambda c, cancel_event, force_progress_event=None: FakeResult("complete"))
        self.run_scheduler_to_done(scheduler, card["id"])
        self.assertEqual(len(self.create_calls), 1)
        call = self.create_calls[0]
        self.assertEqual(call["base_repo"], self.base)
        self.assertEqual(call["worktree_root"], self.root)
        self.assertEqual(call["base_ref"], FAKE_BASE_SHA)
        self.assertEqual(call["branch"], "feature/" + feature["id"].lower())
        # The triple is persisted on the feature row.
        stored = self.store.get_feature(feature["id"])
        self.assertEqual(stored["worktree_path"],
                         os.path.join(self.root, call["branch"]))
        self.assertEqual(stored["branch"], call["branch"])
        self.assertEqual(stored["base_sha"], FAKE_BASE_SHA)
        self.assertEqual(self.remove_calls, [])

    def test_second_goal_does_not_recreate(self):
        feature = self.make_feature()
        card1 = self.make_card(feature["id"], title="first", column="todo")
        scheduler = self.make_wired_scheduler(
            lambda c, cancel_event, force_progress_event=None: FakeResult("complete"))
        self.run_scheduler_to_done(scheduler, card1["id"])
        self.assertEqual(len(self.create_calls), 1)
        # The feature is complete after the single card; a fresh card
        # re-opens it, and its wip must NOT create a second worktree.
        self.store.update_feature(feature["id"], status="running")
        card2 = self.make_card(feature["id"], title="second", column="todo")
        self.run_scheduler_to_done(scheduler, card2["id"])
        self.assertEqual(len(self.create_calls), 1)
        self.assertEqual(self.remove_calls, [])

    def test_hook_failure_never_kills_the_scheduler(self):
        # The hook contract: a raising on_card_started is logged, never
        # fatal — the loop still runs and the card still completes.
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="todo")

        def broken_hook(_card):
            raise RuntimeError("boom")

        scheduler = self.make_wired_scheduler(
            lambda c, cancel_event, force_progress_event=None: FakeResult("complete"))
        scheduler.on_card_started = broken_hook
        self.run_scheduler_to_done(scheduler, card["id"])
        self.assertEqual(self.create_calls, [])

    # -- no automatic removal ----------------------------------------------

    def test_feature_complete_does_not_remove_worktree(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"], column="todo")
        scheduler = self.make_wired_scheduler(
            lambda c, cancel_event, force_progress_event=None: FakeResult("complete"))
        self.run_scheduler_to_done(scheduler, card["id"])
        self.assertEqual(self.store.get_feature(feature["id"])["status"],
                         "complete")
        # Settled decision: completion never removes the worktree —
        # the merge agent may not have run; auto-removal would destroy
        # unmerged commits.
        self.assertEqual(self.remove_calls, [])
        self.assertTrue(self.store.get_feature(feature["id"])
                        ["worktree_path"])

    # -- explicit removal ----------------------------------------------------

    def test_explicit_removal_clears_the_triple(self):
        feature = self.make_feature()
        self.coordinator.ensure_feature_worktree(feature["id"])
        self.assertEqual(len(self.create_calls), 1)
        updated = self.coordinator.remove_feature_worktree(feature["id"])
        self.assertEqual(len(self.remove_calls), 1)
        self.assertEqual(self.remove_calls[0],
                         (os.path.join(self.root, "feature/"
                                       + feature["id"].lower()),
                          self.base))
        self.assertIsNone(updated["worktree_path"])
        self.assertIsNone(updated["branch"])
        self.assertIsNone(updated["base_sha"])
        stored = self.store.get_feature(feature["id"])
        self.assertIsNone(stored["worktree_path"])
        self.assertIsNone(stored["branch"])
        self.assertIsNone(stored["base_sha"])

    def test_archiving_leaves_the_worktree_alone(self):
        # Archiving never touches the worktree: the git-side removal
        # stays the explicit manual path ('remove_feature_worktree'),
        # and the worktree triple survives archiving untouched.
        feature = self.make_feature()
        self.coordinator.ensure_feature_worktree(feature["id"])
        triple = self.store.get_feature(feature["id"])
        self.store.archive_feature(feature["id"])
        self.assertEqual(self.remove_calls, [])
        stored = self.store.get_feature(feature["id"])
        self.assertEqual(stored["status"], "archived")
        for field in ("worktree_path", "branch", "base_sha"):
            self.assertEqual(stored[field], triple[field])

    def test_removal_without_worktree_is_a_noop(self):
        feature = self.make_feature()
        updated = self.coordinator.remove_feature_worktree(feature["id"])
        self.assertEqual(self.remove_calls, [])
        self.assertIsNone(updated["worktree_path"])

    def test_removal_git_failure_keeps_the_row(self):
        feature = self.make_feature()
        self.coordinator.ensure_feature_worktree(feature["id"])

        def failing_remove(path, base_repo):
            raise RuntimeError("git said no")

        self.coordinator._worktree_remove_fn = failing_remove
        updated = self.coordinator.remove_feature_worktree(feature["id"])
        # The failure is logged and the row is left untouched.
        self.assertTrue(updated["worktree_path"])


class SourceRootResolutionTest(CoordinatorTestBase):
    """The dist/source seam: the base is never the dist artifact."""

    def test_env_root_wins_over_root_dir(self):
        checkout = os.path.join(self.tmpdir, "checkout")
        os.makedirs(checkout, exist_ok=True)
        old_env = os.environ.get(source_root.SOURCE_ROOT_ENV)
        old_root = paths.ROOT_DIR
        try:
            os.environ[source_root.SOURCE_ROOT_ENV] = checkout
            paths.ROOT_DIR = os.path.join(self.tmpdir, "dist", "ralphman")
            self.assertEqual(source_root.resolve_source_base(),
                             os.path.abspath(checkout))
        finally:
            paths.ROOT_DIR = old_root
            if old_env is None:
                os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
            else:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env

    def test_missing_root_dir_without_env_falls_back_to_root_dir(self):
        # Documented fallback rule: no signal -> trust ROOT_DIR (the
        # dist-without-signals launch mode is unsupported but must not
        # crash a plain checkout run).
        old_env = os.environ.get(source_root.SOURCE_ROOT_ENV)
        try:
            os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
            self.assertEqual(source_root.resolve_source_base(),
                             os.path.abspath(paths.ROOT_DIR))
        finally:
            if old_env is not None:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env

    def test_worktree_root_default_follows_the_source_checkout(self):
        # The default worktree root anchors at the resolved source
        # checkout, never at a dist-artifact ROOT_DIR: workspace-local
        # state must not live inside the dist copy.
        checkout = os.path.join(self.tmpdir, "checkout")
        os.makedirs(checkout, exist_ok=True)
        old_env = os.environ.get(source_root.SOURCE_ROOT_ENV)
        old_root = paths.ROOT_DIR
        try:
            os.environ[source_root.SOURCE_ROOT_ENV] = checkout
            paths.ROOT_DIR = os.path.join(self.tmpdir, "dist", "ralphman")
            self.assertEqual(source_root.resolve_worktree_root(),
                             os.path.join(checkout, ".worktrees"))
        finally:
            paths.ROOT_DIR = old_root
            if old_env is None:
                os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
            else:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env

    def test_explicit_worktree_root_wins_over_the_source_default(self):
        # Explicit relocation (server --worktree-root flag, forwarded
        # through paths.configure(worktree_root=)) always wins over the
        # source-root-anchored default.
        checkout = os.path.join(self.tmpdir, "checkout")
        os.makedirs(checkout, exist_ok=True)
        explicit = os.path.join(self.tmpdir, "explicit")
        old_env = os.environ.get(source_root.SOURCE_ROOT_ENV)
        try:
            os.environ[source_root.SOURCE_ROOT_ENV] = checkout
            self.assertEqual(source_root.resolve_worktree_root(explicit),
                             os.path.abspath(explicit))
        finally:
            if old_env is None:
                os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
            else:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env

    def test_configure_wires_the_source_root_resolution(self):
        # configure() must delegate the whole worktree-root decision to
        # source_root.resolve_worktree_root (one expression): a
        # re-hardcoded ROOT_DIR default would put worktrees inside the
        # dist artifact on a dist run. Source inspection, the same
        # wiring-pin pattern db_template's tests use — the resolver
        # rules are unit-tested above; this pins the call shape.
        import inspect
        source = inspect.getsource(paths.configure)
        self.assertIn("resolve_worktree_root(worktree_root)", source)

    def test_coordinator_base_prefers_the_source_checkout(self):
        # The coordinator's default base resolution (no seam override)
        # honours the env var even when ROOT_DIR points at dist/.
        checkout = os.path.join(self.tmpdir, "checkout")
        os.makedirs(checkout, exist_ok=True)
        coordinator = type(self.coordinator)(
            self.store, board_path=self.board_path,
            workspace=self.tmpdir, refresh_interval=0.02)
        old_env = os.environ.get(source_root.SOURCE_ROOT_ENV)
        old_root = paths.ROOT_DIR
        try:
            os.environ[source_root.SOURCE_ROOT_ENV] = checkout
            paths.ROOT_DIR = os.path.join(self.tmpdir, "dist", "ralphman")
            self.assertEqual(coordinator._resolve_worktree_base(),
                             os.path.abspath(checkout))
        finally:
            paths.ROOT_DIR = old_root
            if old_env is None:
                os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
            else:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env


class LoopRunnerWorkspaceTest(CoordinatorTestBase):
    """``resolve_workspace_directory``: the feature decides the workspace."""

    def setUp(self):
        super().setUp()
        # resolve_workspace_directory reads paths.get_board_store();
        # point paths at this test's already-open template store.
        self._orig_store = paths.board_store
        paths.board_store = self.store

    def tearDown(self):
        paths.board_store = self._orig_store
        super().tearDown()

    def test_feature_worktree_path_is_the_workspace(self):
        feature = self.make_feature()
        worktree = os.path.join(self.tmpdir, "wt", "feature-x")
        os.makedirs(worktree, exist_ok=True)
        self.store.update_feature(feature["id"], worktree_path=worktree)
        card = self.make_card(feature["id"])
        self.assertEqual(
            loop_runner.resolve_workspace_directory(card), worktree)

    def test_stale_worktree_path_is_rederived_under_the_worktree_root(self):
        # A stored worktree_path whose directory no longer exists (the
        # workspace checkout moved) must be re-resolved to the
        # canonical location under the CURRENT worktree root: the loop
        # must never silently run in the stale checkout. The stored
        # row is NOT rewritten — resolution is read-side only.
        feature = self.make_feature()
        branch = __import__("worktree").branch_name_for(feature["id"])
        self.store.update_feature(feature["id"], branch=branch)
        old_root = os.path.join(self.tmpdir, "old-checkout", ".worktrees")
        worktree = os.path.join(old_root, *branch.split("/"))
        # The stored path points into a checkout that has been moved
        # away (directory removed after the copy).
        os.makedirs(worktree, exist_ok=True)
        self.store.update_feature(feature["id"], worktree_path=worktree)
        card = self.make_card(feature["id"])
        new_root = os.path.join(self.tmpdir, "new-checkout", ".worktrees")
        moved = os.path.join(new_root, *branch.split("/"))
        os.makedirs(moved, exist_ok=True)
        # Simulate the checkout move: the old worktree directory is
        # gone (copy + remove), the stored row still names it.
        import shutil
        shutil.rmtree(worktree, ignore_errors=True)
        old_root_dir = paths.WORKTREE_ROOT_DIR
        try:
            paths.WORKTREE_ROOT_DIR = new_root
            resolved = loop_runner.resolve_feature_worktree(card)
            self.assertEqual(resolved, moved)
            self.assertEqual(
                loop_runner.resolve_workspace_directory(card), moved)
        finally:
            paths.WORKTREE_ROOT_DIR = old_root_dir
            shutil.rmtree(new_root, ignore_errors=True)

    def test_stale_worktree_without_any_location_falls_back_to_source(self):
        # A stale stored path with no canonical directory under the
        # current worktree root falls back to the source checkout,
        # logged at debug (never crashes the loop).
        feature = self.make_feature()
        stale = os.path.join(self.tmpdir, "moved-checkout", "wt")
        self.store.update_feature(feature["id"], worktree_path=stale)
        card = self.make_card(feature["id"])
        old_env = os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
        import logging
        try:
            with self.assertLogs("ralphman.scheduler_service.loop_runner",
                                 level=logging.DEBUG) as captured:
                resolved = loop_runner.resolve_workspace_directory(card)
            self.assertEqual(resolved, os.path.abspath(paths.ROOT_DIR))
            self.assertTrue(any(stale in line for line in captured.output))
        finally:
            if old_env is not None:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env

    def test_feature_without_worktree_falls_back_to_source(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"])
        old_env = os.environ.get(source_root.SOURCE_ROOT_ENV)
        try:
            os.environ.pop(source_root.SOURCE_ROOT_ENV, None)
            self.assertEqual(
                loop_runner.resolve_workspace_directory(card),
                os.path.abspath(paths.ROOT_DIR))
        finally:
            if old_env is not None:
                os.environ[source_root.SOURCE_ROOT_ENV] = old_env

    def test_featureless_card_falls_back_to_source(self):
        self.assertEqual(
            loop_runner.resolve_workspace_directory({"id": "c1"}),
            os.path.abspath(paths.ROOT_DIR))

    def test_vanished_feature_falls_back_to_source(self):
        # A vanished feature row must never fail the loop.
        card = {"id": "c2",
                "feature_id": "0123456789abcdef0123456789abcdef"}
        self.assertEqual(
            loop_runner.resolve_workspace_directory(card),
            os.path.abspath(paths.ROOT_DIR))


class ResolveFeatureWorktreeTest(CoordinatorTestBase):
    """``resolve_feature_worktree``: the worktree flag for the prompt.

    The scheduler passes ``worktree=True`` to the loop engine exactly
    when this returns a path, so the system prompt carries the
    worktree clause (commit locally, never merge or push) only for
    feature-worktree runs.
    """

    def setUp(self):
        super().setUp()
        self._orig_store = paths.board_store
        paths.board_store = self.store

    def tearDown(self):
        paths.board_store = self._orig_store
        super().tearDown()

    def test_feature_with_worktree_returns_the_path(self):
        feature = self.make_feature()
        worktree = os.path.join(self.tmpdir, "wt", "feature-y")
        os.makedirs(worktree, exist_ok=True)
        self.store.update_feature(feature["id"], worktree_path=worktree)
        card = self.make_card(feature["id"])
        self.assertEqual(loop_runner.resolve_feature_worktree(card),
                         worktree)

    def test_feature_without_worktree_returns_none(self):
        feature = self.make_feature()
        card = self.make_card(feature["id"])
        self.assertIsNone(loop_runner.resolve_feature_worktree(card))

    def test_featureless_card_returns_none(self):
        self.assertIsNone(loop_runner.resolve_feature_worktree({"id": "c1"}))

    def test_vanished_feature_returns_none(self):
        # A vanished feature row is logged, never fatal: the loop
        # falls back to the source checkout WITHOUT the clause.
        card = {"id": "c2",
                "feature_id": "0123456789abcdef0123456789abcdef"}
        self.assertIsNone(loop_runner.resolve_feature_worktree(card))


if __name__ == "__main__":
    unittest.main()
