"""ProgressStore tests: read/append/replace/append_note, prompt cap,
placeholder, and concurrent read-modify-write safety.

Run with:  python -m unittest ralphman.loop.tests.test_progress_store -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "tests"))

from ralphman.loop.progress_store import (  # noqa: E402
    EMPTY_PLACEHOLDER,
    PROMPT_LIMIT,
    ProgressStore,
    truncation_marker,
)
from db_template import GoalTemplateMixin  # noqa: E402


class ProgressStoreTestBase(GoalTemplateMixin, unittest.TestCase):
    """One pre-migrated goal-DB template per class, one copy per test.

    The migration run happens once per class (``setUpClass``); each
    test copies the template into its own subdirectory and opens
    ``ProgressStore`` over the copy with the test-only
    ``journal_mode`` seam (``"OFF"`` — no WAL churn for throwaway
    databases).
    """

    def store(self) -> ProgressStore:
        return ProgressStore(self.db_path,
                             journal_mode=self.template_journal_mode)


class TestConstruction(ProgressStoreTestBase):
    def test_construction_migrates_the_goal_db(self):
        store = self.store()
        # The progress table exists and the record starts empty.
        self.assertEqual(store.read(), "")

    def test_construction_is_idempotent(self):
        self.store()
        store = self.store()
        store.append("first")
        self.assertEqual(store.read(), "first\n")


class TestRead(ProgressStoreTestBase):
    def test_read_empty(self):
        self.assertEqual(self.store().read(), "")

    def test_read_for_prompt_empty_placeholder(self):
        self.assertEqual(self.store().read_for_prompt(), EMPTY_PLACEHOLDER)

    def test_read_for_prompt_whitespace_only_placeholder(self):
        store = self.store()
        store.replace("   \n  ")
        self.assertEqual(store.read_for_prompt(), EMPTY_PLACEHOLDER)

    @staticmethod
    def _marker_in(text: str) -> str:
        """The actionable marker embedded in a truncated prompt text."""
        start = text.index("... [")
        end = text.index("] ...", start) + len("] ...")
        return text[start - 2:end]

    def test_read_for_prompt_head_tail_cut_at_default_limit(self):
        store = self.store()
        total = PROMPT_LIMIT + 500
        store.replace("x" * total)
        text = store.read_for_prompt()
        marker = self._marker_in(text)
        # The result honours the limit: head + marker + tail <= limit.
        self.assertLessEqual(len(text), PROMPT_LIMIT + len(marker))
        # Both ends of the record survive (head+tail, not tail-cut).
        self.assertTrue(text.startswith("x"))
        self.assertTrue(text.endswith("x"))
        # The raw read is not capped.
        self.assertEqual(len(store.read()), total)

    def test_read_for_prompt_custom_limit(self):
        store = self.store()
        store.replace("x" * 5000)
        text = store.read_for_prompt(limit=2000)
        marker = self._marker_in(text)
        self.assertLessEqual(len(text), 2000 + len(marker))
        # The omitted count is exact: total minus the kept record
        # characters. The marker is embedded in the output, so the
        # halves are recovered by stripping the marker's own
        # surrounding blank lines (the marker text itself is not part
        # of the record).
        omitted = int(marker.split(" characters omitted")[0].split("[")[1])
        head = text.split(marker)[0]
        tail = text.split(marker)[1]
        self.assertEqual(omitted, 5000 - len(head.strip("\n"))
                         - len(tail.strip("\n")))
        # The kept halves are the head budget and the tail remainder.
        self.assertEqual(len(head), int(2000 * 0.4))
        self.assertEqual(len(tail), 5000 - omitted - len(head) + 2)

    def test_read_for_prompt_marker_names_omitted_count_and_recovery(self):
        store = self.store()
        store.replace("x" * (PROMPT_LIMIT + 1234))
        text = store.read_for_prompt()
        marker = self._marker_in(text)
        self.assertIn("characters omitted", marker)
        self.assertIn('progress_update mode "read"', marker)
        self.assertIn('mode "replace"', marker)
        self.assertIn("condensed version", marker)

    def test_read_for_prompt_snaps_head_cut_to_section_boundary(self):
        store = self.store()
        # A record whose head budget lands mid-section: the head cut
        # must back up to the nearest preceding ``## `` heading.
        sections = []
        for index in range(20):
            sections.append("## Section %d\n\n%s\n"
                            % (index, "y" * 900))
        store.replace("".join(sections))
        limit = 4000
        text = store.read_for_prompt(limit=limit)
        marker = self._marker_in(text)
        head = text.split(marker)[0]
        # The head ends at a section boundary: it starts with a heading
        # and does not slice one in half.
        self.assertTrue(head.startswith("## Section 0"))
        self.assertNotIn("## Sectio\n", head)
        # The tail survives: the last section is present.
        self.assertIn("## Section 19", text)

    def test_read_for_prompt_under_limit_is_untouched(self):
        store = self.store()
        store.replace("hello")
        self.assertEqual(store.read_for_prompt(), "hello")
        # A custom limit above the text also passes through.
        self.assertEqual(store.read_for_prompt(limit=1000), "hello")

    def test_read_for_prompt_empty_record_with_custom_limit(self):
        store = self.store()
        self.assertEqual(store.read_for_prompt(limit=1000),
                         EMPTY_PLACEHOLDER)


class TestAppend(ProgressStoreTestBase):
    def test_append_to_empty(self):
        store = self.store()
        store.append("## Iteration 1\n\nDid the thing.")
        self.assertEqual(store.read(), "## Iteration 1\n\nDid the thing.\n")

    def test_append_blank_line_joined(self):
        store = self.store()
        store.append("first")
        store.append("second")
        self.assertEqual(store.read(), "first\n\nsecond\n")

    def test_append_strips_surrounding_whitespace(self):
        store = self.store()
        store.append("  \n  section  \n\n")
        self.assertEqual(store.read(), "section\n")

    def test_append_empty_section_is_noop(self):
        store = self.store()
        store.append("first")
        store.append("   ")
        self.assertEqual(store.read(), "first\n")

    def test_append_note_same_semantics(self):
        store = self.store()
        store.append("first")
        store.append_note("## Stuck\n\n- Iteration: 1")
        self.assertEqual(store.read(),
                         "first\n\n## Stuck\n\n- Iteration: 1\n")


class TestReplace(ProgressStoreTestBase):
    def test_replace_wholesale(self):
        store = self.store()
        store.append("old")
        store.replace("brand new text")
        self.assertEqual(store.read(), "brand new text")

    def test_replace_empty(self):
        store = self.store()
        store.append("old")
        store.replace("")
        self.assertEqual(store.read(), "")


class TestConcurrency(ProgressStoreTestBase):
    def test_concurrent_appends_are_serialised(self):
        """Two threads appending at once must not lose a section.

        Each writer appends a distinct section; the read-modify-write
        runs inside one ``BEGIN IMMEDIATE`` transaction, so all writes
        land (WAL lets the readers run concurrently with the writers).
        """
        store = self.store()
        errors: list[BaseException] = []
        barrier = threading.Barrier(4)

        def writer(index: int) -> None:
            # A fresh store per thread: sqlite3 connections are not
            # shareable across threads, and each write opens its own
            # connection anyway (per-write connect discipline).
            thread_store = self.store()
            try:
                barrier.wait(timeout=10)
                for round_index in range(10):
                    thread_store.append(
                        f"writer {index} round {round_index}")
            except BaseException as exc:  # noqa: BLE001 - report to test
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,))
                   for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [])
        text = store.read()
        sections = [line for line in text.splitlines() if line]
        # 4 writers x 10 rounds, each section on one line.
        self.assertEqual(len(sections), 40)
        for index in range(4):
            for round_index in range(10):
                self.assertIn(f"writer {index} round {round_index}", text)


if __name__ == "__main__":
    unittest.main()
