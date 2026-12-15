"""Tests for the board-tool gate helper in ``tools/core/registry_names``.

The gate answers the prompt-assembly question "does this tool set
include a board tool?" from the single authoritative name set
(``BOARD_TOOLS | FEATURE_TOOLS``), so adding a board tool to either
frozenset moves the gate without touching callers.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.core.registry_names import (
    BOARD_TOOL_NAMES,
    CODE_TOOLS,
    FEATURE_TOOLS,
    BOARD_TOOLS,
    has_board_tool,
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


if __name__ == "__main__":
    unittest.main()
