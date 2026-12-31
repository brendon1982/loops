"""Repo-wide guardrail: no NEW sys.path mutations or flat production imports.

Two related conventions are gated here (see AGENTS.md, "Static
analysis"):

1. ``sys.path.insert``/``append``/``remove`` — enforced by the semgrep
   rule ``no-sys-path-mutation`` (``.semgrep/rules/``) with the
   grandfathered file set frozen in ``.semgrep/allowlist-sys-path.txt``.
   Test modules get ``src/`` and ``src/ralphman/`` on PYTHONPATH from
   the runner (``run_tests_parallel.py`` ``_task_env``); production
   code resolves its imports relative to ``__file__``. Neither needs a
   per-file path hack, so no new mutation is ever legitimate.

2. Flat production imports (``import board_api``, ``from paths
   import ...`` — top-level ``src/ralphman`` module names) — enforced
   by *this* test, not by semgrep. Rationale: the banned scope is a
   file-class rule (production code only — indented/runtime flat
   imports inside test trees are load-bearing and stay allowed), and
   semgrep allowlists filter whole files, not import statements. A
   Python guard with the scope expressed directly is clearer and
   cheaper than a pattern rule plus a per-statement exemption
   mechanism that does not exist. The grandfathered file set is frozen
   in ``.semgrep/allowlist-flat-imports.txt``.

Allowlist policy (both lists)
-----------------------------
* Entries may be DELETED as files stop violating (the lists only
  shrink); a stale entry — a listed file that no longer violates —
  fails this test.
* NEW entries are NOT allowed: the frozen counts below are the
  ceilings. Adding an entry (or growing past a count) means the gate
  is being bypassed, not used.
"""

import os
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent

#: Frozen ceilings on the grandfathered sets: the exact allowlist line
#: counts. Lower them (and the allowlists) as violations are fixed; never
#: raise them. (The guardrail only enforces ``<= ceiling``, so a ratchet
#: needs the constants updated alongside each shrink.)
FROZEN_SYS_PATH_FILES = 341
FROZEN_FLAT_IMPORT_FILES = 33


def resolve_scan_root() -> Path:
    """The tree the guardrail walks: ``RALPH_SCAN_ROOT`` when it names
    an existing directory, else the checkout root.

    Mirrors ``ralphman.source_root.resolve_scan_root`` (the single
    scan-root notion), read directly from the environment because this
    test is stdlib-only and runs before any package import.
    """
    scan_root = (os.environ.get("RALPH_SCAN_ROOT") or "").strip()
    if scan_root and os.path.isdir(scan_root):
        return Path(os.path.realpath(scan_root))
    return REPO_ROOT


# Directories whose on-disk Python files are never gated: build output
# (``build/``, ``dist/``) holds copies of the same sources, and
# ``node_modules``/``.venv`` are vendored. Matched as path parts
# relative to the scan root, same convention as the file-size
# guardrail, so a scan root under ``.worktrees`` is still scanned.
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
    "build",
    ".worktrees",
}


def tracked_python_files():
    """Sorted scan-root-relative paths of the Python files to gate.

    Union of ``git ls-files`` (tracked sources, the source of truth)
    and an on-disk walk that skips ``EXCLUDED_DIRS`` — so an untracked
    scratch file is still caught, while build copies and vendored
    trees are not.
    """
    root = resolve_scan_root()
    out = subprocess.run(
        ["git", "ls-files", "*.py"],
        cwd=root, capture_output=True, text=True, check=True).stdout
    rels = {line for line in out.splitlines() if line}
    for path in root.rglob("*.py"):
        rel_parts = path.resolve().relative_to(root.resolve()).parts
        if any(part in EXCLUDED_DIRS for part in rel_parts):
            continue
        rels.add(path.resolve().relative_to(root.resolve()).as_posix())
    return sorted(rels)


def _is_test_file(rel):
    """Test-tree membership, same convention as the other guardrails:
    under a ``tests/`` directory, or a ``test_``-prefixed file."""
    parts = rel.split("/")
    return ("tests" in parts[:-1]
            or Path(rel).name.startswith("test_"))


def _flat_names():
    """Top-level module names directly under ``src/ralphman`` — the
    flat-import surface this guardrail freezes."""
    pkg = resolve_scan_root() / "src" / "ralphman"
    names = set()
    for entry in os.listdir(pkg):
        if entry.endswith(".py"):
            names.add(entry[:-3])
        elif os.path.isdir(pkg / entry):
            names.add(entry)
    names -= {"__pycache__", "static", "tests"}
    return names


