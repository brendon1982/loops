"""Tests for the split chat/loop/review tool registries."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.chat_registry import TOOLS, execute_tool
from tools.loop_registry_v2 import TOOLS as LOOP_TOOLS
from tools.loop_registry_v2 import execute_tool as loop_execute_tool
from tools.review_registry import TOOLS as REVIEW_TOOLS
from tools.review_registry import execute_tool as review_execute_tool
from tools.tools_helpers import detect_test_shell

#: The eight browser tools every host registry now exposes (chat,
#: loop, review, consolidation). ``session_id`` is the lease identity;
#: each host maps its unit of work onto it (see the registry specs).
BROWSER_NAMES = [
    "browser_navigate", "browser_click", "browser_type",
    "browser_press_key", "browser_evaluate", "browser_screenshot",
    "browser_release", "browser_status",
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
             "feature_pipeline",
             "pipeline_events", "feature_rerun_pipeline",
             "feature_watch", "chat_rename",
             "compact"] + BROWSER_NAMES,
        )

    def test_loop_registry_exposes_core_tools(self):
        """The v2 loop registry is the core tools, the six code_*
        tools, and the loop-only progress_update/compact tools."""
        names = [spec["function"]["name"] for spec in LOOP_TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "write_file", "edit_file",
             "search_file",
             "code_outline", "code_symbol_at", "code_search_def",
             "code_search_node", "code_edit_node", "code_wrap_node",
             "progress_update", "compact"] + BROWSER_NAMES,
        )

    def test_review_registry_exposes_readonly_tools_plus_browser(self):
        """The review registry is the read-only tools plus
        progress_update, the in-memory compact tool, and the eight
        browser tools (the review agent may view the system through
        the browser): no board tools, no write_file/edit_file, and
        only the four read-only code tools (no code_edit_node/
        code_wrap_node)."""
        names = [spec["function"]["name"] for spec in REVIEW_TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "search_file",
             "code_outline", "code_symbol_at", "code_search_def",
             "code_search_node", "progress_update", "compact"
             ] + BROWSER_NAMES,
        )

    def test_consolidation_registry_extends_the_review_tools(self):
        """The consolidation registry is the review registry's tool set
        plus ``propose_goal`` — it inherits the read-only change."""
        from tools.consolidation_registry import TOOLS as CONSOLIDATION_TOOLS

        names = [spec["function"]["name"] for spec in CONSOLIDATION_TOOLS]
        self.assertEqual(
            names,
            ["run_command", "read_file", "search_file",
             "code_outline", "code_symbol_at", "code_search_def",
             "code_search_node", "progress_update", "compact"
             ] + BROWSER_NAMES + ["propose_goal"],
        )

    def test_write_tools_not_visible_in_review_registry(self):
        """write_file, edit_file, and the write code tools are unknown
        in the review registry even though the dispatch branches exist."""
        for name in ("write_file", "edit_file",
                     "code_edit_node", "code_wrap_node"):
            outcome = self._dispatch(review_execute_tool, name, {})
            self.assertIn("error: unknown tool", outcome.result)
            self.assertEqual(outcome.metadata["tool"], name)

    def test_readonly_code_tools_dispatch_in_review_registry(self):
        """Each read-only code tool executes through the review
        registry's execute_tool."""
        (self.workspace / "sample.py").write_text(
            "class SchedulerService:\n"
            "    def run(self):\n"
            "        return 1\n"
            "\n"
            "\n"
            "def helper():\n"
            "    return 2\n",
            encoding="utf-8",
        )
        outcome = self._dispatch(
            review_execute_tool, "code_outline", {"path": "sample.py"})
        self.assertIn("SchedulerService", outcome.result)
        self.assertIn("helper", outcome.result)

        outcome = self._dispatch(
            review_execute_tool, "code_symbol_at",
            {"path": "sample.py", "line": 7})
        self.assertIn("helper", outcome.result)

        outcome = self._dispatch(
            review_execute_tool, "code_search_def", {"name": "helper"})
        self.assertIn("sample.py", outcome.result)

        outcome = self._dispatch(
            review_execute_tool, "code_search_node",
            {"kind": "bare_except"})
        self.assertIsInstance(outcome.result, str)
        self.assertEqual(outcome.metadata["tool"], "code_search_node")

    def test_review_registry_does_not_share_the_tools_list_object(self):
        self.assertIsNot(TOOLS, REVIEW_TOOLS)
        self.assertIsNot(LOOP_TOOLS, REVIEW_TOOLS)

    def test_board_tools_not_visible_in_review_registry(self):
        """Board tools are unknown in the review registry even though
        the dispatch branches exist (progress_update IS registered —
        the reviewer's write path to the per-feature progress record)."""
        from tools.core import BOARD_TOOLS

        for name in sorted(BOARD_TOOLS):
            outcome = self._dispatch(review_execute_tool, name, {})
            self.assertIn("error: unknown tool", outcome.result)
            self.assertEqual(outcome.metadata["tool"], name)

    def test_core_tools_dispatch_in_review_registry(self):
        outcome = self._dispatch(
            review_execute_tool, "run_command", {"command": "echo hi"})
        self.assertEqual(outcome.exit_code, 0)
        self.assertIn("hi", outcome.result)

    def test_progress_update_dispatches_in_review_registry_with_store(self):
        """With a wired progress store the review registry's
        ``progress_update`` executes against it (the same wiring the
        v2 loop registry uses); without one it reports the not-wired
        error."""
        from ralphman.loop.progress_store import ProgressStore

        db_path = str(self.workspace / "progress.db")
        store = ProgressStore(db_path, journal_mode="OFF")
        outcome = self._dispatch(
            review_execute_tool, "progress_update",
            {"content": "## Round 1\n\nreviewer note"},
            progress_read=store.read, progress_write=store.replace)
        self.assertIn("progress appended", outcome.result)
        self.assertIn("reviewer note", store.read())

        outcome = self._dispatch(
            review_execute_tool, "progress_update", {"content": "x"})
        self.assertIn("not available", outcome.result)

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
        from tools.chat_registry import TOOLS as CHAT_TOOLS
        from tools.loop_registry_v2 import TOOLS as LOOP_V2_TOOLS

        for tools in (CHAT_TOOLS, LOOP_V2_TOOLS, TOOLS, LOOP_TOOLS):
            names = {spec["function"]["name"] for spec in tools}
            self.assertNotIn("read_image", names)

    def test_chat_tools_for_anthropic_includes_read_image(self):
        from shared.provider_capabilities import capabilities_for
        from tools.chat_registry import tools_for

        names = {spec["function"]["name"]
                 for spec in tools_for(capabilities_for("anthropic"))}
        self.assertIn("read_image", names)
        # The gated list is the conservative list plus the slot.
        self.assertEqual(len(names), len({s["function"]["name"]
                                          for s in TOOLS}) + 1)

    def test_chat_tools_for_openai_compatible_excludes_read_image(self):
        from shared.provider_capabilities import capabilities_for
        from tools.chat_registry import tools_for

        gated = tools_for(capabilities_for("openai-compatible"))
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in gated})

    def test_v2_loop_tools_for_gates_read_image(self):
        from shared.provider_capabilities import (
            CONSERVATIVE_CAPABILITIES,
            ProviderCapabilities,
        )
        from tools.loop_registry_v2 import tools_for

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
        from shared.provider_capabilities import capabilities_for
        from tools.chat_registry import TOOLS as CHAT_TOOLS
        from tools.chat_registry import tools_for
        from tools.loop_registry_v2 import TOOLS as LOOP_V2_TOOLS
        from tools.loop_registry_v2 import tools_for as v2_tools_for

        gated_chat = tools_for(capabilities_for("anthropic"))
        gated_loop = v2_tools_for(capabilities_for("anthropic"))
        self.assertIsNot(gated_chat, CHAT_TOOLS)
        self.assertIsNot(gated_loop, LOOP_V2_TOOLS)
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in CHAT_TOOLS})
        self.assertNotIn("read_image",
                         {spec["function"]["name"] for spec in LOOP_V2_TOOLS})

    def test_v2_tools_for_returns_a_new_list_each_call(self):
        from shared.provider_capabilities import capabilities_for
        from tools.loop_registry_v2 import tools_for

        first = tools_for(capabilities_for("anthropic"))
        second = tools_for(capabilities_for("anthropic"))
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
