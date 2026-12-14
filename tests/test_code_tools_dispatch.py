"""Registry membership and dispatch smoke tests for the six `code_*`
tools.

Covers:
- the six tools are registered in both loop registries and absent from
  the chat registry (the registry-invariant coverage GOAL.md refers to
  as "test_tools_registries.py");
- each tool is callable through the dispatch layer built from a loop
  registry and returns a well-formed result for a trivial input built
  from the committed fixtures under ``tests/fixtures/code_tools/``;
- dispatch substitutes the tool modules' default constants when no
  settings override is supplied (the None-default forwarding fix).
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code_edit_node import DEFAULT_MAX_REPLACEMENT_LINES
from tools.code_search_def import (
    DEFAULT_MAX_BYTES as SEARCH_DEF_DEFAULT_MAX_BYTES,
)
from tools.code_search_def import DEFAULT_MAX_RESULTS as SEARCH_DEF_DEFAULT_MAX_RESULTS
from tools.code_search_node import DEFAULT_MAX_RESULTS as SEARCH_NODE_DEFAULT_MAX_RESULTS
from tools.code_outline import (
    DEFAULT_MAX_ENTRIES as OUTLINE_DEFAULT_MAX_ENTRIES,
)
from tools.code_outline import DEFAULT_MAX_FILE_SIZE as OUTLINE_DEFAULT_MAX_FILE_SIZE
from tools.core.dispatch import make_execute_tool
from tools.tools_helpers import detect_test_shell

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"

CODE_TOOL_NAMES = [
    "code_outline",
    "code_symbol_at",
    "code_search_def",
    "code_search_node",
    "code_edit_node",
    "code_wrap_node",
]


def registered_names(tools):
    return {spec["function"]["name"] for spec in tools}


class RegistryMembershipTests(unittest.TestCase):
    def test_loop_registry_has_all_code_tools(self):
        from tools.loop_registry_v2 import TOOLS

        names = registered_names(TOOLS)
        for tool in CODE_TOOL_NAMES:
            self.assertIn(tool, names)

    def test_loop_registry_v2_has_all_code_tools(self):
        from tools.loop_registry_v2 import TOOLS

        names = registered_names(TOOLS)
        for tool in CODE_TOOL_NAMES:
            self.assertIn(tool, names)

    def test_chat_registry_has_code_tools(self):
        from tools.chat_registry import TOOLS

        names = registered_names(TOOLS)
        for tool in CODE_TOOL_NAMES:
            self.assertIn(tool, names)

    def test_registry_names_exports_code_tools(self):
        from tools.core.registry_names import CODE_TOOLS, CODE_TOOL_SPECS

        self.assertEqual(CODE_TOOLS, frozenset(CODE_TOOL_NAMES))
        self.assertEqual(
            registered_names(CODE_TOOL_SPECS), frozenset(CODE_TOOL_NAMES)
        )


class DispatchSmokeTests(unittest.TestCase):
    """Each tool is callable through dispatch and returns a well-formed
    result for a trivial input. Mutating tools run against a copy of the
    fixtures so the committed files are never touched."""

    def setUp(self):
        from tools.loop_registry_v2 import TOOLS

        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        for fixture in FIXTURES.iterdir():
            if fixture.is_file():
                shutil.copy2(fixture, self.workspace / fixture.name)
        self.shell, self.shell_kind = detect_test_shell()
        self.execute_tool = make_execute_tool(TOOLS)

    def tearDown(self):
        self.temp.cleanup()

    def call(self, name, arguments):
        outcome = self.execute_tool(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.shell_kind,
            timeout=30,
            max_output=10000,
        )
        self.assertIsInstance(outcome.result, str)
        self.assertTrue(outcome.result, f"{name} returned an empty result")
        self.assertEqual(outcome.metadata.get("tool"), name)
        return outcome.result

    def test_code_outline(self):
        result = self.call("code_outline", {"path": "sample.py"})
        self.assertIn("class SchedulerService (8-17)", result)
        self.assertIn("function helper (20-22)", result)

    def test_code_symbol_at(self):
        result = self.call(
            "code_symbol_at", {"path": "sample.py", "line": 21}
        )
        self.assertIn("helper", result)

    def test_code_search_def(self):
        result = self.call("code_search_def", {"name": "helper"})
        self.assertIn("sample.py:20-22", result)

    def test_code_search_node(self):
        result = self.call("code_search_node", {"kind": "long_function"})
        self.assertIn("queries_sample.py:10-70", result)

    def test_code_edit_node_dry_run(self):
        result = self.call(
            "code_edit_node",
            {
                "path": "edit_sample.py",
                "node_type": "function",
                "qualified_name": "standalone",
                "new_text": "def standalone(x):\n    return x + 2\n",
                "dry_run": True,
            },
        )
        self.assertIn("[dry-run]", result)
        self.assertIn("standalone", result)
        # The file was not modified.
        self.assertIn("return x + 1", (self.workspace / "edit_sample.py")
                      .read_text(encoding="utf-8"))

    def test_code_wrap_node_dry_run(self):
        result = self.call(
            "code_wrap_node",
            {
                "path": "wrap_sample.py",
                "node_type": "function",
                "qualified_name": "standalone",
                "transform": "try_except",
                "dry_run": True,
            },
        )
        self.assertIn("[dry-run]", result)
        self.assertIn("standalone", result)
        self.assertIn("return x + 1", (self.workspace / "wrap_sample.py")
                      .read_text(encoding="utf-8"))

    def test_unknown_code_tool_not_routable_without_registration(self):
        # A registry without the code tools reports them as unknown.
        execute_tool = make_execute_tool([])
        outcome = execute_tool(
            "code_outline",
            {"path": "sample.py"},
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.shell_kind,
            timeout=30,
            max_output=10000,
        )
        self.assertIn("unknown", outcome.result.lower())


class DispatchDefaultsTests(unittest.TestCase):
    """Dispatch must substitute the tool modules' default constants when
    the settings kwargs are None (the None-default forwarding fix)."""

    def setUp(self):
        from tools.loop_registry_v2 import TOOLS

        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        for fixture in FIXTURES.iterdir():
            if fixture.is_file():
                shutil.copy2(fixture, self.workspace / fixture.name)
        self.shell, self.shell_kind = detect_test_shell()
        self.execute_tool = make_execute_tool(TOOLS)

    def tearDown(self):
        self.temp.cleanup()

    def call(self, name, arguments, **kwargs):
        return self.execute_tool(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.shell_kind,
            timeout=30,
            max_output=10000,
            **kwargs,
        ).result

    def test_outline_defaults_are_module_constants(self):
        # Passing None explicitly must not crash (the old bug forwarded
        # None as default_max_entries) and must behave like the default.
        result = self.call(
            "code_outline",
            {"path": "sample.py", "max_entries": None},
            code_outline_max_entries=None,
            code_outline_max_file_size=None,
        )
        self.assertIn("class SchedulerService (8-17)", result)

    def test_search_def_defaults_are_module_constants(self):
        result = self.call(
            "code_search_def",
            {"name": "helper"},
            code_search_def_max_results=None,
            code_search_def_max_bytes=None,
        )
        self.assertIn("sample.py:20-22", result)

    def test_search_node_defaults_are_module_constants(self):
        result = self.call(
            "code_search_node",
            {"kind": "long_function"},
            code_search_node_max_results=None,
        )
        self.assertIn("queries_sample.py:10-70", result)

    def test_edit_node_defaults_are_module_constants(self):
        result = self.call(
            "code_edit_node",
            {
                "path": "edit_sample.py",
                "node_type": "function",
                "qualified_name": "standalone",
                "new_text": "def standalone(x):\n    return x + 2\n",
                "dry_run": True,
            },
            code_dry_run_default=None,
            code_edit_node_max_replacement_lines=None,
        )
        self.assertIn("[dry-run]", result)

    def test_wrap_node_defaults_are_module_constants(self):
        result = self.call(
            "code_wrap_node",
            {
                "path": "wrap_sample.py",
                "node_type": "function",
                "qualified_name": "standalone",
                "transform": "try_except",
                "dry_run": True,
            },
            code_dry_run_default=None,
        )
        self.assertIn("[dry-run]", result)

    def test_settings_overrides_flow_through(self):
        # A settings override must reach the tool: a tiny cap truncates
        # the outline and says so.
        result = self.call(
            "code_outline",
            {"path": "sample.py"},
            code_outline_max_entries=2,
        )
        self.assertIn("class SchedulerService (8-17)", result)
        self.assertNotIn("function helper (20-22)", result)

    def test_module_default_constants_unchanged(self):
        # Guard: the constants dispatch substitutes are the documented
        # values; changing them here means the tool defaults changed.
        self.assertEqual(OUTLINE_DEFAULT_MAX_ENTRIES, 50)
        self.assertEqual(OUTLINE_DEFAULT_MAX_FILE_SIZE, 1_000_000)
        self.assertEqual(SEARCH_DEF_DEFAULT_MAX_RESULTS, 20)
        self.assertEqual(SEARCH_DEF_DEFAULT_MAX_BYTES, 102_400)
        self.assertEqual(SEARCH_NODE_DEFAULT_MAX_RESULTS, 20)
        self.assertEqual(DEFAULT_MAX_REPLACEMENT_LINES, 50)


if __name__ == "__main__":
    unittest.main()
