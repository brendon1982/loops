"""Spot-checks for the shared helper modules.

The shared copies were seeded from the v2 loop's former vendored
modules; those vendored copies have since been deleted, so the
cross-package parity comparison is gone. What remains is a behavioural
spot-check of the
shared modules themselves (ladder decisions, normalisation, prompt
text, constants).
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/test_shared_helpers.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import shared.constants as shared_constants
import shared.duplicates as shared_duplicates
import shared.normalization as shared_normalization
import shared.prompts as shared_prompts


class ConstantsTests(unittest.TestCase):
    def test_constants_present(self):
        for name in ("COMPLETE_RE", "BLOCKED_RE", "DURATION_LINE_RE",
                     "DUPLICATE_WARN_AT", "DUPLICATE_BLOCK_AT",
                     "DUPLICATE_STOP_AT", "DEFAULT_PROGRESS_STEPS",
                     "DEFAULT_BASE_URL"):
            with self.subTest(name=name):
                self.assertTrue(hasattr(shared_constants, name))

    def test_promise_patterns(self):
        self.assertIsNotNone(shared_constants.COMPLETE_RE.search(
            "done <promise>COMPLETE</promise>"))
        self.assertIsNotNone(shared_constants.BLOCKED_RE.search(
            "<promise>blocked</promise>"))


class NormalizationTests(unittest.TestCase):
    def test_normalize_tool_result(self):
        samples = [
            "exit_code: 0\r\nduration: 0.01s\r\noutput:\r\nsame",
            "plain text",
            "  padded  ",
            "duration: 1.5s\nfirst\nsecond",
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertIsInstance(
                    shared_normalization.normalize_tool_result(sample), str)

    def test_normalize_tool_calls_stable_ids(self):
        result = shared_normalization.normalize_tool_calls([{}], 7)
        self.assertEqual(result[0]["id"], "call_7_0")


class DuplicatesTests(unittest.TestCase):
    def test_evaluate_call_ladder(self):
        for same_count in range(0, 6):
            for blocked_count in range(0, 4):
                state = shared_duplicates.DuplicateState(
                    last_result="r", same_count=same_count,
                    blocked_count=blocked_count)
                with self.subTest(same=same_count, blocked=blocked_count):
                    decision = shared_duplicates.evaluate_call(state)
                    self.assertIn(decision.action,
                                  (shared_duplicates.ACTION_RUN,
                                   shared_duplicates.ACTION_WARN,
                                   shared_duplicates.ACTION_BLOCK,
                                   shared_duplicates.ACTION_STOP))

    def test_evaluate_call_none_state_runs(self):
        self.assertEqual(
            shared_duplicates.evaluate_call(None).action,
            shared_duplicates.ACTION_RUN,
        )

    def test_evaluate_call_disabled_ladder_always_runs(self):
        thresholds = shared_duplicates.DuplicateThresholds(enabled=False)
        # States that would warn, block, or stop with the enabled ladder.
        for same_count in (1, 2, 3, 4, 6):
            for blocked_count in (0, 2):
                state = shared_duplicates.DuplicateState(
                    last_result="r", same_count=same_count,
                    blocked_count=blocked_count)
                with self.subTest(same=same_count, blocked=blocked_count):
                    decision = shared_duplicates.evaluate_call(
                        state, thresholds=thresholds)
                    self.assertEqual(decision.action,
                                     shared_duplicates.ACTION_RUN)
                    self.assertIsNone(decision.warning)
                    self.assertIsNone(decision.block_text)
        # None state still runs when disabled.
        self.assertEqual(
            shared_duplicates.evaluate_call(
                None, thresholds=thresholds).action,
            shared_duplicates.ACTION_RUN,
        )

    def test_evaluate_call_does_not_mutate_state(self):
        state = shared_duplicates.DuplicateState(last_result="r", same_count=2)
        shared_duplicates.evaluate_call(state)
        self.assertEqual(state.same_count, 2)
        self.assertEqual(state.blocked_count, 0)

    def test_command_key(self):
        cases = [
            ("run_command", {"command": "ls -la"}),
            ("read_file", {"path": "a.txt", "start_line": 1, "end_line": 5}),
            ("write_file", {"path": "a.txt", "content": "x"}),
        ]
        for name, arguments in cases:
            with self.subTest(name=name):
                self.assertIsNotNone(
                    shared_duplicates.command_key(name, arguments))


class PromptsTests(unittest.TestCase):
    def test_default_prompt(self):
        self.assertIn("You are Ralph", shared_prompts.DEFAULT_PROMPT)

    def test_default_prompt_carries_the_progress_discipline(self):
        # The standing rules must tell the loop to keep the
        # record under the prompt limit and to run the recovery
        # procedure when the truncation marker appears.
        prompt = shared_prompts.DEFAULT_PROMPT
        self.assertIn("Keep the progress record under the prompt limit",
                      prompt)
        self.assertIn("condense older", prompt)
        self.assertIn('mode "read"', prompt)
        self.assertIn('mode "replace"', prompt)
        self.assertIn("progress_update", prompt)

    def test_progress_message(self):
        for steps in (1, 5, 10):
            with self.subTest(steps=steps):
                self.assertIn(f"{steps} step(s)",
                              shared_prompts.progress_message(steps))

    def test_progress_message_carries_the_condense_instruction(self):
        # The end-of-iteration phase must instruct the loop to
        # condense earlier sections instead of only appending.
        message = shared_prompts.progress_message(5)
        self.assertIn("condense earlier", message)
        self.assertIn("under the prompt limit", message)

    def test_reflection_message(self):
        self.assertIn("git status",
                      shared_prompts.reflection_message("git status"))


if __name__ == "__main__":
    unittest.main()
