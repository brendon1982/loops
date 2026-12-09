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

from ralphman.loop.progress_store import (  # noqa: E402
    EMPTY_PLACEHOLDER,
    PROMPT_LIMIT,
    TRUNCATION_MARKER,
    ProgressStore,
)


class ProgressStoreTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-progress-store-")
        self.db_path = os.path.join(self.tmpdir, "goal.db")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def store(self) -> ProgressStore:
        return ProgressStore(self.db_path)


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

    def test_read_for_prompt_cap_and_truncation_marker(self):
        store = self.store()
        store.replace("x" * (PROMPT_LIMIT + 500))
        text = store.read_for_prompt()
        self.assertEqual(len(text), PROMPT_LIMIT + len(TRUNCATION_MARKER))
        self.assertTrue(text.endswith(TRUNCATION_MARKER))
        # The raw read is not capped.
        self.assertEqual(len(store.read()), PROMPT_LIMIT + 500)

    def test_read_for_prompt_under_cap_is_untouched(self):
        store = self.store()
        store.replace("hello")
        self.assertEqual(store.read_for_prompt(), "hello")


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
