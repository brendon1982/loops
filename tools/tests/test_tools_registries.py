"""Tests for the split chat/loop tool registries."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from tools.chat_support.chat_registry import TOOLS, execute_tool
from tools.feature_board.loop_registry_v2 import TOOLS as LOOP_TOOLS
from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute_tool
from tools.support.tools_helpers import detect_test_shell

#: The twelve browser tools every host registry now exposes (chat,
#: loop). ``session_id`` is the lease identity;
#: each host maps its unit of work onto it (see the registry specs).
BROWSER_NAMES = [
    "browser_navigate", "browser_click", "browser_click_at", "browser_drag",
    "browser_scroll", "browser_resize", "browser_type", "browser_press_key",
    "browser_evaluate", "browser_screenshot", "browser_release",
    "browser_status",
]


class RegistrySplitTests(unittest.TestCase):
    """The chat and loop registries expose the same API but different sets."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def _dispatch(self, execute, name, arguments, **kwargs):
        return execute(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            **kwargs,
        )

    def test_chat_registry_exposes_core_and_board_tools(self):
        names = [spec["function"]["name"] for spec in TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file",
             "code_outline", "code_symbol_at", "code_search_def",
             "code_search_node", "code_edit_node", "code_wrap_node",
             "goal_list", "goal_read", "goal_create", "goal_update",
             "goal_delete", "goal_move", "goal_stop",
             "board_history", "goal_events", "board_stats",
             "board_query",
             "board_search", "goal_tag", "goal_link",
             "goal_comment", "goal_watch",
             "feature_create", "feature_list", "feature_read",
             "feature_update", "feature_delete", "feature_stop",
             "feature_link", "feature_watch", "chat_rename",
             "set_workspace_scope",
             "compact", "read_skill", "subagent",
             "subagent_transcript"] + BROWSER_NAMES,
        )

    def test_loop_registry_exposes_core_tools(self):
        """The v2 loop registry is the core tools, the six code_*
        tools, and the loop-only progress_update/compact tools, plus
        ``read_skill`` (the loop consumer resolves skills against the
        loop's workspace)."""
        names = [spec["function"]["name"] for spec in LOOP_TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file",
             "code_outline", "code_symbol_at", "code_search_def",
             "code_search_node", "code_edit_node", "code_wrap_node",
             "progress_update", "compact", "read_skill"] + BROWSER_NAMES,
        )

    def test_registries_do_not_share_the_tools_list_object(self):
        self.assertIsNot(TOOLS, LOOP_TOOLS)

    def test_board_tool_not_visible_in_loop_registry(self):
        """A tool registered in the chat registry is not visible in the loop."""
        from tools.core import BOARD_TOOLS

        for name in sorted(BOARD_TOOLS):
            loop_outcome = self._dispatch(loop_execute_tool, name, {})
            self.assertIn("error: unknown tool", loop_outcome.result)
            self.assertEqual(loop_outcome.metadata["tool"], name)

    def test_board_tool_dispatch_works_in_chat_registry(self):
        """The chat registry routes board names to the board branch."""
        outcome = self._dispatch(
            execute_tool, "goal_list", {},
            board_path=str(self.workspace / "custom" / "board.db"),
        )
        self.assertIn("backlog (0):", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "goal_list")

    def test_core_tools_dispatch_in_both_registries(self):
        for execute in (execute_tool, loop_execute_tool):
            outcome = self._dispatch(execute, "run_command", {"command": "echo hi"})
            self.assertEqual(outcome.exit_code, 0)
            self.assertIn("hi", outcome.result)

    def test_board_path_plumbing_in_both_registries(self):
        """``board_path`` is accepted by both registries' execute_tool."""
        for execute in (execute_tool, loop_execute_tool):
            outcome = self._dispatch(
                execute, "read_file", {"path": "missing.txt"},
                board_path=str(self.workspace / "board.db"),
            )
            self.assertIn("error", outcome.result)


