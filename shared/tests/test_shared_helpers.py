"""Spot-check that the shared helper modules behave identically to their
``ralph2/`` counterparts (the shared copies were seeded from them).

Each public function is exercised on the same inputs in both packages and
the results compared, so a divergence in behaviour fails here.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_shared_helpers.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

import ralph2.constants as r2_constants
import ralph2.duplicates as r2_duplicates
import ralph2.normalization as r2_normalization
import ralph2.prompts as r2_prompts
import shared.constants as shared_constants
import shared.duplicates as shared_duplicates
import shared.normalization as shared_normalization
import shared.prompts as shared_prompts


class ConstantsTests(unittest.TestCase):
    def test_constants_match(self):
        for name in ("COMPLETE_RE", "BLOCKED_RE", "DURATION_LINE_RE",
                     "DUPLICATE_WARN_AT", "DUPLICATE_BLOCK_AT",
                     "DUPLICATE_STOP_AT", "DEFAULT_PROGRESS_STEPS",
                     "DEFAULT_BASE_URL"):
            with self.subTest(name=name):
                self.assertEqual(
                    getattr(shared_constants, name),
                    getattr(r2_constants, name),
                )

    def test_promise_patterns(self):
        self.assertIsNotNone(shared_constants.COMPLETE_RE.search(
            "done <promise>COMPLETE</promise>"))
        self.assertIsNotNone(shared_constants.BLOCKED_RE.search(
            "<promise>blocked</promise>"))


class NormalizationTests(unittest.TestCase):
    def test_normalize_tool_result_matches(self):
        samples = [
            "exit_code: 0\r\nduration: 0.01s\r\noutput:\r\nsame",
            "plain text",
            "  padded  ",
            "duration: 1.5s\nfirst\nsecond",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(
                    shared_normalization.normalize_tool_result(sample),
                    r2_normalization.normalize_tool_result(sample),
                )

    def test_normalize_tool_calls_matches(self):
        calls = [
            {"id": "call_1",
             "function": {"name": "run_command",
                          "arguments": '{"command": "ls"}'}},
            {"function": {"name": "write_file",
                          "arguments": {"path": "a.txt"}}},
            {},
        ]
        self.assertEqual(
            shared_normalization.normalize_tool_calls(calls, 3),
            r2_normalization.normalize_tool_calls(calls, 3),
        )

    def test_normalize_tool_calls_stable_ids(self):
        result = shared_normalization.normalize_tool_calls([{}], 7)
        self.assertEqual(result[0]["id"], "call_7_0")


class DuplicatesTests(unittest.TestCase):
    def test_evaluate_call_matches_across_ladder(self):
        for same_count in range(0, 6):
            for blocked_count in range(0, 4):
                state = shared_duplicates.DuplicateState(
                    last_result="r", same_count=same_count,
                    blocked_count=blocked_count)
                with self.subTest(same=same_count, blocked=blocked_count):
                    mine = shared_duplicates.evaluate_call(state)
                    theirs = r2_duplicates.evaluate_call(
                        r2_duplicates.DuplicateState(
                            last_result="r", same_count=same_count,
                            blocked_count=blocked_count))
                    # Compare field-by-field: the dataclasses come from
                    # different modules, so ``==`` is always False.
                    self.assertEqual(
                        (mine.action, mine.count, mine.warning, mine.block_text),
                        (theirs.action, theirs.count, theirs.warning,
                         theirs.block_text),
                    )

    def test_evaluate_call_none_state_runs(self):
        self.assertEqual(
            shared_duplicates.evaluate_call(None).action,
            shared_duplicates.ACTION_RUN,
        )

    def test_evaluate_call_does_not_mutate_state(self):
        state = shared_duplicates.DuplicateState(last_result="r", same_count=2)
        shared_duplicates.evaluate_call(state)
        self.assertEqual(state.same_count, 2)
        self.assertEqual(state.blocked_count, 0)

    def test_command_key_matches(self):
        cases = [
            ("run_command", {"command": "ls -la"}),
            ("read_file", {"path": "a.txt", "start_line": 1, "end_line": 5}),
            ("write_file", {"path": "a.txt", "content": "x"}),
        ]
        for name, arguments in cases:
            with self.subTest(name=name):
                self.assertEqual(
                    shared_duplicates.command_key(name, arguments),
                    r2_duplicates.command_key(name, arguments),
                )


class PromptsTests(unittest.TestCase):
    def test_default_prompt_matches(self):
        self.assertEqual(shared_prompts.DEFAULT_PROMPT,
                         r2_prompts.DEFAULT_PROMPT)

    def test_progress_message_matches(self):
        for steps in (1, 5, 10):
            with self.subTest(steps=steps):
                self.assertEqual(
                    shared_prompts.progress_message(steps),
                    r2_prompts.progress_message(steps),
                )

    def test_reflection_message_matches(self):
        self.assertEqual(
            shared_prompts.reflection_message("git status"),
            r2_prompts.reflection_message("git status"),
        )


if __name__ == "__main__":
    unittest.main()