def _flat_import_violations(rel, names):
    """Top-level (column-0) flat imports of *names* in one file.

    Only truly top-level imports are violations: indented (runtime)
    flat imports inside test trees are load-bearing — they run after
    the test module has wired ``src/`` onto ``sys.path`` — and stay
    allowed. Production code has no such runtime-import idiom, so the
    column-0 rule catches every real production offender.
    """
    import ast
    path = resolve_scan_root() / rel
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    except (OSError, SyntaxError, ValueError):
        return []
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in names:
                    hits.append((node.lineno, alias.name))
        elif (isinstance(node, ast.ImportFrom) and node.level == 0
                and node.module
                and node.module.split(".")[0] in names):
            hits.append((node.lineno, node.module))
    # Keep only column-0 nodes: ast nodes carry col_offset except the
    # Module itself.
    lines = path.read_text(encoding="utf-8").splitlines()
    return [(ln, name) for ln, name in hits
            if not lines[ln - 1][:1].isspace()]


def _read_allowlist(name):
    path = REPO_ROOT / ".semgrep" / name
    return [line.strip() for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


class _AllowlistHygieneTests(unittest.TestCase):
    """Shared checks for both frozen allowlists: sorted, unique, no
    stale entries, and at or below the frozen count.

    Abstract: subclasses set ``list_name``/``frozen_count``; the base
    itself runs nothing (unittest would otherwise collect it).
    """

    list_name = None
    frozen_count = None

    def setUp(self):
        if self.list_name is None:
            self.skipTest("abstract base")

    def entries(self):
        return _read_allowlist(self.list_name)

    def test_sorted_and_unique(self):
        entries = self.entries()
        self.assertEqual(entries, sorted(entries),
                         "%s must be sorted" % self.list_name)
        self.assertEqual(len(entries), len(set(entries)),
                         "%s has duplicate entries" % self.list_name)

    def test_count_at_or_below_frozen_ceiling(self):
        entries = self.entries()
        self.assertLessEqual(
            len(entries), self.frozen_count,
            "%s grew beyond the frozen count (%d): the allowlist "
            "only shrinks — do not add entries" %
            (self.list_name, self.frozen_count))

    def test_no_stale_entries(self):
        """Every listed file must still actually violate."""
        raise NotImplementedError


class SysPathAllowlistTests(_AllowlistHygieneTests):
    list_name = "allowlist-sys-path.txt"
    frozen_count = FROZEN_SYS_PATH_FILES

    def _violates(self, rel):
        import re
        pattern = re.compile(r"sys\.path\.(insert|append|remove)\b")
        try:
            text = (resolve_scan_root() / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return False
        return bool(pattern.search(text))

    def test_no_stale_entries(self):
        stale = [e for e in self.entries() if not self._violates(e)]
        self.assertEqual(
            stale, [],
            "stale sys.path allowlist entries (file no longer "
            "mutates sys.path — remove it): %s" % stale)


class FlatImportAllowlistTests(_AllowlistHygieneTests):
    list_name = "allowlist-flat-imports.txt"
    frozen_count = FROZEN_FLAT_IMPORT_FILES

    def test_no_stale_entries(self):
        names = _flat_names()
        stale = [e for e in self.entries()
                 if not _flat_import_violations(e, names)]
        self.assertEqual(
            stale, [],
            "stale flat-import allowlist entries (file no longer has "
            "top-level flat imports — remove it): %s" % stale)


class NoNewFlatImportsTests(unittest.TestCase):
    """Production files outside the allowlist must not grow top-level
    flat imports of ``src/ralphman`` module names."""

    def test_no_unlisted_violations(self):
        names = _flat_names()
        allowlisted = set(_read_allowlist("allowlist-flat-imports.txt"))
        violations = []
        for rel in tracked_python_files():
            # Scope: production code only. Test trees keep their
            # runtime flat-import idiom (see module docstring); tools/
            # scripts are dev harnesses whose sys.path wiring is part
            # of their allowlisted legacy set, not production imports.
            if _is_test_file(rel) or rel.startswith("tools/"):
                continue
            # An untracked scratch file still violates the convention
            # (it is production-shaped code); only the allowlist
            # membership is tracked-file based, so check on disk.
            if not (resolve_scan_root() / rel).is_file():
                continue
            if _flat_import_violations(rel, names):
                violations.append(rel)
        # Probe with an explicitly untracked scratch file: the gate
        # must fail on it even though ``git ls-files`` never lists it.
        scratch = "scratch_flat_import_probe.py"
        scratch_path = resolve_scan_root() / scratch
        scratch_path.write_text("import board_api\n", encoding="utf-8")
        try:
            self.assertTrue(
                _flat_import_violations(scratch, names),
                "flat-import detection missed an untracked scratch "
                "file — the gate would not catch new violations")
        finally:
            scratch_path.unlink()
        new = sorted(set(violations) - allowlisted)
        self.assertEqual(
            new, [],
            "new files with top-level flat imports (use the "
            "package-qualified import, e.g. ``from ralphman.paths "
            "import ...``): %s" % new)


if __name__ == "__main__":
    unittest.main()