class ToolGatingTests(unittest.TestCase):
    """``tools_for(capabilities)`` gates the ``read_image`` slot."""

    def test_module_level_tools_are_conservative(self):
        """The import-time ``TOOLS`` (both registries) never includes
        the capability-gated ``read_image`` spec."""
        from tools.chat_support.chat_registry import TOOLS as CHAT_TOOLS
        from tools.feature_board.loop_registry_v2 import TOOLS as LOOP_V2_TOOLS

        for tools in (CHAT_TOOLS, LOOP_V2_TOOLS, TOOLS, LOOP_TOOLS):
            names = {spec["function"]["name"] for spec in tools}
            self.assertNotIn("read_image", names)

    def test_chat_tools_for_anthropic_includes_read_image(self):
        from ralphman.shared.provider_capabilities import capabilities_for
        from tools.chat_support.chat_registry import tools_for

        names = {spec["function"]["name"]
                 for spec in tools_for(capabilities_for("anthropic"))}
        self.assertIn("read_image", names)
        # The gated list is the conservative list plus the slot.
        self.assertEqual(len(names), len({s["function"]["name"]
                                          for s in TOOLS}) + 1)

    def test_openai_responses_offers_read_image_in_both_registries(self):
        """The openai-responses provider accepts tool-result images, so
        both the chat and v2-loop registries offer the ``read_image``
        slot for it."""
        from ralphman.shared.provider_capabilities import capabilities_for
        from tools.chat_support.chat_registry import tools_for as chat_tools_for
        from tools.feature_board.loop_registry_v2 import tools_for as loop_tools_for

        caps = capabilities_for("openai-responses")
        chat_names = {spec["function"]["name"] for spec in chat_tools_for(caps)}
        loop_names = {spec["function"]["name"]
                      for spec in loop_tools_for(caps)}
        self.assertIn("read_image", chat_names)
        self.assertIn("read_image", loop_names)

    def test_chat_tools_for_openai_compatible_excludes_read_image(self):
        from ralphman.shared.provider_capabilities import capabilities_for
        from tools.chat_support.chat_registry import tools_for

        gated = tools_for(capabilities_for("openai-compatible"))
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in gated})

    def test_v2_loop_tools_for_gates_read_image(self):
        from ralphman.shared.provider_capabilities import (
            CONSERVATIVE_CAPABILITIES,
            ProviderCapabilities,
        )
        from tools.feature_board.loop_registry_v2 import tools_for

        capable = {spec["function"]["name"]
                   for spec in tools_for(
                       ProviderCapabilities(tool_result_images=True))}
        self.assertIn("read_image", capable)
        self.assertIn("progress_update", capable)

        conservative = {spec["function"]["name"]
                        for spec in tools_for(CONSERVATIVE_CAPABILITIES)}
        self.assertNotIn("read_image", conservative)

    def test_gated_lists_do_not_mutate_the_module_level_list(self):
        """``tools_for`` returns a fresh list; ``TOOLS`` stays intact."""
        from ralphman.shared.provider_capabilities import capabilities_for
        from tools.chat_support.chat_registry import TOOLS as CHAT_TOOLS
        from tools.chat_support.chat_registry import tools_for
        from tools.feature_board.loop_registry_v2 import TOOLS as LOOP_V2_TOOLS
        from tools.feature_board.loop_registry_v2 import tools_for as v2_tools_for

        gated_chat = tools_for(capabilities_for("anthropic"))
        gated_loop = v2_tools_for(capabilities_for("anthropic"))
        self.assertIsNot(gated_chat, CHAT_TOOLS)
        self.assertIsNot(gated_loop, LOOP_V2_TOOLS)
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in CHAT_TOOLS})
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in LOOP_V2_TOOLS})

    def test_v2_tools_for_returns_a_new_list_each_call(self):
        from ralphman.shared.provider_capabilities import capabilities_for
        from tools.feature_board.loop_registry_v2 import tools_for

        first = tools_for(capabilities_for("anthropic"))
        second = tools_for(capabilities_for("anthropic"))
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
