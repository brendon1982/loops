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
    condensation_notice,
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

    def test_read_for_prompt_over_limit_yields_condensation_notice(self):
        store = self.store()
        total = PROMPT_LIMIT + 500
        store.replace("x" * total)
        text = store.read_for_prompt()
        # The prompt copy is the instruction-only notice: no record
        # content survives, and the notice names the stored length and
        # the limit.
        self.assertEqual(text, condensation_notice(total, PROMPT_LIMIT))
        self.assertNotIn("xxxx", text)  # no record content survives
        # The raw read is not capped: the stored record is untouched.
        self.assertEqual(len(store.read()), total)

    def test_read_for_prompt_custom_limit_notice_names_limit(self):
        store = self.store()
        store.replace("x" * 5000)
        text = store.read_for_prompt(limit=2000)
        self.assertEqual(text, condensation_notice(5000, 2000))
        self.assertIn("5000", text)
        self.assertIn("2000", text)

    def test_read_for_prompt_notice_names_recovery_path(self):
        store = self.store()
        store.replace("x" * (PROMPT_LIMIT + 1234))
        text = store.read_for_prompt()
        self.assertIn("exceeds the prompt limit", text)
        self.assertIn('progress_update mode "read"', text)
        self.assertIn('mode "replace"', text)
        self.assertIn("condensed version", text)

    def test_read_for_prompt_over_limit_sections_not_sliced(self):
        store = self.store()
        # A multi-section record over the limit: the notice replaces
        # the whole record — no section is sliced in half, and the
        # stored record still holds every section.
        sections = []
        for index in range(20):
            sections.append("## Section %d\n\n%s\n"
                            % (index, "y" * 900))
        store.replace("".join(sections))
        text = store.read_for_prompt(limit=4000)
        self.assertEqual(text, condensation_notice(len(store.read()), 4000))
        self.assertNotIn("## Section", text)
        self.assertIn("## Section 19", store.read())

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


class TestReplace(ProgressStoreTestBase):
    """Wholesale rewrite semantics (the record is a single row)."""

    def test_replace_rewrites_wholesale(self):
        store = self.store()
        store.append("first")
        store.replace("rewritten")
        self.assertEqual(store.read(), "rewritten")

    def test_read_for_prompt_over_limit_yields_notice_stored_intact(self):
        """An over-limit record yields the condensation notice on the
        prompt copy; the stored record is untouched."""
        store = self.store()
        store.replace("A" * 1500)
        store.append("B" * 1500)
        text = store.read_for_prompt(limit=1000)
        self.assertEqual(text, condensation_notice(len(store.read()), 1000))
        self.assertNotIn("A", text)
        self.assertNotIn("B", text)
        # Both sections survive in the stored record.
        self.assertIn("A", store.read())
        self.assertIn("B", store.read())

    def test_append_note_appends_to_the_record(self):
        store = self.store()
        store.append("a working section")
        store.append_note("a diagnostic note")
        text = store.read()
        # Blank-line-joined append: the note lands after the existing
        # section, mirroring the ``append`` semantics.
        self.assertEqual(text, "a working section\n\na diagnostic note\n")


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
                for note_index in range(10):
                    thread_store.append(
                        f"writer {index} note {note_index}")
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
        # 4 writers x 10 sections, each section on one line.
        self.assertEqual(len(sections), 40)
        for index in range(4):
            for note_index in range(10):
                self.assertIn(f"writer {index} note {note_index}", text)


class TestClockSeam(ProgressStoreTestBase):
    """``_mutate``'s busy-retry deadline loop takes an injected clock.

    The store's ``clock`` seam (default ``RealClock``) drives the
    retry-after-lock deadline: with a :class:`FakeClock` the 60-second
    deadline and its 0.01-second slices are consumed instantly. The
    same seam stamps the ``updated`` column (``clock.now()``).
    """

    def test_updated_stamp_uses_injected_clock(self):
        # The ``updated`` column is stamped through the seam, not
        # ``time.time()``: with a FakeClock the stored stamp is the
        # virtual time of the write.
        from shared.testing import FakeClock

        clock = FakeClock(start=1000.0)
        store = ProgressStore(self.db_path,
                              journal_mode=self.template_journal_mode,
                              clock=clock)
        store.append("first")
        clock.advance(50.0)
        store.replace("second")

        from tools.sqlite_conn import connect as _connect
        conn = _connect(self.db_path, mode="reader")
        try:
            row = conn.execute(
                "SELECT text, updated FROM progress WHERE id = 1"
            ).fetchone()
        finally:
            conn.close()
        # Single-row table: the last write's text and its virtual-time
        # stamp survive; the first write's stamp was overwritten by the
        # second (the seam, not ``time.time()``, produced it).
        self.assertEqual(row[0], "second")
        self.assertEqual(row[1], 1050.0)

    def test_mutate_retry_after_lock_uses_injected_clock(self):
        import sqlite3
        from unittest import mock
        from shared.testing import FakeClock

        from ralphman.loop import progress_store as store_module

        clock = FakeClock()
        store = ProgressStore(self.db_path,
                              journal_mode=self.template_journal_mode,
                              clock=clock)
        plain_sleep = clock.sleep

        def advancing_sleep(seconds):
            plain_sleep(seconds)
            clock.advance(seconds)  # virtual time burns the deadline

        clock.sleep = advancing_sleep
        real_connect = store_module.sqlite_conn.connect
        calls = []

        def locked_then_ok(db_path, **kwargs):
            calls.append(db_path)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real_connect(db_path, **kwargs)

        with mock.patch.object(store_module.sqlite_conn, "connect",
                               locked_then_ok):
            store.append("after-lock")

        # One locked attempt, one retry: the retry slept the recorded
        # 0.01-second slice instead of really waiting.
        self.assertEqual(len(calls), 2)
        self.assertIn(0.01, clock.sleeps)
        self.assertEqual(store.read(), "after-lock\n")

    def test_mutate_gives_up_at_deadline_with_fake_clock(self):
        import sqlite3
        from unittest import mock
        from shared.testing import FakeClock

        from ralphman.loop import progress_store as store_module

        clock = FakeClock()
        store = ProgressStore(self.db_path,
                              journal_mode=self.template_journal_mode,
                              clock=clock)
        plain_sleep = clock.sleep

        def advancing_sleep(seconds):
            plain_sleep(seconds)
            clock.advance(seconds)  # virtual time burns the deadline

        clock.sleep = advancing_sleep
        with mock.patch.object(store_module.sqlite_conn, "connect",
                               side_effect=sqlite3.OperationalError(
                                   "database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                store.append("never")

        # ~60s deadline consumed in 0.01-second slices, instantly.
        self.assertGreaterEqual(len(clock.sleeps), 5900)
        self.assertTrue(all(s == 0.01 for s in clock.sleeps))
        # One slice may overshoot the deadline by up to one slice width
        # (the deadline is checked before each sleep).
        self.assertLessEqual(clock.total_slept(), 60.01)


if __name__ == "__main__":
    unittest.main()
