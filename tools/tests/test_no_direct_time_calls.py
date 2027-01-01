#!/usr/bin/env python3
"""Guard: no direct ``time.sleep(`` / ``time.monotonic(`` in production timing code.

Production modules must go through the clock seam (``shared/clock.py``:
``Clock`` / ``RealClock`` / ``get_clock()``) for timing and wait behaviour,
so tests can inject a virtual clock and no production path silently
sleeps for real. A module that calls ``time.sleep(`` or ``time.monotonic(``
directly bypasses the seam and its timing is untestable and uncontrolled.

Scope decision
--------------
This guardrail targets *timing/wait behaviour* -- blocking sleeps and
deadline loops. ``time.time()`` / ``time.monotonic()`` used purely for
timestamp *stamping* (board card timestamps, log export, etc.) are out of
scope for this guard: the feature description excludes stamping, and a
text scan cannot cleanly distinguish stamping from timing at a site. If a
legitimate timing site survives the migration, the right move is an
allowlist entry *with a documented reason*, not a weakened scan.

Allowlist policy: shrink-only. Every entry must carry a reason comment.
After the clock-seam migration goals landed the only permitted entry is
the clock module itself (``shared/clock.py`` -- the seam's own
delegation to ``time`` is the whole point of the module); the allowlist
exists for future, individually justified exceptions.

Run with:  python -m unittest tools.tests.test_no_direct_time_calls -v
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

ROOT = Path(__file__).resolve().parent.parent.parent

#: Production trees scanned for direct timing calls, as root-relative
#: paths. ``src/ralphman`` and ``src/ralphman/shared`` cover the whole
#: src-layout production package (the v2 loop lives under
#: ``src/ralphman/loop/``); a bare top-level ``loop/`` is absent by
#: design and listed so a future top-level tree is covered without
#: editing this guard.
PROD_TREES = (
    "src/ralphman",
    "tools",
    "loop",
)

#: Files excluded from the scan: test files and test-tree modules.
#: Test helpers and fakes deliberately poke at real time (fake-clock
#: sleeps, settle windows) and are governed by their own conventions.
TEST_DIR_NAMES = frozenset(("tests", "test"))


def _is_excluded(rel_parts, filename):
    """True when the file is a test file or lives in a test tree."""
    if filename.startswith("test_") or filename.startswith("conftest"):
        return True
    if any(part in TEST_DIR_NAMES for part in rel_parts[:-1]):
        return True
    return False


#: Needles that indicate direct timing/wait behaviour. ``time.time()``
#: is deliberately absent: it is the stamping use the guard excludes.
NEEDLE_PATTERNS = (
    re.compile(r"\btime\.sleep\("),
    re.compile(r"\btime\.monotonic\("),
)

#: Files allowed to call the needles directly, keyed by relative path.
#: SHRINK-ONLY: every entry must carry a reason (the comment below).
ALLOWLIST = {
    # The clock seam itself: ``RealClock`` is a thin, deliberate
    # delegation layer to the ``time`` module -- migrating it away
    # would defeat the seam's purpose. (The seam lives under the src
    # layout at ``src/ralphman/shared/clock.py``.)
    "src/ralphman/shared/clock.py": (
        "the clock seam's own RealClock delegation to time"),
}

FAIL_MESSAGE = (
    "direct time.sleep()/time.monotonic() call found in production "
    "timing code. Route timing and waits through the clock seam "
    "(shared/clock.py: Clock/RealClock, get_clock(); tests inject a "
    "FakeClock via ralphman.shared.testing) instead of calling the time module "
    "directly:\n{detail}")


def _code_lines(text):
    """The module's text with full-line comments removed.

    Comments that mention the needles (e.g. explaining the seam) are
    not violations; only executable lines carry them.
    """
    return [line for line in text.splitlines()
            if not line.lstrip().startswith("#")]


def _scan_texts(sources):
    """Yield ``(relative_path, needles)`` for every violating module.

    ``sources`` is an iterable of ``(relative_path, text)`` pairs; the
    real scan feeds it file contents (see ``_iter_sources``) and the
    synthetic tests feed it strings directly, so the detection logic
    has no filesystem dependency.
    """
    for rel, text in sources:
        code = "\n".join(_code_lines(text))
        needles = sorted({p.pattern for p in NEEDLE_PATTERNS
                          if p.search(code)})
        if needles:
            yield rel, needles


def _iter_sources():
    """Yield ``(relative_path, text)`` for every scanned production file."""
    for tree in PROD_TREES:
        base = ROOT / tree
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in sorted(filenames):
                if not name.endswith(".py"):
                    continue
                path = Path(dirpath) / name
                rel = path.relative_to(ROOT).as_posix()
                parts = rel.split("/")
                if _is_excluded(parts, name):
                    continue
                yield rel, path.read_text(encoding="utf-8")


class DirectTimeCallGuardrailTest(unittest.TestCase):
    def test_no_direct_time_calls_in_production_timing_code(self):
        allowlist_paths = set(ALLOWLIST)
        offenders = []
        for rel, needles in _scan_texts(_iter_sources()):
            if rel in allowlist_paths:
                continue
            offenders.append((rel, needles))
        if offenders:
            detail = "\n".join(
                "%s: %s" % (rel, ", ".join(needles))
                for rel, needles in offenders)
            self.fail(FAIL_MESSAGE.format(detail=detail))

    def test_allowlist_entries_still_hit_their_needle(self):
        """An allowlist entry that no longer violates the scan is dead
        weight: the allowlist only shrinks, so remove it."""
        sources = dict(_iter_sources())
        for rel in ALLOWLIST:
            self.assertIn(rel, sources,
                          "allowlist entry has no matching file: %s" % rel)
            hits = list(_scan_texts([(rel, sources[rel])]))
            self.assertTrue(
                hits,
                "allowlist entry no longer violates the scan -- remove "
                "it (shrink-only policy): %s" % rel)


class ScannerSyntheticTest(unittest.TestCase):
    """The scanner itself: a synthetic violator is caught, a seam-using
    module is accepted, and allowlisted modules are recognised."""

    def test_sleep_violation_is_detected(self):
        hits = list(_scan_texts([
            ("ralphman/synthetic_violator.py",
             "import time\ntime.sleep(1)\n"),
        ]))
        self.assertEqual(hits, [("ralphman/synthetic_violator.py",
                                 [r"\btime\.sleep\("])])

    def test_monotonic_violation_is_detected(self):
        hits = list(_scan_texts([
            ("tools/synthetic_violator.py",
             "deadline = time.monotonic() + 5\n"),
        ]))
        self.assertEqual(hits, [("tools/synthetic_violator.py",
                                 [r"\btime\.monotonic\("])])

    def test_seam_using_module_is_accepted(self):
        hits = list(_scan_texts([
            ("ralphman/synthetic_ok.py",
             "from ralphman.shared.clock import get_clock\n"
             "clock = get_clock()\n"
             "clock.sleep(1)\n"),
        ]))
        self.assertEqual(hits, [])

    def test_stamping_time_time_is_out_of_scope(self):
        hits = list(_scan_texts([
            ("ralphman/synthetic_stamp.py",
             "created_at = time.time()\n"),
        ]))
        self.assertEqual(hits, [])

    def test_comment_mentions_are_not_violations(self):
        hits = list(_scan_texts([
            ("ralphman/synthetic_comment.py",
             "# time.sleep() must go through the clock seam\n"),
        ]))
        self.assertEqual(hits, [])

    def test_test_trees_are_not_scanned(self):
        self.assertTrue(_is_excluded(("ralphman", "tests", "helpers.py"),
                                     "helpers.py"))
        self.assertTrue(_is_excluded(("ralphman", "tests", "x_helpers.py"),
                                     "x_helpers.py"))
        self.assertTrue(_is_excluded(("tools",), "test_something.py"))
        self.assertFalse(_is_excluded(("ralphman",), "processes.py"))


if __name__ == "__main__":
    unittest.main()
