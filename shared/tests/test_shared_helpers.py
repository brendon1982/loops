"""Spot-checks for the shared helper modules.

The shared copies were seeded from the v2 loop's former vendored
modules; those vendored copies have since been deleted, so the
cross-package parity comparison is gone. What remains is a behavioural
spot-check of the shared modules themselves (normalisation, prompt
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
import shared.normalization as shared_normalization
import shared.prompts as shared_prompts


class ConstantsTests(unittest.TestCase):
    def test_constants_present(self):
        for name in ("COMPLETE_RE", "BLOCKED_RE", "DURATION_LINE_RE",
                     "DEFAULT_PROGRESS_STEPS", "DEFAULT_BASE_URL"):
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


if __name__ == "__main__":
    unittest.main()
