#!/usr/bin/env python3
"""Resolution of the real source checkout (the dist/source seam).

The server may run from the ``dist/`` build artifact while the live
data and the real code live under the source checkout. Everything
that needs "the directory loops actually work in" — worktree bases
and the feature-less loop-runner workspace fallback — must resolve
the REAL source checkout, never trust ``paths.ROOT_DIR`` blindly.

The same resolution anchors the default worktree root
(``<source root>/.worktrees``, see :func:`resolve_worktree_root`):
workspace-local state belongs next to the source checkout, never
inside the dist artifact. Explicit relocation (the server's
``--worktree-root`` flag, ``paths.configure(worktree_root=)``) always
wins over the default.

Resolution rule
---------------

1. The ``RALPH_SOURCE_ROOT`` environment variable wins when it names
   an existing directory. It is kept indefinitely per user decision
   (manual/experimental override; the bridge launcher that used to
   set it has been removed — the control plane launches workspace
   servers with ``--root`` instead).
2. Otherwise ``paths.ROOT_DIR`` is used. That is already the real
   source checkout whenever the server was started with ``--root``
   (the control-plane registry launcher passes it), and — for a plain
   checkout run — the checkout itself.
   When the dist artifact runs WITHOUT ``--root`` and without the
   environment variable, the fallback rule is to trust
   ``paths.ROOT_DIR`` anyway: failing loudly would break the plain
   checkout run and the documented launcher paths, and the only
   remaining case (dist without either signal) is an unsupported
   launch mode — loops then run against the dist copy, which the
   operator can fix by launching with ``--root``.

The rule is intentionally documented here (module docstring) rather
than spread across call sites: the coordinator's worktree base
resolution and the loop runner's workspace fallback both call
:func:`resolve_source_base`.
"""

from __future__ import annotations

import os

#: Environment variable that overrides the source-root resolution.
#: Kept indefinitely per user decision (manual/experimental override;
#: the bridge launcher that used to set it has been removed).
SOURCE_ROOT_ENV = "RALPH_SOURCE_ROOT"


def resolve_source_root() -> str:
    """Return the real source checkout directory (see module docstring).

    ``RALPH_SOURCE_ROOT`` wins when it names an existing directory;
    otherwise ``paths.ROOT_DIR`` is returned (the ``--root`` value the
    launchers pass, or the checkout root for a plain run). The result
    is always an absolute path.
    """
    import ralphman.paths as paths

    env_root = (os.environ.get(SOURCE_ROOT_ENV) or "").strip()
    if env_root and os.path.isdir(env_root):
        return os.path.abspath(env_root)
    return os.path.abspath(paths.ROOT_DIR)


#: Backwards-compatible alias for :func:`resolve_source_root`.
resolve_source_base = resolve_source_root


def resolve_worktree_root(explicit: str | None = None) -> str:
    """The worktree root: explicit relocation wins, else source-anchored.

    *explicit* (the server's ``--worktree-root`` flag, forwarded through
    ``paths.configure(worktree_root=)``) always wins over the default.
    The default is ``<source root>/.worktrees``: workspace-local state
    next to the source checkout — never inside the dist artifact the
    server may run from. This is the same source resolution as
    :func:`resolve_source_root`; it is a separate name so the two call
    sites (worktree base, worktree root) can diverge if the rule ever
    does.
    """
    if explicit:
        return os.path.abspath(explicit)
    return os.path.join(resolve_source_root(), ".worktrees")


#: Environment variable standalone scanner tools (dup_lint, the file-size
#: guardrail test, the ruff/semgrep gates) read to scan a specific tree
#: (an active worktree) instead of the default source checkout.
SCAN_ROOT_ENV = "RALPH_SCAN_ROOT"


def resolve_scan_root() -> str:
    """The directory the repo scanners (ruff/semgrep/dup-lint/guardrail)
    scan: ``RALPH_SCAN_ROOT`` when it names an existing directory, else
    the resolved source checkout (:func:`resolve_source_root`).

    The single resolution point for "the tree the scanners walk": a
    worktree-mode caller points the env var at the active worktree and
    every scanner follows it; without the env var the scanners walk the
    source checkout exactly as before. Scanning is driven by this
    explicit base, never by each scanner's own idea of "the repo root",
    so the scanners never double-walk the worktree copy alongside the
    checkout.
    """
    scan_root = (os.environ.get(SCAN_ROOT_ENV) or "").strip()
    if scan_root and os.path.isdir(scan_root):
        return os.path.abspath(scan_root)
    return resolve_source_root()


__all__ = ["SOURCE_ROOT_ENV", "SCAN_ROOT_ENV", "resolve_source_root",
           "resolve_source_base", "resolve_worktree_root",
           "resolve_scan_root"]
