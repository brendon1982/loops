"""Tests for the git-worktree helper module (``ralphman.worktree``).

Every test builds throwaway fixture repositories (``git init`` plus one
commit in a temp dir) and never operates on the real checkout. Coverage:
create happy path, create-on-existing-branch behavior, removal (present
directory, deleted directory via explicit path), and the existence /
status checks.

Network guard decision: the module shells out to the local ``git``
binary and touches nothing network-adjacent (no HTTP, no remotes — the
fixture repos have no remote configured). The fail-fast network guard
is still installed per the per-module convention, so a stray network
reach in a future change fails immediately instead of hanging.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
import ralphman.worktree as wt  # noqa: E402
worktree = wt  # noqa: F811  # noqa: E402

# Fail-fast network guard: a missed mock must fail immediately, not
# hang until the harness timeout (per-module installation required).
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: E402,F401


def _git(args, cwd):
    """Run a git command in *cwd*; raise on failure (test setup must be sound)."""
    proc = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise AssertionError(
            "git %s failed in %s: %s" % (args, cwd, proc.stderr.strip())
        )
    return proc.stdout.strip()


def _git_available():
    try:
        subprocess.run(
            ["git", "--version"], capture_output=True, check=True,
        )
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


@unittest.skipUnless(_git_available(), "git binary not available")
class WorktreeHelperTests(unittest.TestCase):
    """Fixture-repo tests: every repo lives in a per-test temp dir."""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="ralphman-worktree-test-")
        self.addCleanup(shutil.rmtree, self._tmp, ignore_errors=True)
        self.base_repo = os.path.join(self._tmp, "base")
        self.worktree_root = os.path.join(self._tmp, "roots")
        os.makedirs(self.base_repo)
        # Deterministic identity and line-ending config: the fixture repo
        # must never depend on the developer's global git config.
        _git(["init", "-q", "."], cwd=self.base_repo)
        _git(["config", "user.email", "test@example.invalid"], cwd=self.base_repo)
        _git(["config", "user.name", "Test"], cwd=self.base_repo)
        _git(["config", "core.autocrlf", "false"], cwd=self.base_repo)
        with open(os.path.join(self.base_repo, "seed.txt"), "w", encoding="utf-8") as fh:
            fh.write("seed\n")
        _git(["add", "."], cwd=self.base_repo)
        _git(["commit", "-qm", "initial commit"], cwd=self.base_repo)
        self.base_sha = _git(["rev-parse", "HEAD"], cwd=self.base_repo)

    # -- helpers ---------------------------------------------------------

    def _create(self, branch="feature/demo", base_ref=None):
        return wt.create_worktree(
            self.base_repo, self.worktree_root, branch, base_ref or self.base_sha
        )

    def _worktree_list(self):
        return _git(["worktree", "list", "--porcelain"], cwd=self.base_repo)

    # -- branch name convention --------------------------------------------

    def test_branch_name_for_slugifies(self):
        self.assertEqual(wt.branch_name_for("Auth Retry 42!"), "feature/auth-retry-42")

    def test_branch_name_for_rejects_symbol_only_id(self):
        with self.assertRaises(wt.WorktreeError):
            wt.branch_name_for("???")

    def test_create_rejects_branch_off_convention(self):
        with self.assertRaises(wt.WorktreeError) as ctx:
            self._create(branch="main")
        self.assertIn("feature/", str(ctx.exception))
        with self.assertRaises(wt.WorktreeError):
            self._create(branch="feature/")

    # -- create happy path ---------------------------------------------------

    def test_create_happy_path(self):
        path = self._create()
        self.assertTrue(os.path.isdir(path))
        # The worktree holds the base commit's content on the new branch.
        with open(os.path.join(path, "seed.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "seed\n")
        head = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path)
        self.assertEqual(head, "feature/demo")
        sha = _git(["rev-parse", "HEAD"], cwd=path)
        self.assertEqual(sha, self.base_sha)
        # Git registers the worktree (compare fully canonical paths: git
        # and os.path.realpath may differ in 8.3 short-name expansion).
        canonical = os.path.realpath(path)
        listed = [
            line[len("worktree "):]
            for line in self._worktree_list().splitlines()
            if line.startswith("worktree ")
        ]
        self.assertIn(canonical, [os.path.realpath(p) for p in listed])
        # A file written in the worktree does not leak into the base.
        with open(os.path.join(path, "extra.txt"), "w", encoding="utf-8") as fh:
            fh.write("x\n")
        self.assertFalse(os.path.exists(os.path.join(self.base_repo, "extra.txt")))

    def test_create_creates_missing_worktree_root(self):
        deep_root = os.path.join(self._tmp, "deep", "nested", "roots")
        path = wt.create_worktree(self.base_repo, deep_root, "feature/nested", self.base_sha)
        self.assertTrue(os.path.isdir(path))

    def test_create_on_existing_branch_fails_with_git_stderr(self):
        self._create()
        with self.assertRaises(wt.WorktreeError) as ctx:
            # Same branch, different target dir: git itself refuses the
            # duplicate branch.
            wt.create_worktree(
                self.base_repo,
                os.path.join(self._tmp, "other-roots"),
                "feature/demo",
                self.base_sha,
            )
        # The failure message carries git's stderr, per the module contract.
        self.assertIn("already exists", str(ctx.exception).lower())

    def test_create_on_occupied_target_dir_fails(self):
        first = self._create()
        # Target directory exists already (same branch name): the helper
        # refuses instead of clobbering.
        with self.assertRaises(wt.WorktreeError) as ctx:
            wt.create_worktree(self.base_repo, self.worktree_root, "feature/demo", self.base_sha)
        self.assertIn(first, str(ctx.exception))

    def test_create_on_nonexistent_base_ref_fails(self):
        with self.assertRaises(wt.WorktreeError) as ctx:
            self._create(base_ref="0123456789abcdef0123456789abcdef01234567")
        self.assertNotEqual(str(ctx.exception), "")

    def test_create_rejects_non_repo_base(self):
        plain_dir = os.path.join(self._tmp, "plain")
        os.makedirs(plain_dir)
        with self.assertRaises(wt.WorktreeError):
            wt.create_worktree(plain_dir, self.worktree_root, "feature/x", self.base_sha)

    # -- existence / status checks ------------------------------------------

    def test_status_present_worktree_reports_branch(self):
        path = self._create()
        status = wt.worktree_status(path)
        self.assertTrue(status["present"])
        self.assertEqual(status["branch"], "feature/demo")
        self.assertTrue(status["registered"])

    def test_status_absent_path_reports_not_present(self):
        missing = os.path.join(self._tmp, "never-created")
        status = wt.worktree_status(missing)
        self.assertFalse(status["present"])
        self.assertIsNone(status["branch"])
        self.assertFalse(status["registered"])

    def test_status_deleted_directory_with_repo_hint(self):
        path = self._create()
        shutil.rmtree(path)
        status = wt.worktree_status(path, base_repo=self.base_repo)
        self.assertFalse(status["present"])
        self.assertTrue(status["registered"])  # git metadata still lists it

    def test_status_deleted_directory_without_repo_hint(self):
        # No hint and no repository ancestor: the honest answer is
        # "not registered" rather than an exception.
        path = self._create()
        shutil.rmtree(path)
        status = wt.worktree_status(path)
        self.assertFalse(status["present"])
        self.assertFalse(status["registered"])

    # -- branch state helpers -------------------------------------------------

    def test_branch_exists(self):
        self.assertFalse(wt.branch_exists(self.base_repo, "feature/demo"))
        self._create()
        self.assertTrue(wt.branch_exists(self.base_repo, "feature/demo"))

    def test_branch_is_ancestor(self):
        # A branch at the base commit is an ancestor of it.
        worktree = self._create()
        self.assertTrue(
            wt.branch_is_ancestor(self.base_repo, "feature/demo",
                                  self.base_sha))
        # A branch carrying a new commit is not: commit inside its
        # worktree (the base repo is a plain checkout, and a file
        # there would land on the wrong branch).
        with open(os.path.join(os.path.normpath(worktree), "feature.txt"),
                  mode="w", encoding="utf-8") as fh:
            fh.write("work\n")
        _git(["add", "."], cwd=worktree)
        _git(["commit", "-qm", "unmerged work"], cwd=worktree)
        self.assertFalse(
            wt.branch_is_ancestor(self.base_repo, "feature/demo",
                                  self.base_sha))

    def test_delete_branch_removes_a_merged_ref(self):
        # Delete the ref of a branch whose worktree is gone: a ref
        # checked out in a LIVE worktree is refused by git (correctly),
        # so the scenario removes the worktree first (git unregisters
        # it even with the directory gone) — the stale-registration
        # shape the creation policy re-creates from.
        path = self._create()
        wt.remove_worktree(path, base_repo=self.base_repo)
        wt.delete_branch(self.base_repo, "feature/demo")
        self.assertFalse(wt.branch_exists(self.base_repo, "feature/demo"))

    def test_delete_branch_refuses_an_unmerged_tip(self):
        # ``git branch -d`` refuses an unmerged tip: the error carries
        # git's stderr and the ref survives — unmerged commits are
        # never destroyed through this helper.
        worktree = self._create()  # creates the branch AT the base commit
        with open(os.path.join(os.path.normpath(worktree), "work.txt"),
                  mode="w", encoding="utf-8") as fh:
            fh.write("work\n")
        _git(["add", "."], cwd=worktree)
        _git(["commit", "-qm", "unmerged work"], cwd=worktree)
        self.assertFalse(
            wt.branch_is_ancestor(self.base_repo, "feature/demo",
                                  self.base_sha))
        with self.assertRaises(wt.WorktreeError):
            wt.delete_branch(self.base_repo, "feature/demo")
        self.assertTrue(wt.branch_exists(self.base_repo, "feature/demo"))

    def test_create_for_branch_reuses_an_existing_branch(self):
        worktree = self._create()  # the branch exists (with its own worktree)
        # Give the branch a commit so "attached, not recreated" is
        # observable: the re-attached worktree must hold that tip.
        with open(os.path.join(os.path.normpath(worktree), "work.txt"),
                  mode="w", encoding="utf-8") as fh:
            fh.write("work\n")
        _git(["add", "."], cwd=worktree)
        _git(["commit", "-qm", "branch work"], cwd=worktree)
        branch_tip = _git(["rev-parse", "HEAD"], cwd=worktree)
        wt.remove_worktree(worktree, base_repo=self.base_repo)
        other_root = os.path.join(self._tmp, "other-roots")
        path = wt.create_worktree_for_branch(
            self.base_repo, other_root, "feature/demo")
        self.assertTrue(os.path.isdir(path))
        # The branch (and its commit) is attached, not recreated.
        head = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path)
        self.assertEqual(head, "feature/demo")
        sha = _git(["rev-parse", "HEAD"], cwd=path)
        self.assertEqual(sha, branch_tip)
        with open(os.path.join(os.path.normpath(path), "work.txt"),
                  encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "work\n")

    def test_create_for_branch_refuses_a_missing_branch(self):
        with self.assertRaises(wt.WorktreeError):
            wt.create_worktree_for_branch(
                self.base_repo, self.worktree_root, "feature/nope")

    def test_create_for_branch_refuses_an_occupied_target(self):
        # A stale registration holding the target is surfaced, never
        # force-removed: git itself refuses the duplicate checkout.
        first = self._create()
        self.assertTrue(os.path.isdir(first))
        with self.assertRaises(wt.WorktreeError) as ctx:
            wt.create_worktree_for_branch(
                self.base_repo, self.worktree_root, "feature/demo")
        self.assertIn(first, str(ctx.exception))

    # -- removal --------------------------------------------------------------

    def test_remove_present_worktree(self):
        path = self._create()
        wt.remove_worktree(path)
        self.assertFalse(os.path.isdir(path))
        self.assertNotIn("feature/demo", self._worktree_list())
        # The base repo survives removal.
        self.assertTrue(os.path.isdir(os.path.join(self.base_repo, ".git")))

    def test_remove_deleted_directory_via_explicit_path(self):
        # The directory was deleted by hand; removal must still succeed
        # with the explicit path plus the repo hint (git unregisters the
        # metadata for the explicit path even when the dir is gone).
        path = self._create()
        shutil.rmtree(path)
        wt.remove_worktree(path, base_repo=self.base_repo)
        self.assertNotIn("feature/demo", self._worktree_list())
        status = wt.worktree_status(path, base_repo=self.base_repo)
        self.assertFalse(status["registered"])

    def test_remove_deleted_directory_discovered_via_ancestor(self):
        # When the worktree root sits INSIDE the base repo, ancestor
        # discovery finds the repository even without a hint.
        root_inside = os.path.join(self.base_repo, "worktrees")
        path = wt.create_worktree(self.base_repo, root_inside, "feature/inside", self.base_sha)
        shutil.rmtree(path)
        wt.remove_worktree(path)  # no base_repo hint
        self.assertNotIn("feature/inside", self._worktree_list())

    def test_remove_dirty_worktree_succeeds(self):
        # Removal is explicit: a dirty worktree is the caller's decision,
        # so --force removes it without complaint.
        path = self._create()
        with open(os.path.join(path, "dirty.txt"), "w", encoding="utf-8") as fh:
            fh.write("uncommitted\n")
        wt.remove_worktree(path)
        self.assertFalse(os.path.isdir(path))

    def test_remove_unrelated_directory_fails(self):
        plain_dir = os.path.join(self._tmp, "plain")
        os.makedirs(plain_dir)
        with self.assertRaises(wt.WorktreeError):
            wt.remove_worktree(plain_dir)

    def test_remove_path_that_never_existed_fails(self):
        missing = os.path.join(self._tmp, "ghost")
        with self.assertRaises(wt.WorktreeError):
            wt.remove_worktree(missing)


if __name__ == "__main__":
    unittest.main()
