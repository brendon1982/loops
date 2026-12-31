#!/usr/bin/env python3
"""Worktree lifecycle hooks mixed into the :class:`Coordinator`.

Phase 5 feature worktrees: when a feature's FIRST goal card enters
``wip`` the coordinator creates the feature's git worktree (through
the :mod:`ralphman.worktree` helper) and persists its
``worktree_path`` / ``branch`` / ``base_sha`` on the feature row.

Creation rule
-------------

* The hook is the scheduler's ``on_card_started`` hook (fires right
  after a card moves to ``wip``). The stored ``worktree_path`` is
  VERIFIED before it is trusted: the recorded directory must exist —
  a truthy-but-dead column (the worktree directory was deleted with
  plain ``git worktree remove`` without touching the features row)
  is never treated as "already created".
* Verification outcome for a feature whose recorded directory is
  absent (the branch name is deterministic per feature id):

  1. branch gone → create fresh from the current base HEAD;
  2. branch exists and its tip is an ancestor of the base HEAD
     (fully merged) → delete the stale branch ref and create fresh
     (a fully-merged branch holds nothing); a deletion failure
     surfaces a logged error, never a forced overwrite;
  3. branch exists with unmerged commits → REUSE the branch
     (``git worktree add`` without ``-b``) so the commits survive;
     an occupied target directory is never force-removed — a logged
     error surfaces instead.

  A stale column whose canonical location
  ``<worktree root>/<branch>`` DOES exist is a repair, not a
  creation episode: the row's ``worktree_path`` is re-pointed at the
  canonical location (the checkout-moved case the loop runner also
  tolerates) and no git operation runs.
* Every successful creation episode (fresh create under any of the
  three branch-state outcomes, or the linked-shared adoption) appends
  one ``worktree_created`` row to the feature's history
  (``card_history``), carrying the branch and worktree path as a JSON
  detail — N episodes accumulate as N rows. The repair path and
  failures append nothing. The row append is best-effort (logged at
  debug), never fatal to the hook.
* The worktree BASE is always the real source checkout — never the
  dist artifact the server may run from (see
  :func:`ralphman.source_root.resolve_source_base`). ``base_sha`` is
  the HEAD of that checkout at creation time, so a worktree created
  today is always based on a recorded commit.
* Creation failure is logged at warning level and does not crash the
  scheduler hook (the hook contract: a raising hook is logged, never
  fatal). The feature simply has no worktree; the loop runner falls
  back to the source checkout for that feature's goals.
* A linked feature (``depends_on`` feature-link) whose predecessor
  already has a worktree SHARES it: the predecessor's
  ``worktree_path`` / ``branch`` / ``base_sha`` triple is copied onto
  the feature row and nothing is created, so the whole linked group
  commits to one branch and the chain merges once (no stale-base
  problem between linked features). When the chain root has no
  worktree yet, the root is created as today.

Removal is EXPLICIT ONLY
------------------------

Worktrees are never removed automatically — not on feature-complete,
not on any status change. The merge agent may not have run yet when
a feature completes, and automatic removal would destroy unmerged
commits (settled decision). Removal goes through
:meth:`WorktreeMixin.remove_feature_worktree`, invoked only by an
explicit caller (the board API's removal endpoint / manual use).
Removal is refused while another feature still references the same
worktree (a shared linked group whose members are not all done) —
the refusal is logged and the row is left untouched.
"""

from __future__ import annotations

import logging

import os

try:  # package-qualified imports (parent dir on sys.path)
    from ralphman.worktree import (
        WorktreeError,
        branch_exists,
        branch_is_ancestor,
        branch_name_for,
        create_worktree,
        create_worktree_for_branch,
        delete_branch,
        remove_worktree,
    )
    from ralphman import paths
    from ralphman.source_root import resolve_source_base
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from worktree import (
        WorktreeError,
        branch_exists,
        branch_is_ancestor,
        branch_name_for,
        create_worktree,
        create_worktree_for_branch,
        delete_branch,
        remove_worktree,
    )
    import paths
    from source_root import resolve_source_base

logger = logging.getLogger("ralphman.coordinator")


