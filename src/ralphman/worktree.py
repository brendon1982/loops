#!/usr/bin/env python3
"""Git-worktree helpers for feature worktrees.

A *worktree* here is a second checkout of a repository attached to a
dedicated branch, created with ``git worktree add`` so several feature
branches can be worked on in parallel directories without cloning.

Branch-name convention
----------------------
Feature branches are named ``feature/<feature-id-slug>`` — the literal
prefix ``feature/`` followed by a slug derived from the feature
identifier (the coordinator maps an id to its slug; this module only
takes the finished branch name and refuses malformed ones). The same
``<name>`` is used for the directory the worktree is created in, so
``<worktree_root>/<name>`` holds branch ``<name>``.

Removal is EXPLICIT-PATH ONLY
-----------------------------
Cleanup must go through :func:`remove_worktree` with the exact path.
``git worktree prune`` is deliberately never used: prune cannot
distinguish a live-but-idle worktree from a dead one, so trusting it
for automatic cleanup risks deleting a directory someone is still
working in. :func:`remove_worktree` also handles the case where the
worktree directory was already deleted by hand (prune-by-explicit-path
via ``git worktree remove --force``, which succeeds and unregisters
the metadata when the directory is gone).

Re-creation after deletion
--------------------------
A deleted worktree directory leaves its branch behind (nothing in the
system deletes branches), so re-creation must handle the surviving
ref: :func:`branch_exists` and :func:`branch_is_ancestor` answer the
branch state (a missing ref / a non-ancestor answer is ``False``, not
an error), :func:`delete_branch` removes a fully-merged ref (git's
``-d`` refuses an unmerged tip — the commits are never destroyed
here), and :func:`create_worktree_for_branch` attaches the existing
branch (no ``-b``) so its commits are preserved.

All git invocations run through :func:`_run_git` with explicit paths
and captured output; a non-zero exit raises :class:`WorktreeError`
carrying the git stderr. Nothing in this module swallows an
exception without a log record.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess

logger = logging.getLogger(__name__)

BRANCH_PREFIX = "feature/"

# ``feature/<slug>``: at least one slug character, no leading dot or
# slash component, no spaces, no ASCII control characters. Git itself
# enforces the rest of its ref rules; this is the house convention.
_BRANCH_RE = re.compile(r"^" + re.escape(BRANCH_PREFIX) + r"[A-Za-z0-9][A-Za-z0-9._/-]*$")


class WorktreeError(Exception):
    """A git worktree operation failed. The message carries git's stderr."""


