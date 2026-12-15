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


class TestRounds(ProgressStoreTestBase):
    """Round-scoped reads and writes.

    ``round=None`` keeps the compatibility contract: the concatenated
    view of all rounds under ``## Round N`` headers, byte-identical to
    the pre-round-dimension blob for a lone round-1 record.
    """

    def test_append_round2_does_not_touch_round1(self):
        store = self.store()
        store.append("round one section")
        store.append("round two section", round=2)
        self.assertEqual(store.read(round=1), "round one section\n")
        self.assertEqual(store.read(round=2), "round two section\n")

    def test_read_round_returns_only_that_round(self):
        store = self.store()
        store.append("alpha")
        store.append("beta", round=2)
        store.append("gamma", round=3)
        self.assertEqual(store.read(round=2), "beta\n")
        self.assertNotIn("alpha", store.read(round=2))
        self.assertNotIn("gamma", store.read(round=2))

    def test_read_none_returns_concatenated_view_with_headers(self):
        store = self.store()
        store.append("alpha")
        store.append("beta", round=2)
        view = store.read()
        self.assertIn("## Round 1", view)
        self.assertIn("alpha", view)
        self.assertIn("## Round 2", view)
        self.assertIn("beta", view)
        self.assertLess(view.index("## Round 1"), view.index("## Round 2"))

    def test_lone_round1_record_renders_bare(self):
        """The compatibility contract: a no-round record reads back
        byte-identically, without a ``## Round 1`` header of its own."""
        store = self.store()
        store.append("plain section")
        self.assertEqual(store.read(), "plain section\n")
        self.assertNotIn("## Round", store.read())

    def test_replace_round2_rewrites_only_round2(self):
        store = self.store()
        store.append("round one section")
        store.append("round two section", round=2)
        store.replace("rewritten two", round=2)
        self.assertEqual(store.read(round=1), "round one section\n")
        self.assertEqual(store.read(round=2), "rewritten two")

    def test_append_none_lands_in_default_round(self):
        store = self.store()
        store.append("two", round=2)
        store.append("one")  # no round: the default round
        self.assertEqual(store.read(round=1), "one\n")
        self.assertEqual(store.read(round=2), "two\n")

    def test_read_for_prompt_over_limit_multi_round_yields_notice(self):
        """A multi-round record over the limit yields the condensation
        notice on the concatenated view; the stored rounds are intact."""
        store = self.store()
        store.append("## Round 1\n\n" + "A" * 3000)
        store.append("## Round 2\n\n" + "B" * 3000, round=2)
        text = store.read_for_prompt(limit=1000)
        self.assertEqual(text, condensation_notice(len(store.read()), 1000))
        self.assertNotIn("A", text)
        self.assertNotIn("B", text)
        # Both rounds survive in the stored record.
        self.assertIn("A", store.read(round=1))
        self.assertIn("B", store.read(round=2))

    def test_delete_round_removes_only_that_round(self):
        """The record is a ledger, not an audit log — the
        coordinator may delete old round rows to bound the record."""
        store = self.store()
        store.append("round one section")
        store.append("round two section", round=2)
        store.append("round three section", round=3)
        store.delete_round(2)
        self.assertEqual(store.read(round=1), "round one section\n")
        self.assertEqual(store.read(round=3), "round three section\n")
        self.assertEqual(store.read(round=2), "")
        view = store.read()
        self.assertNotIn("round two section", view)
        self.assertIn("## Round 1", view)
        self.assertIn("## Round 3", view)

    def test_delete_missing_round_is_noop(self):
        store = self.store()
        store.append("only round")
        store.delete_round(7)  # no row: no-op, no error
        self.assertEqual(store.read(), "only round\n")

    def test_list_rounds_returns_rounds_with_lengths(self):
        store = self.store()
        store.append("alpha")
        store.append("beta", round=2)
        store.append("gamma", round=3)
        self.assertEqual(store.list_rounds(),
                         [(1, len("alpha\n")), (2, len("beta\n")),
                          (3, len("gamma\n"))])

    def test_list_rounds_empty_store(self):
        store = self.store()
        self.assertEqual(store.list_rounds(), [])

    def test_append_note_goes_to_default_round(self):
        store = self.store()
        store.append("two", round=2)
        store.append_note("a diagnostic note")
        self.assertEqual(store.read(round=1), "a diagnostic note\n")
        self.assertEqual(store.read(round=2), "two\n")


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


class TestClockSeam(ProgressStoreTestBase):
    """``_mutate``'s busy-retry deadline loop takes an injected clock.

    The store's ``clock`` seam (default ``RealClock``) drives the
    retry-after-lock deadline: with a :class:`FakeClock` the 60-second
    deadline and its 0.01-second slices are consumed instantly.
    """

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
