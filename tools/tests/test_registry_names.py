"""Tests for the prompt-gate helpers in ``tools/core/registry_names``.

The gates answer prompt-assembly questions ("does this tool set
include a board tool?", "does it include the subagent tool?") from
the single authoritative name sets (``BOARD_TOOLS | FEATURE_TOOLS``,
``SUBAGENT_TOOLS``), so adding a tool to either set moves the gate
without touching callers.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from tools.core.registry_names import (
    BOARD_TOOL_NAMES,
    CODE_TOOLS,
    FEATURE_TOOLS,
    BOARD_TOOLS,
    SUBAGENT_TOOLS,
    has_board_tool,
    has_subagent_tool,
)


def _spec(name):
    """A minimal OpenAI-style tool spec with the given name."""
    return {"type": "function", "function": {"name": name,
                                             "parameters": {}}}


class HasBoardToolTests(unittest.TestCase):
    """``has_board_tool`` decides membership from ``BOARD_TOOL_NAMES``."""

    def test_board_goal_tool_passes(self):
        name = sorted(BOARD_TOOLS)[0]
        self.assertTrue(has_board_tool([_spec(name)]))

    def test_feature_tool_passes(self):
        name = sorted(FEATURE_TOOLS)[0]
        self.assertTrue(has_board_tool([_spec(name)]))

    def test_core_and_code_tools_fail(self):
        core = ["run_command", "read_file", "write_file", "edit_file",
                "search_file"]
        specs = [_spec(n) for n in core] + [_spec(n) for n in CODE_TOOLS]
        self.assertFalse(has_board_tool(specs))

    def test_empty_list_fails(self):
        self.assertFalse(has_board_tool([]))

    def test_none_fails(self):
        self.assertFalse(has_board_tool(None))

    def test_mixed_list_with_board_tool_passes(self):
        specs = [_spec("run_command"), _spec("board_query"),
                 _spec("code_outline")]
        self.assertTrue(has_board_tool(specs))

    def test_plain_string_specs_supported(self):
        self.assertTrue(has_board_tool(["run_command", "goal_read"]))
        self.assertFalse(has_board_tool(["run_command", "code_outline"]))

    def test_malformed_dict_spec_fails_not_raises(self):
        self.assertFalse(has_board_tool([{}, {"function": None},
                                         {"function": {"name": "x"}}]))

    def test_gate_tracks_registry_name_sets(self):
        """The gate's source is the union itself: any name in either
        frozenset is inside the gate, and no name outside it is."""
        self.assertEqual(BOARD_TOOL_NAMES, BOARD_TOOLS | FEATURE_TOOLS)
        for name in BOARD_TOOL_NAMES:
            self.assertTrue(has_board_tool([_spec(name)]), name)


class HasSubagentToolTests(unittest.TestCase):
    """``has_subagent_tool`` decides membership from ``SUBAGENT_TOOLS``."""

    def test_subagent_tool_passes(self):
        self.assertTrue(has_subagent_tool([_spec("subagent")]))

    def test_board_only_set_fails(self):
        specs = [_spec(name) for name in
                 sorted(BOARD_TOOLS) + sorted(FEATURE_TOOLS)]
        self.assertFalse(has_subagent_tool(specs))

    def test_core_tools_fail(self):
        specs = [_spec(n) for n in ("run_command", "read_file",
                                    "write_file")]
        self.assertFalse(has_subagent_tool(specs))

    def test_empty_list_fails(self):
        self.assertFalse(has_subagent_tool([]))

    def test_none_fails(self):
        self.assertFalse(has_subagent_tool(None))

    def test_mixed_list_with_subagent_passes(self):
        specs = [_spec("run_command"), _spec("subagent"),
                 _spec("code_outline")]
        self.assertTrue(has_subagent_tool(specs))

    def test_plain_string_specs_supported(self):
        self.assertTrue(has_subagent_tool(["run_command", "subagent"]))
        self.assertFalse(has_subagent_tool(["run_command", "goal_read"]))

    def test_malformed_dict_spec_fails_not_raises(self):
        self.assertFalse(has_subagent_tool([{}, {"function": None},
                                            {"function": {"name": "x"}}]))

    def test_gate_tracks_subagent_name_set(self):
        """The gate's source is the set itself: every name in it is
        inside the gate, and no name outside it is."""
        for name in SUBAGENT_TOOLS:
            self.assertTrue(has_subagent_tool([_spec(name)]), name)
        self.assertFalse(has_subagent_tool([_spec("board_query")]))


if __name__ == "__main__":
    unittest.main()
