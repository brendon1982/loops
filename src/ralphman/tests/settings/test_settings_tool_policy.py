#!/usr/bin/env python3
"""Validation tests for the ``toolPolicy`` settings block.

The block is the settings surface of the composable tool-policy
chain (docs/tool-policy.md): the cross-tool result ceiling with its
per-tool override map, and the progress-read cap. Every rule pinned
here mirrors ``ralphman/settings/validation.py``
(``_clean_tool_policy`` and the ``_clean_ceiling*`` helpers).

Run with:  python -m unittest ralphman.tests.settings.test_settings_tool_policy -v
"""

import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import ralphman.settings as loop_settings
settings = loop_settings  # noqa: F811  # noqa


class ToolPolicyValidationTest(unittest.TestCase):
    # -- block shape ----------------------------------------------------

    def test_tool_policy_defaults_round_trip(self):
        # An unconfigured file keeps the block's defaults: the
        # cross-tool ceiling and the progress-read cap, with an empty
        # per-tool override map.
        result = loop_settings.validate_settings({"maxSteps": 5})
        self.assertEqual(result["toolPolicy"], {
            "resultCeiling": {"chars": 32000, "tools": {}},
            "progressRead": {"chars": 102400},
        })

    def test_tool_policy_null_block_falls_back_to_defaults(self):
        result = loop_settings.validate_settings({"toolPolicy": None})
        self.assertEqual(result["toolPolicy"],
                         loop_settings.default_settings()["toolPolicy"])

    def test_tool_policy_rejects_non_dict_block(self):
        for bad in ("nope", 5, True, []):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings({"toolPolicy": bad})
            self.assertIn("toolPolicy must be an object", str(ctx.exception))

    def test_tool_policy_ignores_unknown_member_keys(self):
        # The same tolerance the rest of the validator follows: an
        # unknown key inside the block is ignored, not rejected; the
        # known members keep their defaults when absent.
        result = loop_settings.validate_settings(
            {"toolPolicy": {"futureMember": {"chars": 1}}})
        self.assertEqual(result["toolPolicy"], {
            "resultCeiling": {"chars": None, "tools": {}},
            "progressRead": {"chars": None},
        })

    # -- resultCeiling member --------------------------------------------

    def test_tool_policy_ceiling_chars_rules(self):
        ok = loop_settings.validate_settings({"toolPolicy": {
            "resultCeiling": {"chars": 50000}}})
        self.assertEqual(
            ok["toolPolicy"]["resultCeiling"]["chars"], 50000)
        # An explicit null disables the member.
        ok = loop_settings.validate_settings({"toolPolicy": {
            "resultCeiling": {"chars": None}}})
        self.assertIsNone(
            ok["toolPolicy"]["resultCeiling"]["chars"])
        for bad in ("50000", True, 1.5, 999):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings({"toolPolicy": {
                    "resultCeiling": {"chars": bad}}})
            self.assertIn("toolPolicy.resultCeiling.chars",
                          str(ctx.exception))

    def test_tool_policy_result_ceiling_must_be_object_or_null(self):
        for bad in ("nope", 5):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings({"toolPolicy": {
                    "resultCeiling": bad}})
            self.assertIn("toolPolicy.resultCeiling must be an object",
                          str(ctx.exception))

    def test_tool_policy_ceiling_tools_rules(self):
        ok = loop_settings.validate_settings({"toolPolicy": {
            "resultCeiling": {"tools": {
                "run_command": 200000, "goal_events": None}}}})
        self.assertEqual(
            ok["toolPolicy"]["resultCeiling"]["tools"],
            {"run_command": 200000, "goal_events": None})
        # Booleans and non-integers are rejected; so are values under
        # the 1000 floor.
        for bad in (True, "2000", 1.5, 999):
            with self.assertRaises(ValueError):
                loop_settings.validate_settings({"toolPolicy": {
                    "resultCeiling": {"tools": {"run_command": bad}}}})
        with self.assertRaises(ValueError) as ctx:
            loop_settings.validate_settings({"toolPolicy": {
                "resultCeiling": {"tools": "nope"}}})
        self.assertIn("toolPolicy.resultCeiling.tools must be an object",
                      str(ctx.exception))

    # -- progressRead member ----------------------------------------------

    def test_tool_policy_progress_read_chars_rules(self):
        ok = loop_settings.validate_settings({"toolPolicy": {
            "progressRead": {"chars": 90000}}})
        self.assertEqual(ok["toolPolicy"]["progressRead"]["chars"], 90000)
        ok = loop_settings.validate_settings({"toolPolicy": {
            "progressRead": {"chars": None}}})
        self.assertIsNone(ok["toolPolicy"]["progressRead"]["chars"])
        for bad in ("90000", True, 1.5, 999):
            with self.assertRaises(ValueError) as ctx:
                loop_settings.validate_settings({"toolPolicy": {
                    "progressRead": {"chars": bad}}})
            self.assertIn("toolPolicy.progressRead.chars",
                          str(ctx.exception))
        with self.assertRaises(ValueError):
            loop_settings.validate_settings({"toolPolicy": {
                "progressRead": "nope"}})


if __name__ == "__main__":
    unittest.main()
