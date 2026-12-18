#!/usr/bin/env python3
"""Worktree lifecycle hooks mixed into the :class:`Coordinator`.

Phase 5 feature worktrees: when a feature's FIRST goal card enters
``wip`` the coordinator creates the feature's git worktree (through
the :mod:`ralphman.worktree` helper) and persists its
``worktree_path`` / ``branch`` / ``base_sha`` on the feature row.

Creation rule
-------------

* The hook is the scheduler's ``on_card_started`` hook (fires right
  after a card moves to ``wip``). The feature's ``worktree_path``
  column is the re-entry guard: when it is already set, the worktree
  exists and nothing is recreated. The FIRST goal of a feature is the
  first one to enter ``wip``, so "feature has no worktree yet" and
  "this is the first goal" are the same condition.
* The worktree BASE is always the real source checkout — never the
  dist artifact the server may run from (see
  :func:`ralphman.source_root.resolve_source_base`). ``base_sha`` is
  the HEAD of that checkout at creation time, so a worktree created
  today is always based on a recorded commit.
* Creation failure is logged at warning level and does not crash the
  scheduler hook (the hook contract: a raising hook is logged, never
  fatal). The feature simply has no worktree; the loop runner falls
  back to the source checkout for that feature's goals.

Removal is EXPLICIT ONLY
------------------------

Worktrees are never removed automatically — not on feature-complete,
not on any status change. The merge agent may not have run yet when
a feature completes, and automatic removal would destroy unmerged
commits (settled decision). Removal goes through
:meth:`WorktreeMixin.remove_feature_worktree`, invoked only by an
explicit caller (the board API's removal endpoint / manual use).
"""

from __future__ import annotations

import logging

try:  # package-qualified imports (parent dir on sys.path)
    from ralphman.worktree import (
        WorktreeError,
        branch_name_for,
        create_worktree,
        remove_worktree,
    )
    from ralphman import paths
    from ralphman.source_root import resolve_source_base
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from worktree import (
        WorktreeError,
        branch_name_for,
        create_worktree,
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
        of a feature is the first one in ``wip``). Creates the
        feature's worktree when the feature row has no
        ``worktree_path`` yet; a feature that already has one is left
        untouched (re-entry safety). Failures are logged, never
        raised into the scheduler.
        """
        feature_id = card.get("feature_id")
        if not feature_id:
            return
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            logger.warning("coordinator: on_card_started could not load "
                           "feature %s", feature_id, exc_info=True)
            return
        if feature.get("worktree_path"):
            return  # re-entry safety: never recreate
        self.ensure_feature_worktree(feature_id)

    def ensure_feature_worktree(self, feature_id: str) -> dict | None:
        """Create the feature's worktree unless it already has one.

        Returns the updated feature row, or ``None`` when no worktree
        was created (the feature already had one, the feature row is
        gone, or creation failed — every failure is logged).
        """
        try:
            feature = self.store.get_feature(feature_id)
        except Exception:  # noqa: BLE001 - the feature may be gone
            logger.warning("coordinator: worktree creation could not load "
                           "feature %s", feature_id, exc_info=True)
            return None
        if feature.get("worktree_path"):
            return feature  # re-entry safety: already created
        branch = branch_name_for(feature_id)
        base = self._resolve_worktree_base()
        root = self._resolve_worktree_root()
        base_sha = self._head_sha(base)
        try:
            worktree_path = self._worktree_create(
                base_repo=base, worktree_root=root, branch=branch,
                base_ref=base_sha)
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
        logger.info("coordinator: feature %s worktree created at %s "
                    "(branch %s, base %s)", feature_id, worktree_path,
                    branch, base)
        return updated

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