class WorktreeMixin:
    """Feature-worktree lifecycle methods mixed into ``Coordinator``."""

    def on_card_started(self, card: dict) -> None:
        """Scheduler hook: ensure the card's feature has its worktree.

        Called right after the card moves to ``wip`` (the first goal
        of a feature is the first one in ``wip``). Always delegates to
        :meth:`ensure_feature_worktree`, which VERIFIES the stored
        ``worktree_path``: a present directory is the re-entry no-op,
        an absent one triggers creation or repair (see the module
        docstring). Failures are logged, never raised into the
        scheduler.
        """
        feature_id = card.get("feature_id")
        if not feature_id:
            return
        self.ensure_feature_worktree(feature_id)

    def ensure_feature_worktree(self, feature_id: str) -> dict | None:
        """Create the feature's worktree unless its directory is present.

        The stored ``worktree_path`` is verified, not trusted (see the
        module docstring): a present directory is the re-entry no-op;
        an absent directory means creation (fresh branch, stale merged
        branch deleted, or unmerged branch reused) or a repair
        (canonical location exists — the checkout-moved case).

        Returns the updated feature row, or ``None`` when no worktree
        was created (the feature's directory already exists, the
        feature row is gone, or creation failed — every failure is
        logged).
        """
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            logger.warning("coordinator: worktree creation could not load "
                           "feature %s", feature_id, exc_info=True)
            return None
        stored_path = feature.get("worktree_path")
        if stored_path and self._worktree_dir_exists(stored_path):
            return feature  # re-entry safety: the directory is present
        if stored_path:
            repaired = self._repair_moved_worktree(feature, stored_path)
            if repaired is not None:
                return repaired
        # A linked feature whose predecessor already has a worktree
        # shares it: copy the predecessor's triple onto this row
        # instead of creating a second worktree for the same group.
        # A predecessor whose directory is gone is skipped (the stale
        # triple is not shareable; verification runs on its own hook).
        shared = self._shared_predecessor_worktree(feature)
        if shared is not None:
            return shared
        branch = feature.get("branch") or branch_name_for(feature_id)
        base = self._resolve_worktree_base()
        root = self._resolve_worktree_root()
        base_sha = self._head_sha(base)
        try:
            worktree_path, base_sha = self._create_or_reuse_worktree(
                feature_id, branch, base, root, base_sha)
        except WorktreeError as exc:
            logger.warning("coordinator: worktree creation failed for "
                           "feature %s (branch %s, base %s): %s",
                           feature_id, branch, base, exc)
            return None
        except Exception:  # noqa: BLE001 - unexpected failures are logged
            logger.warning("coordinator: worktree creation failed for "
                           "feature %s (branch %s)", feature_id, branch,
                           exc_info=True)
            return None
        updated = self.store.update_feature(
            feature_id, worktree_path=worktree_path, branch=branch,
            base_sha=base_sha)
        self._record_worktree_history(feature_id, branch, worktree_path)
        logger.info("coordinator: feature %s worktree created at %s "
                    "(branch %s, base %s)", feature_id, worktree_path,
                    branch, base)
        return updated

    def _record_worktree_history(self, feature_id: str, branch: str,
                                 worktree_path: str) -> None:
        """Append the feature's ``worktree_created`` history row.

        One row per successful creation episode (the fresh-create and
        linked-shared-adoption paths both call this). The row carries
        the branch and worktree path as its JSON detail. The history
        write is best-effort: the episode already succeeded, so a
        failed row append is logged at debug, never raised into the
        scheduler hook.
        """
        try:
            self.store.record_feature_worktree_history(
                feature_id,
                {"branch": branch, "worktree_path": worktree_path})
        except Exception:  # noqa: BLE001 - history rows are best-effort
            logger.debug("coordinator: could not record worktree_created "
                         "history for feature %s", feature_id,
                         exc_info=True)

    def _create_or_reuse_worktree(self, feature_id: str, branch: str,
                                  base: str, root: str,
                                  base_sha: str) -> tuple:
        """Create the worktree, handling a branch left behind by deletion.

        Returns ``(worktree_path, base_sha)``. The branch survives the
        worktree's deletion (nothing in the system deletes branches),
        so the re-creation policy branches on the branch state:

        * branch gone → fresh ``git worktree add -b <branch>`` from
          *base_sha* (today's behavior);
        * branch exists, tip is an ancestor of *base_sha* (fully
          merged) → delete the stale ref and create fresh; a deletion
          failure surfaces as a logged error — the target is never
          overwritten by force;
        * branch exists with unmerged commits → REUSE the branch
          (create without ``-b``), preserving the commits; the
          recorded ``base_sha`` is re-resolved to the current base
          HEAD like every other episode (the column records the base
          the worktree was built from when the hook last ran).
        """
        if not self._worktree_branch_exists(base, branch):
            path = self._worktree_create(
                base_repo=base, worktree_root=root, branch=branch,
                base_ref=base_sha)
            return path, base_sha
        if self._worktree_branch_is_ancestor(base, branch, base_sha):
            try:
                self._worktree_branch_delete(base, branch)
            except WorktreeError as exc:
                logger.warning("coordinator: stale merged branch %s "
                               "(feature %s) could not be deleted; "
                               "creation aborted: %s", branch, feature_id,
                               exc)
                raise
            path = self._worktree_create(
                base_repo=base, worktree_root=root, branch=branch,
                base_ref=base_sha)
            return path, base_sha
        # Unmerged commits survive: attach the existing branch.
        logger.info("coordinator: feature %s branch %s carries unmerged "
                    "commits; reusing the branch for its worktree",
                    feature_id, branch)
        path = self._worktree_create_reuse(
            base_repo=base, worktree_root=root, branch=branch)
        return path, base_sha

    def _repair_moved_worktree(self, feature: dict, stale_path: str):
        """Re-point a stale row at the canonical location, or ``None``.

        The checkout-moved case: the recorded ``worktree_path`` no
        longer exists, but the canonical
        ``<worktree root>/<branch>`` location does (the branch
        survives a move, the directory does not). Returns the updated
        row when repaired; ``None`` when there is nothing to repair —
        no branch recorded and none derivable, or the canonical
        location is absent too (the caller creates instead).
        """
        feature_id = feature["id"]
        branch = feature.get("branch")
        if not branch:
            try:
                branch = branch_name_for(feature_id)
            except WorktreeError as exc:
                logger.warning("coordinator: stale worktree path %s for "
                               "feature %s cannot be repaired (no branch "
                               "recorded, none derivable): %s",
                               stale_path, feature_id, exc)
                return None
        root = self._resolve_worktree_root()
        # The ``<branch>`` segment carries a slash, so a naive join
        # mixes separators (``<root>/feature/<slug>`` vs the
        # all-backslash form); the existence seam may be asked about
        # either spelling, so probe every canonical spelling.
        spellings = {
            os.path.normpath(os.path.join(root, *branch.split("/"))),
            os.path.join(root, branch),
            "/".join([*root.replace("\\", "/").rstrip("/").split("/"),
                      *branch.split("/")]),
        }
        canonical = os.path.normpath(os.path.join(root, *branch.split("/")))
        if not any(self._worktree_dir_exists(s) for s in spellings):
            return None  # genuinely absent: creation path handles it
        updated = self.store.update_feature(feature_id, worktree_path=canonical)
        logger.info("coordinator: feature %s worktree path %s is stale; "
                    "repaired to the canonical location %s",
                    feature_id, stale_path, canonical)
        return updated

    def _shared_predecessor_worktree(self, feature: dict):
        """Copy an unmet predecessor's worktree triple onto *feature*.

        A feature with a ``depends_on`` feature-link whose predecessor
        already has a ``worktree_path`` adopts that path/branch/base_sha
        (all goals in the linked group then commit to the predecessor's
        branch). Returns the updated feature row, or ``None`` when the
        feature has no worktree-holding predecessor (the caller creates
        a fresh worktree in that case). Predecessors without a
        worktree yet are skipped — the group's root creates as today,
        and this feature is re-evaluated when its own goal enters wip.
        """
        try:
            links = self.store.links_for_feature(feature["id"])
        except Exception:  # noqa: BLE001 - link reads must not break the hook
            logger.warning("coordinator: could not load feature links for "
                           "feature %s; creating an unshared worktree",
                           feature["id"], exc_info=True)
            return None
        predecessors = [link["to_id"] for link in links
                        if link["kind"] == "depends_on"
                        and link["direction"] == "out"]
        for predecessor_id in predecessors:
            try:
                predecessor = self.store.get_feature(predecessor_id)
            except Exception:  # noqa: BLE001 - a vanished predecessor has no worktree to share
                logger.debug("predecessor feature %s of feature %s no "
                             "longer exists", predecessor_id,
                             feature["id"], exc_info=True)
                continue
            if not predecessor.get("worktree_path"):
                continue
            if not self._worktree_dir_exists(predecessor["worktree_path"]):
                # A dead triple is not shareable: skipping keeps the
                # linked feature on its own creation path, and the
                # predecessor's own hook repairs its stale row.
                logger.debug("predecessor feature %s of feature %s has a "
                             "stale worktree path %s; not sharing",
                             predecessor_id, feature["id"],
                             predecessor["worktree_path"])
                continue
            updated = self.store.update_feature(
                feature["id"], worktree_path=predecessor["worktree_path"],
                branch=predecessor.get("branch"),
                base_sha=predecessor.get("base_sha"))
            self._record_worktree_history(
                feature["id"], updated.get("branch"),
                updated["worktree_path"])
            logger.info("coordinator: feature %s shares feature %s's "
                        "worktree at %s (branch %s)", feature["id"],
                        predecessor_id, updated["worktree_path"],
                        updated.get("branch"))
            return updated
        return None

    def _worktree_sharers(self, feature_id: str,
                          worktree_path: str) -> list:
        """Feature rows that reference *worktree_path* other than *feature_id*."""
        sharers = []
        for feature in self.store.list_features():
            if (feature.get("worktree_path") == worktree_path
                    and feature["id"] != feature_id):
                sharers.append(feature)
        return sharers

    def remove_feature_worktree(self, feature_id: str) -> dict:
        """EXPLICIT worktree removal for a feature (manual/API only).

        Never hooked to feature status changes: the merge agent may
        not have run when a feature completes, and automatic removal
        would destroy unmerged commits (settled decision). When the
        feature has no ``worktree_path`` this is a no-op (the feature
        row is returned unchanged); when git-side removal fails the
        failure is logged and the feature row is left untouched.
        """
        feature = self.store.get_feature(feature_id)
        worktree_path = feature.get("worktree_path")
        if not worktree_path:
            return feature
        # Refuse while the worktree is still shared: a linked feature
        # that still references the same path would be left pointing at
        # a destroyed checkout (a refused removal is a no-op + log).
        sharers = [f for f in self._worktree_sharers(feature_id, worktree_path)
                   if f["status"] != "complete"]
        if sharers:
            logger.warning("coordinator: refusing to remove feature %s's "
                           "worktree at %s — still referenced by %s",
                           feature_id, worktree_path,
                           [f["id"] for f in sharers])
            return feature
        base = self._resolve_worktree_base()
        try:
            self._worktree_remove(worktree_path, base)
        except Exception:  # noqa: BLE001 - explicit removal must not crash
            logger.warning("coordinator: worktree removal failed for "
                           "feature %s at %s", feature_id, worktree_path,
                           exc_info=True)
            return feature
        updated = self.store.update_feature(
            feature_id, worktree_path=None, branch=None, base_sha=None)
        logger.info("coordinator: feature %s worktree removed (%s)",
                    feature_id, worktree_path)
        return updated

    # -- injectable seams (tests inject fakes; no real git in coordinator tests)

    def _resolve_worktree_base(self) -> str:
        """The real source checkout: never the dist artifact.

        Resolution rule lives in :func:`ralphman.source_root.
        resolve_source_base` (documented there); the coordinator's
        ``source_base`` constructor seam overrides it for tests.
        """
        if self._source_base:
            return self._source_base
        return resolve_source_base()

    def _resolve_worktree_root(self) -> str:
        if self._worktree_root:
            return self._worktree_root
        return paths.WORKTREE_ROOT_DIR

    def _worktree_create(self, *, base_repo, worktree_root, branch,
                         base_ref) -> str:
        if self._worktree_create_fn is not None:
            return self._worktree_create_fn(
                base_repo=base_repo, worktree_root=worktree_root,
                branch=branch, base_ref=base_ref)
        return create_worktree(base_repo, worktree_root, branch, base_ref)

    def _worktree_create_reuse(self, *, base_repo, worktree_root,
                               branch) -> str:
        if self._worktree_create_reuse_fn is not None:
            return self._worktree_create_reuse_fn(
                base_repo=base_repo, worktree_root=worktree_root,
                branch=branch)
        return create_worktree_for_branch(base_repo, worktree_root, branch)

    def _worktree_branch_exists(self, base_repo: str, branch: str) -> bool:
        if self._worktree_branch_exists_fn is not None:
            return self._worktree_branch_exists_fn(base_repo, branch)
        return branch_exists(base_repo, branch)

    def _worktree_branch_is_ancestor(self, base_repo: str, branch: str,
                                     other_ref: str) -> bool:
        if self._worktree_branch_is_ancestor_fn is not None:
            return self._worktree_branch_is_ancestor_fn(base_repo, branch,
                                                        other_ref)
        return branch_is_ancestor(base_repo, branch, other_ref)

    def _worktree_branch_delete(self, base_repo: str, branch: str) -> None:
        if self._worktree_branch_delete_fn is not None:
            self._worktree_branch_delete_fn(base_repo, branch)
            return
        delete_branch(base_repo, branch)

    def _worktree_dir_exists(self, path: str) -> bool:
        """Whether *path*'s worktree directory exists.

        An ``os.path.isdir`` check is the primary test (cheap, no git);
        the injectable seam exists so tests can model a directory that
        exists but is not a registered worktree without real git.
        """
        if self._worktree_dir_exists_fn is not None:
            return self._worktree_dir_exists_fn(path)
        return os.path.isdir(path)

    def _worktree_remove(self, path: str, base_repo: str) -> None:
        if self._worktree_remove_fn is not None:
            self._worktree_remove_fn(path, base_repo)
            return
        remove_worktree(path, base_repo)

    def _head_sha(self, repo: str) -> str:
        """HEAD of *repo* as a full sha, through the injectable seam."""
        if self._head_sha_fn is not None:
            return self._head_sha_fn(repo)
        import subprocess

        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True,
            text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise WorktreeError(
                "git rev-parse HEAD failed in %s: %s"
                % (repo, (proc.stderr or "").strip()))
        return (proc.stdout or "").strip()
