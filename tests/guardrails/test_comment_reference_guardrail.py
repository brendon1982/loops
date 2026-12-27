"""Repo-wide guardrail: no goal-number references in comments or docs.

This test scans every tracked ``.py``, ``.js``, and ``.md`` file in the
repository (excluding ``goals/``, ``.ralph/``, ``.git/``,
``__pycache__/``, and this test file itself) for references to
historical goal numbers — the pattern ``goal[- _]?[a-z]?[0-9]{1,3}``
(case-insensitive), covering numeric ids ("goal 12") and
single-letter-prefixed ids ("goal F1" from the chat-compaction
feature) — and fails if any are found.

Why
---
Goal numbers are ephemeral work-item identifiers that stop mapping to
anything once the goal files are archived. Referencing them in comments,
docstrings, or docs leaves future readers with dangling pointers. The
convention (see AGENTS.md, "No goal/file numbers in comments") is to
describe the change or behavior instead: "the dispatcher" not "goal 29's
dispatcher".

Scope decisions
---------------
* A plain regex over file contents is used; no AST-based comment
  extractor. The pattern is specific enough ("goal" immediately followed
  by an optional separator, an optional single letter, and 1-3 digits)
  that false positives in code are negligible.
* ``goals/`` and ``.ralph/`` are excluded wholesale: goal files are
  historical records whose whole purpose is to carry goal numbers.
* No allowlist. If a legitimate non-reference use of the pattern ever
  appears, rewrite the text rather than allowlisting it.
"""

import re
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

# goal, optionally followed by one separator (-, space, or _), an
# optional single letter (letter-prefixed ids like "goal F1"), and 1-3
# digits, ending at a word boundary. Case-insensitive.
PATTERN = re.compile(r"goal[- _]?[a-z]?[0-9]{1,3}\b", re.IGNORECASE)

# File extensions scanned.
SCANNED_SUFFIXES = {".py", ".js", ".md"}

# Path prefixes never scanned.
# ``goals/`` still exists on disk (its removal lands with the root-files
# goal) but the Goals screen and its feeder are gone; the exclusion stays
# until the directory itself is deleted.
# ``.semgrep/tests/`` holds rule-fixture files whose whole purpose is to
# contain violations of repo conventions (goal-number references, raw
# sqlite connects, ...); scanning them would forbid the fixtures from
# demonstrating the rules they guard.
EXCLUDED_PREFIXES = ("goals/", ".ralph/", ".git/", "__pycache__/",
                     ".semgrep/tests/")

# Files never scanned (relative to the repo root, POSIX separators).
EXCLUDED_FILES = {
    "tests/guardrails/test_comment_reference_guardrail.py",  # this test
}


def tracked_files():
    """Yield the paths of all git-tracked files with a scanned suffix."""
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "git ls-files failed: "
            + result.stderr.decode("utf-8", errors="replace")
        )
    for raw in result.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="replace")
        if Path(rel).suffix.lower() not in SCANNED_SUFFIXES:
            continue
        if rel.startswith(EXCLUDED_PREFIXES):
            continue
        if rel in EXCLUDED_FILES:
            continue
        yield rel


def find_violations(rel):
    """Return a list of (line_number, line_text) for each match in a file."""
    path = REPO_ROOT / rel
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    hits = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if PATTERN.search(line):
            hits.append((lineno, line.strip()))
    return hits


class CommentReferenceGuardrailTests(unittest.TestCase):
    def test_no_goal_number_references(self):
        offenders = []
        scanned = 0
        for rel in tracked_files():
            scanned += 1
            for lineno, line in find_violations(rel):
                offenders.append(f"  {rel}:{lineno}: {line}")

        if offenders:
            self.fail(
                f"{len(offenders)} goal-number reference(s) found in "
                f"{scanned} scanned file(s):\n" + "\n".join(offenders) + "\n\n"
                "Do not reference goal numbers (or other ephemeral "
                "work-item identifiers) in comments, docstrings, or docs. "
                "Describe the change or behavior instead — see AGENTS.md, "
                "'No goal/file numbers in comments'. Rewrite the reference "
                "to keep the intent and drop the number; do not delete the "
                "surrounding content."
            )


if __name__ == "__main__":
    unittest.main()
