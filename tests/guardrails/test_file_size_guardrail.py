"""Repo-wide guardrail: no Python, client-side JS, or CSS file may exceed
500 lines.

This test walks every Python file in the repository (skipping
``__pycache__``, ``.venv``, ``node_modules``, ``dist``, and vendored
directories) plus every JS/CSS file under the client-side roots
(``src/ralphman/static/js``, ``src/ralphman/static/css``,
``src/ralphman/tests``), and fails if any file exceeds ``MAX_LINES``
unless it appears in the relevant allowlist.

Allowlist policy
----------------
The Python allowlist is empty: every legacy oversized file has been
split. The JS/CSS allowlist is likewise empty (every over-limit client
file was split by the preceding split goals). Both lists are frozen at
empty, so any entry would be new.

* Allowlist entries MUST be removed as the corresponding split goals
  land (a file that drops to <= 500 lines must be taken off the list).
* NEW entries are NOT allowed for any language. If a file you are
  touching is over 500 lines, split it instead (see AGENTS.md,
  "File size limit").
"""

import os
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def resolve_scan_root() -> Path:
    """The tree the guardrail walks: ``RALPH_SCAN_ROOT`` when it names an
    existing directory, else the checkout root.

    Mirrors ``ralphman.source_root.resolve_scan_root`` (the single
    scan-root notion), read directly from the environment because this
    test is stdlib-only and runs before any package import: a
    worktree-mode caller points the env var at the active worktree so
    the guardrail checks that tree instead of walking the checkout copy
    alongside it.
    """
    scan_root = (os.environ.get("RALPH_SCAN_ROOT") or "").strip()
    if scan_root and os.path.isdir(scan_root):
        # Resolve so the reported paths are stable (a relative env value
        # or a junction would otherwise make relative_to() below fail).
        return Path(os.path.realpath(scan_root))
    return REPO_ROOT

MAX_LINES = 500

# Directories that are never walked. ``dist`` is build output copied by
# build_dist.py, so source files exist twice; the guardrail does not own
# the copies. ``.worktrees`` is the board system's scratch space for
# feature worktrees (gitignored, untracked): when the scan root is the
# main checkout, descending into it would re-scan every worktree's copy
# of the tree, so an unrelated in-flight feature's oversized file would
# fail the guardrail for everyone running the suite from the main
# checkout. The guardrail owns the *scan root's* tree, not each
# worktree's copy of it. Exclusion matches by path part RELATIVE TO THE
# SCAN ROOT, so nested third-party dirs (e.g. static/js/vendor) are
# covered while the root's own ancestors are never matched — that is
# what lets the scan root itself live under a ``.worktrees`` path.
EXCLUDED_DIRS = {
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "vendor",
    "vendored",
    "third_party",
    "dist",
    ".worktrees",
}

# Client-side roots scanned for *.js and *.css. An explicit list rather
# than "everywhere", so future asset types are added deliberately.
CLIENT_ROOTS = (
    "src/ralphman/static/js",
    "src/ralphman/static/css",
    "src/ralphman/tests",
)

# Legacy oversized files (grandfathered). See module docstring: this list
# only shrinks; do not add new entries.
ALLOWLIST = set()

# JS/CSS allowlist: EMPTY. Every over-limit client-side file was split
# into per-area modules by the preceding split goals. Same policy as the
# Python allowlist: only shrinks; do not add new entries.
JS_CSS_ALLOWLIST = set()


def is_excluded(path, root):
    """True when *path* sits under an excluded directory BELOW *root*.

    Only the root-relative parts are matched: the root's own ancestors
    are irrelevant, so a scan root that lives under a ``.worktrees``
    directory still gets scanned.
    """
    rel_parts = path.resolve().relative_to(root.resolve()).parts
    return any(part in EXCLUDED_DIRS for part in rel_parts)


def iter_python_files(root):
    """Yield every Python file under *root*, skipping excluded dirs."""
    for path in root.rglob("*.py"):
        if is_excluded(path, root):
            continue
        yield path


def iter_client_files(root):
    """Yield every JS/CSS file under the client-side roots of *root*,
    skipping excluded dirs."""
    for client_root in CLIENT_ROOTS:
        base = root / client_root
        if not base.is_dir():
            continue
        for pattern in ("*.js", "*.css"):
            for path in base.rglob(pattern):
                if is_excluded(path, root):
                    continue
                yield path


def count_lines(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in fh)


def offenders_for(paths, allowlist):
    """Return sorted (rel_path, lines) pairs over *paths* that exceed the
    limit and are not allowlisted."""
    offenders = []
    for path in paths:
        rel = path.relative_to(resolve_scan_root()).as_posix()
        if rel in allowlist:
            continue
        lines = count_lines(path)
        if lines > MAX_LINES:
            offenders.append((rel, lines))
    offenders.sort(key=lambda item: -item[1])
    return offenders


FIX_HINTS = (
    "Acceptable fixes: trim comments/docstrings, split the file "
    "mechanically by area, or move code/tests to a module where "
    "they cohesively belong (see AGENTS.md, 'File size limit'). "
    "If the file contains tests: do NOT delete tests or merge "
    "their assertions into unrelated tests to reduce line count "
    "— that violates the test-discipline rules in AGENTS.md. "
    "New allowlist entries are not allowed; the allowlist only "
    "shrinks as split goals land."
)


class FileSizeGuardrailTests(unittest.TestCase):
    def test_no_python_file_exceeds_limit(self):
        root = resolve_scan_root()
        offenders = offenders_for(iter_python_files(root), ALLOWLIST)
        if offenders:
            listing = "\n".join(
                f"  {rel}: {lines} lines" for rel, lines in offenders
            )
            self.fail(
                f"{len(offenders)} Python file(s) exceed the {MAX_LINES}-line "
                f"limit:\n{listing}\n\n{FIX_HINTS}"
            )

    def test_no_js_or_css_file_exceeds_limit(self):
        root = resolve_scan_root()
        offenders = offenders_for(iter_client_files(root), JS_CSS_ALLOWLIST)
        if offenders:
            listing = "\n".join(
                f"  {rel}: {lines} lines" for rel, lines in offenders
            )
            self.fail(
                f"{len(offenders)} JS/CSS file(s) exceed the {MAX_LINES}-line "
                f"limit:\n{listing}\n\n{FIX_HINTS}"
            )

    def test_allowlist_contains_no_stale_entries(self):
        """Allowlist entries must still exist and still be oversized.

        A file that has dropped to <= 500 lines must be removed from the
        allowlist so the list only shrinks. Applies to the Python and the
        JS/CSS allowlists alike.
        """
        stale = []
        for allowlist in (ALLOWLIST, JS_CSS_ALLOWLIST):
            for rel in sorted(allowlist):
                path = REPO_ROOT / rel
                if not path.exists():
                    stale.append(f"{rel} (file no longer exists)")
                    continue
                if count_lines(path) <= MAX_LINES:
                    stale.append(f"{rel} (now <= {MAX_LINES} lines)")
        self.assertEqual(
            [],
            stale,
            "Allowlist entries must be removed once the file is within the "
            f"{MAX_LINES}-line limit; the allowlist only shrinks. Stale "
            "entries:\n  " + "\n  ".join(stale),
        )


if __name__ == "__main__":
    unittest.main()
