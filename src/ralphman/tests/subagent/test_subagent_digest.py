#!/usr/bin/env python3
"""Unit tests for :mod:`ralphman.subagent.digest` formatting.

Pure-function coverage of ``format_digest``'s shape: the status
header, the brief anchor line (task section, fallback, truncation,
empty-brief omission), the shared waited line (both anchors,
missing-finished omission, custom labels via the record), the
optional report sections, and the bounded transcript tail.

Everything is synthetic dicts and a fake store — no chat store, no
events log, no network, no real data dir, no wall-clock assertions
(the timestamps passed are fixed unix floats).

Run with:  python -m unittest ralphman.tests.subagent.test_subagent_digest -v
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "migrations"))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

from ralphman.shared import network_guard  # noqa: E402


def setUpModule():
    """Install the fail-fast network guard (AGENTS.md requirement)."""
    network_guard.setUpModule()


def tearDownModule():
    """Restore the real ``socket.create_connection``."""
    network_guard.tearDownModule()

from ralphman.subagent.digest import (BRIEF_MAX_CHARS,  # noqa: E402
                                      format_digest)

#: Two fixed anchors on the same UTC day, 6m 33s apart.
SPAWNED_TS = 1_700_000_000.0  # 2023-11-14 22:13:20 UTC
FINISHED_TS = SPAWNED_TS + 393


class _FakeStore:
    """The tail source: canned rows, or an optional read failure."""

    def __init__(self, messages=None, fail=False):
        self._messages = messages or []
        self._fail = fail

    def list_subagent_messages(self, run_id):
        if self._fail:
            raise RuntimeError("db down")
        return list(self._messages)


def _run(**overrides):
    """A minimal finished run record with the overrides applied."""
    record = {"id": "r_9f2c1a", "chat_id": "c1", "brief": "",
              "label": None, "status": "complete", "iterations": 4,
              "report": None, "error": None, "tool_call_id": "call-a",
              "started": SPAWNED_TS, "finished": FINISHED_TS}
    record.update(overrides)
    return record


class BriefAnchorTests(unittest.TestCase):
    """The ``Brief:`` line: the quoted first task line of the brief."""

    def _brief_line(self, brief):
        digest = format_digest(_run(brief=brief))
        for line in digest.splitlines():
            if line.startswith("Brief: "):
                return line
        return None

    def test_task_heading_section_first_line_is_quoted(self):
        brief = ("## Context\nStand up the staging server first.\n\n"
                 "## Task\nUX review of the login flow against "
                 "docs/ux-guidelines.md\nMore task text.\n")
        self.assertEqual(
            self._brief_line(brief),
            'Brief: "UX review of the login flow against '
            'docs/ux-guidelines.md"')

    def test_no_heading_falls_back_to_first_nonempty_line(self):
        brief = "\n\nFix the flaky retry test.\nSecond line ignored.\n"
        self.assertEqual(
            self._brief_line(brief), 'Brief: "Fix the flaky retry test."')

    def test_list_prefixes_are_stripped(self):
        brief = "## Task\n- **Do the rename:** update every import.\n"
        self.assertEqual(
            self._brief_line(brief), 'Brief: "update every import."')

    def test_long_anchor_is_truncated_with_ellipsis(self):
        long_line = "L" * (BRIEF_MAX_CHARS + 50)
        line = self._brief_line("## Task\n" + long_line + "\n")
        self.assertIsNotNone(line)
        self.assertTrue(line.endswith("\u2026\""))
        # The quoted content never exceeds the bound.
        quoted = line[len("Brief: "):].strip('"')
        self.assertLessEqual(len(quoted), BRIEF_MAX_CHARS)

    def test_empty_brief_omits_the_line(self):
        self.assertIsNone(self._brief_line(""))
        self.assertIsNone(self._brief_line(None))
        self.assertIsNone(self._brief_line("## Task\n\n   \n"))

    def test_absent_brief_omits_the_line_without_raising(self):
        run = _run()
        del run["brief"]
        digest = format_digest(run)
        self.assertNotIn("Brief:", digest)


class WaitedLineTests(unittest.TestCase):
    """The ``Waited:`` line via the shared duration helper."""

    def _waited_line(self, run):
        for line in format_digest(run).splitlines():
            if line.startswith("Waited: "):
                return line
        return None

    def test_both_anchors_produce_the_waited_line(self):
        line = self._waited_line(_run())
        self.assertIsNotNone(line)
        self.assertIn("Waited: 6m 33s", line)
        self.assertIn("spawned ", line)
        self.assertIn("finished ", line)

    def test_missing_finished_omits_the_line(self):
        # An interrupted/cancelled run never gets a fabricated end
        # anchor inside the formatter.
        self.assertIsNone(self._waited_line(_run(finished=None)))

    def test_missing_started_omits_the_line(self):
        self.assertIsNone(self._waited_line(_run(started=None)))

    def test_labels_pass_through_to_the_shared_helper(self):
        # The digest uses the spawned/finished wording; the helper's
        # watch wording must not leak in.
        line = self._waited_line(_run())
        self.assertIn("(spawned ", line)
        self.assertNotIn("registered", line)
        self.assertNotIn("fired", line)


class DigestShapeTests(unittest.TestCase):
    """The full digest shape and the unchanged optional sections."""

    def test_header_order_brief_then_waited_then_body(self):
        digest = format_digest(_run(
            brief="## Task\nUX review of the login flow",
            report={"summary": "Looks good."}))
        lines = digest.splitlines()
        self.assertEqual(
            lines[0],
            "Subagent run run finished: status 'complete' "
            "(run id: r_9f2c1a).")
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[2],
                         'Brief: "UX review of the login flow"')
        self.assertTrue(lines[3].startswith("Waited: "))
        # The body follows unchanged.
        self.assertEqual(lines[4], "Iterations: 4")
        self.assertEqual(lines[5], "")
        self.assertEqual(lines[6], "Summary:")
        self.assertEqual(lines[7], "Looks good.")

    def test_minimal_record_still_formats(self):
        # The parking layer's missing-run fallback dict: no brief, no
        # timestamps — every optional line degrades away.
        digest = format_digest(
            {"id": "(unknown)", "status": "unknown", "label": None,
             "iterations": 0})
        self.assertEqual(
            digest,
            "Subagent run run finished: status 'unknown' "
            "(run id: (unknown)).")

    def test_error_and_report_sections_unchanged(self):
        digest = format_digest(_run(
            status="failed",
            report={"summary": "crashed",
                    "files_touched": ["a.py", "b.py"],
                    "test_results": "2 passed, 1 failed",
                    "open_questions": ["retry?"]},
            error="boom"))
        self.assertIn("Error: boom", digest)
        self.assertIn("Summary:\ncrashed", digest)
        self.assertIn("Files touched:\n- a.py\n- b.py", digest)
        self.assertIn("Tests:\n2 passed, 1 failed", digest)
        self.assertIn("Open questions:\n- retry?", digest)


class TailTests(unittest.TestCase):
    """The transcript tail section keeps its bounding discipline."""

    def test_tail_appended_and_capped(self):
        store = _FakeStore([
            {"role": "assistant", "content": "old output"},
            {"role": "assistant", "content": "fresh output"},
        ])
        from ralphman.subagent.digest import format_tail
        tail = format_tail(store, "r_9f2c1a")
        digest = format_digest(_run(), tail, tail_max_chars=20)
        self.assertIn("Transcript tail:", digest)
        self.assertIn("[...]", digest)

    def test_tail_read_failure_degrades_to_no_tail(self):
        from ralphman.subagent.digest import format_tail
        tail = format_tail(_FakeStore(fail=True), "r_9f2c1a")
        self.assertEqual(tail, "")


if __name__ == "__main__":
    unittest.main()
