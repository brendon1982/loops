"""Membership and gating tests for the subagent tool registry.

The subagent registry composes the core/code/browser tools, the
read-only board subset, the board insight/query/search read tools,
the subagent's own ``subagent_report``, and ``read_skill`` (the
subagent consumer resolves only skills the user explicitly enabled) —
and nothing else. These tests
pin the membership in both directions: the exact intended list, and
the ABSENCE of every board write tool, watch tool, the ``subagent``
spawn tool itself, ``progress_update``, ``compact``, and the chat-only
tools (including ``subagent_transcript`` — the parent that spawned a
run reads its transcript, not sibling runs).
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401,E402

from tools.chat_support.subagent_registry import TOOLS, execute_tool, tool_metadata
from tools.chat_support.subagent_registry import tools_for

#: The twelve browser tools every host registry exposes.
BROWSER_NAMES = [
    "browser_navigate", "browser_click", "browser_click_at", "browser_drag",
    "browser_scroll", "browser_resize", "browser_type", "browser_press_key",
    "browser_evaluate", "browser_screenshot", "browser_release",
    "browser_status",
]

#: The exact membership contract, in composition order.
EXPECTED_NAMES = (
    ["run_command", "read_file", "write_file", "edit_file",
     "search_file",
     "code_outline", "code_symbol_at", "code_search_def",
     "code_search_node", "code_edit_node", "code_wrap_node"]
    + BROWSER_NAMES
    + ["goal_list", "goal_read",
       "board_history", "goal_events", "board_stats",
       "board_query", "board_search",
       "subagent_report",
       "read_skill"]
)

#: Every board write tool, watch tool, spawn tool, and chat-only tool
#: the subagent must NOT see in its visible list.
FORBIDDEN_NAMES = [
    # board goal writes
    "goal_create", "goal_update", "goal_delete", "goal_move",
    "goal_stop", "goal_tag", "goal_link", "goal_comment",
    # board feature writes
    "feature_create", "feature_list", "feature_read", "feature_update",
    "feature_delete", "feature_stop", "feature_link", "feature_watch",
    # watch tools
    "goal_watch",
    # the parent-facing spawn tool (comes with the wiring)
    "subagent",
    # loop-only tools
    "progress_update",
    # compaction is the runner's strategy choice
    "compact",
    # chat-only tools (the transcript reader belongs to the parent
    # that spawned a run, not to sibling runs)
    "chat_rename", "set_workspace_scope",
    "subagent_transcript",
]

#: Board write/watch tool names that are routable through the shared
#: factory's board-tool gate but must never appear in the visible list.
ROUTABLE_BUT_UNOFFERED = [
    "goal_create", "goal_update", "goal_delete", "goal_move",
    "goal_stop", "goal_tag", "goal_link", "goal_comment",
    "goal_watch",
]


class SubagentMembershipTests(unittest.TestCase):
    """The subagent list contains exactly the intended specs."""

    def setUp(self):
        self.names = [spec["function"]["name"] for spec in TOOLS]

    def test_exact_membership(self):
        self.assertEqual(self.names, EXPECTED_NAMES)

    def test_read_only_board_subset(self):
        """Only the listing and reading goal tools are present."""
        for name in ("goal_list", "goal_read"):
            self.assertIn(name, self.names)

    def test_board_write_tools_absent(self):
        for name in FORBIDDEN_NAMES:
            with self.subTest(tool=name):
                self.assertNotIn(name, self.names)

    def test_no_duplicate_names(self):
        self.assertEqual(len(self.names), len(set(self.names)))


class SubagentGatingTests(unittest.TestCase):
    """``tools_for(capabilities)`` gates the ``read_image`` slot."""

    def test_module_level_tools_are_conservative(self):
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in TOOLS})

    def test_capable_provider_includes_read_image(self):
        from ralphman.shared.provider_capabilities import capabilities_for

        gated = tools_for(capabilities_for("anthropic"))
        names = {spec["function"]["name"] for spec in gated}
        self.assertIn("read_image", names)
        self.assertEqual(len(names), len(EXPECTED_NAMES) + 1)
        # The gated list is the conservative list plus the slot only.
        self.assertEqual(names - set(EXPECTED_NAMES), {"read_image"})

    def test_conservative_capabilities_exclude_read_image(self):
        from ralphman.shared.provider_capabilities import (
            CONSERVATIVE_CAPABILITIES,
        )

        conservative = {spec["function"]["name"]
                        for spec in tools_for(CONSERVATIVE_CAPABILITIES)}
        self.assertNotIn("read_image", conservative)

    def test_tools_for_returns_a_new_list_each_call(self):
        from ralphman.shared.provider_capabilities import capabilities_for

        first = tools_for(capabilities_for("anthropic"))
        second = tools_for(capabilities_for("anthropic"))
        self.assertIsNot(first, second)
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in TOOLS})


class SubagentDispatchIsolationTests(unittest.TestCase):
    """The pair dispatches here and nowhere else."""

    def _dispatch(self, execute, name, arguments, **kwargs):
        return execute(
            name, arguments,
            workspace=Path("."), shell=["echo"], shell_kind="sh",
            timeout=30, max_output=8000, **kwargs)

    def test_subagent_report_unknown_in_other_registries(self):
        from tools.chat_support.chat_registry import execute_tool as chat_execute
        from tools.feature_board.loop_registry_v2 import (
            execute_tool as loop_execute_tool)

        for execute in (chat_execute, loop_execute_tool):
            with self.subTest(tool="subagent_report"):
                outcome = self._dispatch(execute, "subagent_report", {})
                self.assertIn("error: unknown tool", outcome.result)

    def test_transcript_is_chat_only(self):
        """The transcript reader belongs to the chat registry (the
        parent that spawned a run — or a human — reads it); the loop
        registry must not offer it."""
        from tools.chat_support.chat_registry import execute_tool as chat_execute
        from tools.feature_board.loop_registry_v2 import (
            execute_tool as loop_execute_tool)

        for name in ("subagent", "subagent_transcript"):
            with self.subTest(tool=name):
                outcome = self._dispatch(chat_execute, name, {})
                self.assertNotIn("error: unknown tool", outcome.result)
        outcome = self._dispatch(loop_execute_tool,
                                 "subagent_transcript", {})
        self.assertIn("error: unknown tool", outcome.result)

    def test_unoffered_board_writes_not_in_visible_list(self):
        """The routable gate lets board names reach the shared
        dispatch, but the visible list — what the model is offered —
        must not contain any board write tool."""
        visible = {spec["function"]["name"] for spec in TOOLS}
        for name in ROUTABLE_BUT_UNOFFERED:
            with self.subTest(tool=name):
                self.assertNotIn(name, visible)

    def test_spawn_tool_is_not_routable_here(self):
        """The spawn tool requires a chat context no other registry
        offers: a ``subagent`` call through the subagent registry's
        dispatch must stay unknown, never reach the spawn branch.

        The registry passes ``board_tools=True`` for the read-only
        board names, but the spawn name joins the routable set only
        for a registry carrying a chat-marker name (the chat
        registry); this pins the exclusion at the dispatch gate,
        where a visible-list check cannot see it."""
        outcome = self._dispatch(execute_tool, "subagent",
                                 {"brief": "spawn me"})
        self.assertIn("error: unknown tool", outcome.result)
        # The chat registry is the deliberate counterexample: there
        # the name IS routable (the batch executor's park decision
        # keys on it).
        from tools.chat_support.chat_registry import execute_tool as chat_execute
        outcome = self._dispatch(chat_execute, "subagent",
                                 {"brief": "spawn me"})
        self.assertNotIn("error: unknown tool", outcome.result)

    def test_metadata_labels_name_the_target(self):
        self.assertEqual(
            tool_metadata("subagent_report",
                          {"summary": "did it",
                           "status": "complete"})["label"],
            "subagent_report (status=complete)")
        from tools.chat_support.chat_registry import tool_metadata as chat_metadata
        self.assertEqual(
            chat_metadata("subagent_transcript",
                          {"run_id": "run-7"})["label"],
            "subagent_transcript run-7")


if __name__ == "__main__":
    unittest.main()
