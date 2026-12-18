"""Repo-wide guardrail: no Python file may exceed 500 lines.

This test walks every Python file in the repository (skipping
``__pycache__``, ``.venv``, ``node_modules``, and vendored directories)
and fails if any file exceeds ``MAX_LINES`` unless it appears in
``ALLOWLIST``.

Allowlist policy
----------------
The entries below are legacy oversized files that were already over the
limit when this guardrail was introduced. They are grandfathered in so
the suite stays green while the split goals land.

* Allowlist entries MUST be removed as the corresponding split goals
  land (a file that drops to <= 500 lines must be taken off the list).
* NEW entries are NOT allowed. If a file you are touching is over 500
  lines, split it instead (see AGENTS.md, "File size limit").
"""

import os
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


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

# Directories that are never walked.
EXCLUDED_DIRS = {
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "vendor",
    "vendored",
    "third_party",
}

# Legacy oversized files (grandfathered). See module docstring: this list
# only shrinks; do not add new entries.
ALLOWLIST = set()


def iter_python_files(root):
    """Yield every Python file under *root*, skipping excluded dirs."""
    for path in root.rglob("*.py"):
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        yield path


def count_lines(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in fh)


class FileSizeGuardrailTests(unittest.TestCase):
    def test_no_python_file_exceeds_limit(self):
        root = resolve_scan_root()
        offenders = []
        for path in iter_python_files(root):
            rel = path.relative_to(root).as_posix()
            if rel in ALLOWLIST:
                continue
            lines = count_lines(path)
            if lines > MAX_LINES:
                offenders.append((rel, lines))

        if offenders:
            offenders.sort(key=lambda item: -item[1])
            listing = "\n".join(
                f"  {rel}: {lines} lines" for rel, lines in offenders
            )
            self.fail(
                f"{len(offenders)} Python file(s) exceed the {MAX_LINES}-line "
                f"limit:\n{listing}\n\n"
                "Acceptable fixes: trim comments/docstrings, split the file "
                "mechanically by area, or move code/tests to a module where "
                "they cohesively belong (see AGENTS.md, 'File size limit'). "
                "If the file contains tests: do NOT delete tests or merge "
                "their assertions into unrelated tests to reduce line count "
                "— that violates the test-discipline rules in AGENTS.md. "
                "New allowlist entries are not allowed; the allowlist only "
                "shrinks as split goals land."
            )

    def test_allowlist_contains_no_stale_entries(self):
        """Allowlist entries must still exist and still be oversized.

        A file that has dropped to <= 500 lines must be removed from the
        allowlist so the list only shrinks.
        """
        stale = []
        for rel in sorted(ALLOWLIST):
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
