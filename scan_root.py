#!/usr/bin/env python3
"""The scan-root resolution rule, shared by the repo's gate scripts.

``run_tests_parallel.py`` (the ruff/semgrep gates it runs) and
``tools/semgrep_run.py`` both need "the tree the static gates walk":
``RALPH_SCAN_ROOT`` (an existing directory) ?? ``RALPH_SOURCE_ROOT``
(an existing directory) ?? a per-caller fallback root. The rule lives
here once so the two scripts cannot drift.

Deliberately stdlib-only (``os`` alone): both callers must resolve the
scan root without importing the repo package. ``tools/semgrep_run.py``
strips workspace paths from ``sys.path`` before invoking its child, so
depending on ``ralphman.source_root`` (which imports ``paths`` at call
time) would break the wrapper. ``ralphman/source_root.py`` remains the
canonical resolution for in-package callers; this module mirrors the
same env precedence for the stdlib-only scripts.
"""

import os

#: Environment variable naming the tree the scanners walk (an active
#: worktree in worktree mode); wins when it is an existing directory.
SCAN_ROOT_ENV = "RALPH_SCAN_ROOT"

#: Environment variable naming the source checkout; the second
#: fallback, used when ``RALPH_SCAN_ROOT`` is unset or not a directory.
SOURCE_ROOT_ENV = "RALPH_SOURCE_ROOT"


def resolve_scan_root(fallback_root):
    """Return the absolute scan root for *fallback_root*.

    ``RALPH_SCAN_ROOT`` wins when it names an existing directory; else
    ``RALPH_SOURCE_ROOT`` when it names one; else *fallback_root* (each
    caller passes the checkout root it computed from ``__file__``).
    Blank or nonexistent env values are ignored.
    """
    env = (os.environ.get(SCAN_ROOT_ENV) or "").strip()
    if env and os.path.isdir(env):
        return os.path.abspath(env)
    source = (os.environ.get(SOURCE_ROOT_ENV) or "").strip()
    if source and os.path.isdir(source):
        return os.path.abspath(source)
    return fallback_root


__all__ = ["SCAN_ROOT_ENV", "SOURCE_ROOT_ENV", "resolve_scan_root"]