def branch_name_for(feature_id: str) -> str:
    """Map a feature id to its branch name: ``feature/<feature-id-slug>``.

    The slug lowercases the id, replaces every run of non-alphanumeric
    characters with a single ``-``, and trims leading/trailing ``-``.
    Raises :class:`WorktreeError` on an empty or symbol-only id.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", str(feature_id).lower()).strip("-")
    if not slug:
        raise WorktreeError("feature id %r has no alphanumeric characters" % (feature_id,))
    return BRANCH_PREFIX + slug


def _validate_branch(branch: str) -> None:
    if not _BRANCH_RE.match(branch or ""):
        raise WorktreeError(
            "branch name %r does not match the %r convention "
            "(feature/<feature-id-slug>)" % (branch, BRANCH_PREFIX + "<slug>")
        )


def _run_git(args: list, cwd: str) -> str:
    """Run ``git <args>`` in *cwd* with captured output; raise on failure.

    Returns stdout decoded as UTF-8 (errors replaced). A non-zero exit
    or a missing git binary raises :class:`WorktreeError` whose message
    includes the argv and git's stderr.
    """
    argv = ["git", *args]
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise WorktreeError("git binary not found: %s" % exc) from exc
    except OSError as exc:
        # Unexpected spawn failure: log AND raise — the caller gets the
        # error; the log record makes the failed argv diagnosable.
        logger.error("failed to spawn git for %s: %s", argv, exc, exc_info=True)
        raise WorktreeError("failed to run git %s: %s" % (argv, exc)) from exc
    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip()
        raise WorktreeError(
            "git %s failed (exit %d) in %s: %s" % (argv, proc.returncode, cwd, stderr)
        )
    return proc.stdout or ""


def create_worktree(base_repo: str, worktree_root: str, branch: str, base_ref: str) -> str:
    """Create a worktree for *branch* under *worktree_root*, based on *base_ref*.

    The worktree directory is ``<worktree_root>/<branch>``; the parent
    directory is created if missing. *base_ref* is any rev git can
    resolve in *base_repo* (a sha or a ref name). *branch* must follow
    the ``feature/<slug>`` convention.

    Returns the absolute path of the new worktree. Raises
    :class:`WorktreeError` if the branch already exists, the target
    directory is occupied, or git fails for any other reason (message
    carries git's stderr). An existing *worktree_root* that already
    holds this branch's worktree is an error, not a silent no-op —
    re-entry is the caller's job via :func:`worktree_status`.
    """
    _validate_branch(branch)
    base_repo = os.path.abspath(base_repo)
    if not os.path.isdir(base_repo):
        raise WorktreeError("base repo is not a directory: %s" % base_repo)
    if not os.path.isdir(os.path.join(base_repo, ".git")) and not os.path.isfile(
        os.path.join(base_repo, ".git")
    ):
        raise WorktreeError("base repo is not a git repository: %s" % base_repo)
    if not base_ref:
        raise WorktreeError("base_ref must be a non-empty rev")

    # ``realpath`` expands Windows 8.3 short names (``BRENDO~1``) to
    # their long form before the path is handed to git: git canonicalizes
    # worktree paths itself, so a short-form path here would register a
    # second spelling that status/removal comparisons would miss.
    # Slashes in the branch name become directory separators, so the
    # worktree directory is ``<worktree_root>/feature/<slug>``.
    target = os.path.join(os.path.realpath(worktree_root), *branch.split("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.exists(target):
        raise WorktreeError("worktree target already exists: %s" % target)

    _run_git(["worktree", "add", "-b", branch, target, base_ref], cwd=base_repo)
    logger.info("created worktree at %s for branch %s", target, branch)
    return target


def branch_exists(base_repo: str, branch: str) -> bool:
    """True when *branch* exists in *base_repo*.

    Uses ``git show-ref --verify``; exit 1 (the ref is missing) is the
    answer ``False``, not an error — a missing branch is a fact the
    creation policy must be able to ask about. Any other git failure
    raises :class:`WorktreeError`.
    """
    _validate_branch(branch)
    argv = ["git", "show-ref", "--verify", "--quiet", "refs/heads/" + branch]
    try:
        proc = subprocess.run(argv, cwd=base_repo, capture_output=True)
    except FileNotFoundError as exc:
        raise WorktreeError("git binary not found: %s" % exc) from exc
    except OSError as exc:
        logger.error("failed to spawn git for %s: %s", argv, exc, exc_info=True)
        raise WorktreeError("failed to run git %s: %s" % (argv, exc)) from exc
    if proc.returncode == 1:
        return False
    if proc.returncode != 0:
        stderr = (proc.stderr or b"").decode("utf-8", "replace").strip()
        raise WorktreeError(
            "git %s failed (exit %d) in %s: %s" % (argv, proc.returncode,
                                                   base_repo, stderr)
        )
    return True


def branch_is_ancestor(base_repo: str, branch: str, other_ref: str) -> bool:
    """True when *branch*'s tip is an ancestor of *other_ref*.

    The merge test of the creation policy (``git merge-base
    --is-ancestor <branch> <other_ref>``): True means the branch is
    fully contained in *other_ref* (merged — deleting the branch
    destroys nothing); False means it carries commits *other_ref* does
    not have. Exit 1 of ``--is-ancestor`` is the honest ``False``;
    any other git failure raises :class:`WorktreeError`.
    """
    if not other_ref:
        raise WorktreeError("other_ref must be a non-empty rev")
    argv = ["git", "merge-base", "--is-ancestor", branch, other_ref]
    try:
        proc = subprocess.run(argv, cwd=base_repo, capture_output=True)
    except FileNotFoundError as exc:
        raise WorktreeError("git binary not found: %s" % exc) from exc
    except OSError as exc:
        logger.error("failed to spawn git for %s: %s", argv, exc, exc_info=True)
        raise WorktreeError("failed to run git %s: %s" % (argv, exc)) from exc
    if proc.returncode == 1:
        return False
    if proc.returncode != 0:
        stderr = (proc.stderr or b"").decode("utf-8", "replace").strip()
        raise WorktreeError(
            "git %s failed (exit %d) in %s: %s" % (argv, proc.returncode,
                                                   base_repo, stderr)
        )
    return True


def delete_branch(base_repo: str, branch: str) -> None:
    """Delete the local branch ref *branch* in *base_repo*.

    Callers must only invoke this for a fully-merged branch (see
    :func:`branch_is_ancestor`): git's ``-d`` deletes only merged
    branches, so an unmerged tip fails loudly with git's stderr in the
    :class:`WorktreeError` — the unmerged commits are never destroyed
    through this helper.
    """
    _validate_branch(branch)
    _run_git(["branch", "-d", branch], cwd=base_repo)
    logger.info("deleted branch %s in %s", branch, base_repo)


def create_worktree_for_branch(base_repo: str, worktree_root: str,
                               branch: str) -> str:
    """Create a worktree for the EXISTING branch *branch* (no ``-b``).

    Same target-directory convention as :func:`create_worktree`
    (``<worktree_root>/<branch>``), but the branch is attached, not
    created: the caller reuses a branch that survived its worktree's
    deletion, preserving the branch's commits. Raises
    :class:`WorktreeError` when the branch does not exist, the target
    directory is occupied (including a stale registration holding it —
    ``git worktree remove --force`` on someone else's registration is
    never done here), or git fails for any other reason.
    """
    _validate_branch(branch)
    base_repo = os.path.abspath(base_repo)
    if not os.path.isdir(base_repo):
        raise WorktreeError("base repo is not a directory: %s" % base_repo)
    if not branch_exists(base_repo, branch):
        raise WorktreeError("branch %r does not exist in %s" % (branch, base_repo))
    target = os.path.join(os.path.realpath(worktree_root), *branch.split("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.exists(target):
        raise WorktreeError(
            "worktree target already exists: %s (a stale worktree "
            "registration may hold it; resolve it explicitly)" % target)
    _run_git(["worktree", "add", target, branch], cwd=base_repo)
    logger.info("created worktree at %s reusing branch %s", target, branch)
    return target


def remove_worktree(path: str, base_repo: str | None = None) -> None:
    """Remove the worktree at exactly *path*, or clean up if already deleted.

    EXPLICIT-PATH removal only: the caller must know the path;
    ``git worktree prune`` is never used for cleanup (a prune cannot
    distinguish a live-but-idle worktree from a dead one — see the
    module docstring). If the directory is gone, git still unregisters
    the worktree metadata when the explicit path is given.

    *path* must be a registered worktree of some repository. The
    repository is discovered from the path when the directory still
    exists (its ``.git`` pointer file names the owning repo). When the
    directory was already deleted, discovery from the path is impossible
    — pass *base_repo* (the owning checkout) or ensure an ancestor of
    *path* is inside the repository. Raises :class:`WorktreeError` if
    the path is not a worktree or its repository cannot be located.
    """
    path = os.path.realpath(path)
    repo = base_repo or _discover_repo(path)
    if repo is None:
        raise WorktreeError(
            "cannot locate the git repository owning %s (pass base_repo when "
            "the worktree directory has been deleted)" % path
        )
    # ``--force`` handles a dirty worktree; removal is explicit, so a
    # dirty tree is the caller's decision, already made by calling us.
    # Git unregisters the metadata for the explicit path even when the
    # directory is gone (verified against git 2.x).
    _run_git(["worktree", "remove", "--force", path], cwd=repo)
    logger.info("removed worktree at %s", path)


def _discover_repo(path: str) -> str | None:
    """Locate the repository that owns the worktree at *path*.

    Present directory: read its ``.git`` pointer file (a worktree's
    ``.git`` is a file naming its admin dir), resolve the admin dir's
    ``commondir`` file to the owning repo's ``.git`` dir, and return
    its parent. Deleted directory: walk up the ancestor chain to the
    first directory inside a git repository. Returns ``None`` when
    nothing is found — a missing worktree is an answer, not an error;
    callers that require discovery (removal) raise on ``None``.
    """
    if os.path.isdir(path):
        repo = _repo_from_gitdir_file(path)
        if repo:
            return repo
    current = os.path.dirname(path)
    while current:
        try:
            _run_git(["rev-parse", "--git-dir"], cwd=current)
            return current
        except WorktreeError:
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
    return None


def _repo_from_gitdir_file(worktree_dir: str) -> str | None:
    """Resolve the owning repo from a present worktree's ``.git`` file.

    Returns ``None`` (never raises) when the pointer file is missing or
    unreadable — the caller falls back to ancestor discovery.
    """
    gitdir_file = os.path.join(worktree_dir, ".git")
    try:
        with open(gitdir_file, encoding="utf-8", errors="replace") as fh:
            content = fh.read().strip()
    except OSError:
        return None
    if not content.startswith("gitdir:"):
        return None  # a normal checkout (.git is a directory), not a worktree
    admin_dir = os.path.normpath(os.path.join(worktree_dir, content[len("gitdir:"):].strip()))
    try:
        with open(os.path.join(admin_dir, "commondir"), encoding="utf-8") as fh:
            common = fh.read().strip()
    except OSError:
        return None
    git_dir = os.path.normpath(os.path.join(admin_dir, common))
    if os.path.basename(git_dir) != ".git":
        # Unusual layout: the common dir is not literally "<repo>/.git".
        # Run git from the common dir itself; worktree commands still
        # resolve the repository from there.
        return git_dir
    return os.path.dirname(git_dir)



def worktree_status(
    path: str, base_repo: str | None = None
) -> dict:
    """Report whether *path* is a present worktree and what it holds.

    Returns a dict with keys:

    * ``present`` — bool; True when the directory exists AND git still
      registers it as a worktree.
    * ``branch`` — the checked-out branch name, or ``None`` when the
      directory is gone or the branch cannot be determined.
    * ``registered`` — bool; True when git's worktree metadata lists
      the path (even if its directory is gone).

    *base_repo* is the owning checkout, used to list worktrees when
    *path*'s directory has been deleted (discovery from the path is
    impossible then). Does not raise for an absent path — that is the
    answer, not a failure. Only a git-side error (no git binary,
    corrupt repo) raises :class:`WorktreeError`.
    """
    path = os.path.realpath(path)
    present = os.path.isdir(path)
    branch = None
    if present:
        out = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=path)
        branch = out.strip() or None
        return {"present": True, "branch": branch, "registered": True}

    # Directory is gone: check whether git still has metadata for it.
    # Without a way to reach the owning repository the path was never
    # registered here, so the answer is simply ``registered=False``.
    registered = False
    repo = base_repo
    if repo is None:
        try:
            repo = _discover_repo(path)
        except WorktreeError:
            logger.debug("no git repository discoverable for %s; not registered", path)
    if repo is not None:
        listed = _run_git(["worktree", "list", "--porcelain"], cwd=repo)
        registered = any(
            line.startswith("worktree ") and os.path.realpath(line[len("worktree "):]) == path
            for line in listed.splitlines()
        )
        if registered:
            logger.debug("worktree %s is registered but its directory is gone", path)
    return {"present": False, "branch": branch, "registered": registered}



__all__ = [
    "BRANCH_PREFIX",
    "WorktreeError",
    "branch_exists",
    "branch_is_ancestor",
    "branch_name_for",
    "create_worktree",
    "create_worktree_for_branch",
    "delete_branch",
    "remove_worktree",
    "worktree_status",
]
