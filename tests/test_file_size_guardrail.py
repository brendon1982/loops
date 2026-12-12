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

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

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
ALLOWLIST = {
    "ralphman/agent/tests/test_runner.py",
    "ralphman/events_log.py",
    "ralphman/loop/engine.py",
    "ralphman/loop/tests/test_engine.py",
    "ralphman/migrations/board_migrations.py",
    "ralphman/migrations/registry.py",
    "ralphman/scheduler_service.py",
    "ralphman/settings.py",
    "ralphman/tests/test_board_api.py",
    "ralphman/tests/test_board_migrations.py",
    "ralphman/tests/test_chat_endpoints.py",
    "ralphman/tests/test_chats.py",
    "ralphman/tests/test_consumer_shutdown.py",
    "ralphman/tests/test_migrations.py",
    "ralphman/tests/test_server.py",
    "ralphman/tests/test_settings.py",
    "tools/board_insight.py",
    "tools/goal_tools.py",
    "tools/intent.py",
    "tools/test_tools.py",
}


def iter_python_files():
    """Yield every Python file under the repo root, skipping excluded dirs."""
    for path in REPO_ROOT.rglob("*.py"):
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        yield path


def count_lines(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in fh)


class FileSizeGuardrailTests(unittest.TestCase):
    def test_no_python_file_exceeds_limit(self):
        offenders = []
        for path in iter_python_files():
            rel = path.relative_to(REPO_ROOT).as_posix()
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
                "Split the file or, if it is a legacy oversized file being "
                "grandfathered, see AGENTS.md ('File size limit'). New "
                "allowlist entries are not allowed; the allowlist only "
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
