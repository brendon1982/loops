"""Tests for :mod:`shared.token_usage`.

Covers normalisation of a single call's usage dict, the
skip-don't-zero ``None`` convention for missing/malformed/non-numeric
usage, and the growing-prompt accumulation semantics — including the
regression case that fails under the old prompt-summing arithmetic.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly (`python shared/tests/context/test_token_usage.py`)
# as well as via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.token_usage import accumulate, call_usage


class CallUsageTests(unittest.TestCase):
    def test_full_usage_dict(self):
        usage = {
            "prompt_tokens": 2572,
            "completion_tokens": 180,
            "total_tokens": 2752,
            "prompt_tokens_details": {"cached_tokens": 0},
        }
        self.assertEqual(call_usage(usage), {"prompt": 2572, "completion": 180})

    def test_total_tokens_is_ignored(self):
        # total_tokens double-counts the prompt across calls; the helper
        # must derive from prompt/completion only.
        usage = {"prompt_tokens": 10, "completion_tokens": 5,
                 "total_tokens": 99999}
        self.assertEqual(call_usage(usage), {"prompt": 10, "completion": 5})

    def test_missing_completion_defaults_to_zero(self):
        self.assertEqual(
            call_usage({"prompt_tokens": 42}),
            {"prompt": 42, "completion": 0})

    def test_none_usage(self):
        self.assertIsNone(call_usage(None))

    def test_non_dict_usage(self):
        for bad in (42, "usage", [], (), None):
            with self.subTest(usage=bad):
                self.assertIsNone(call_usage(bad))

    def test_missing_prompt_tokens(self):
        self.assertIsNone(call_usage({"completion_tokens": 10}))

    def test_non_numeric_prompt_tokens(self):
        for bad in ("abc", None, [], {}):
            with self.subTest(usage=bad):
                self.assertIsNone(
                    call_usage({"prompt_tokens": bad,
                                "completion_tokens": 10}))

    def test_non_numeric_completion_tokens(self):
        self.assertIsNone(
            call_usage({"prompt_tokens": 10, "completion_tokens": "abc"}))


class AccumulateTests(unittest.TestCase):
    def test_first_call_initialises_accumulator(self):
        total = accumulate(None, {"prompt_tokens": 2572,
                                  "completion_tokens": 180})
        self.assertEqual(total, {"prompt_max": 2572, "completion": 180})

    def test_unusable_call_leaves_accumulator_unchanged(self):
        total = accumulate(None, None)
        self.assertIsNone(total)
        total = accumulate(None, {"prompt_tokens": 10,
                                  "completion_tokens": 5})
        self.assertEqual(accumulate(total, None), total)
        self.assertEqual(
            accumulate(total, {"completion_tokens": 5}), total)

    def test_growing_prompt_regression(self):
        """Prompt tokens are the running context: peak, never a sum.

        Regression test for the old arithmetic that summed
        prompt_tokens (or total_tokens) across calls. With a growing
        prompt, summing yields a number far larger than the real
        context; the correct total is the max prompt plus the sum of
        completions.
        """
        # Mirrors the real data from .ralph/20261211-211831-976473:
        # step 1 prompt 2,572; step 26 prompt 26,134.
        total = None
        prompts = [2572, 4100, 6800, 11200, 17500, 22000, 26134]
        completions = [180, 90, 220, 150, 300, 120, 260]
        for prompt, completion in zip(prompts, completions, strict=False):
            total = accumulate(total, {"prompt_tokens": prompt,
                                       "completion_tokens": completion})
        self.assertEqual(total["prompt_max"], 26134)  # the last/largest
        self.assertEqual(total["completion"], sum(completions))
        # The old summing arithmetic would have produced:
        summed_prompts = sum(prompts)
        self.assertGreater(summed_prompts, total["prompt_max"])
        self.assertNotEqual(total["prompt_max"], summed_prompts)

    def test_prompt_max_is_max_not_last(self):
        # A shrinking prompt (e.g. context compaction) must not lower
        # the peak.
        total = accumulate(None, {"prompt_tokens": 20000,
                                  "completion_tokens": 10})
        total = accumulate(total, {"prompt_tokens": 5000,
                                   "completion_tokens": 20})
        self.assertEqual(total, {"prompt_max": 20000, "completion": 30})

    def test_accumulator_is_not_mutated(self):
        total = accumulate(None, {"prompt_tokens": 100,
                                  "completion_tokens": 10})
        snapshot = dict(total)
        accumulate(total, {"prompt_tokens": 200, "completion_tokens": 20})
        self.assertEqual(total, snapshot)


if __name__ == "__main__":
    unittest.main()
