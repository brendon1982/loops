"""Tests for the `read_skill` tool (tools/file_tools/read_skill.py + dispatch wiring).

The tool is the level-2 read: the model passes a skill NAME, the
shared resolver (``shared.skills``) returns the SKILL.md body, and
dispatch routes through the engine-wired ``read_skill_fn`` when present
or falls back to the pure tool function. Both the chat registry and
the v2 loop registry offer it; each host wires the tool with its own
consumer's enable map (``loop`` consumer for loop runs).

Run with:  python -m unittest tools.file_tools.test_read_skill -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Per-module guards (network), installed below.
from ralphman.shared import network_guard  # noqa: E402
from ralphman.shared import skills  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()

from tools.chat_support.chat_registry import TOOLS as CHAT_TOOLS  # noqa: E402
from tools.chat_support.chat_registry import execute_tool as chat_execute_tool
from tools.chat_support.chat_registry import tool_metadata as chat_tool_metadata
from tools.feature_board.loop_registry_v2 import TOOLS as V2_TOOLS  # noqa: E402
from tools.file_tools.read_skill import TOOL_NAME, TOOL_SPEC, read_skill_tool

BUILT_IN = "goal-drafting"


def _make_skill(root: str, name: str, description: str) -> str:
    """Write ``root/name/SKILL.md``; return the folder path."""
    folder = os.path.join(root, name)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "SKILL.md"), "w",
              encoding="utf-8") as handle:
        handle.write("---\nname: %s\ndescription: %s\n---\n\n"
                     "Body instructions.\n" % (name, description))
    return folder


class ToolFunctionTests(unittest.TestCase):
    def test_built_in_skill_reads_with_origin_header(self):
        result = read_skill_tool({"name": BUILT_IN})
        self.assertIn("[built-in skill: %s]" % BUILT_IN, result)
        self.assertIn("name: goal-drafting", result)
        self.assertNotIn("error", result)

    def test_header_names_the_absolute_skill_directory(self):
        result = read_skill_tool({"name": BUILT_IN})
        expected = os.path.join(skills.BUILT_IN_ROOT, BUILT_IN)
        self.assertIn("directory: %s" % expected, result)
        self.assertTrue(os.path.isabs(expected))

    def test_workspace_skill_overrides_built_in(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            _make_skill(os.path.join(tmpdir, ".skills"), BUILT_IN,
                        "Workspace override.")
            result = read_skill_tool({"name": BUILT_IN},
                                     workspace=Path(tmpdir))
            self.assertIn("[workspace skill: %s]" % BUILT_IN, result)
            self.assertIn("Workspace override.", result)
            self.assertIn("directory: %s" % os.path.join(
                tmpdir, ".skills", BUILT_IN), result)

    def test_missing_name_returns_error_string(self):
        result = read_skill_tool({"name": "no-such-skill"})
        self.assertIn("error", result)
        self.assertIn("no-such-skill", result)

    def test_traversal_name_returns_error_string(self):
        result = read_skill_tool({"name": "../goal-drafting"})
        self.assertIn("error", result)

    def test_disabled_skill_returns_error_string(self):
        settings = {"skills": {"chat": {BUILT_IN: False}}}
        result = read_skill_tool({"name": BUILT_IN}, settings=settings)
        self.assertIn("error", result)
        self.assertIn("disabled", result)

    def test_missing_name_argument_returns_error(self):
        result = read_skill_tool({})
        self.assertIn("error", result)

    def test_tool_spec_shape(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        self.assertEqual(TOOL_SPEC["function"]["parameters"]["required"],
                         ["name"])


class RegistryExecuteTests(unittest.TestCase):
    """Dispatch through the chat registry's execute_tool."""

    def _execute(self, name, arguments, workspace, **kwargs):
        return chat_execute_tool(
            name, arguments,
            workspace=Path(workspace), shell=["/bin/sh"],
            shell_kind="posix", timeout=5, max_output=1000,
            **kwargs,
        )

    def test_execute_falls_back_to_shared_resolver(self):
        # No engine-wired callable: dispatch resolves against the
        # turn's workspace through shared.skills.
        outcome = self._execute(TOOL_NAME, {"name": BUILT_IN},
                                workspace=tempfile.mkdtemp())
        self.assertIn("[built-in skill: %s]" % BUILT_IN, outcome.result)

    def test_execute_uses_engine_wired_callable_when_present(self):
        seen = []

        def read_skill_fn(name):
            seen.append(name)
            return "[workspace skill: %s]\n\nwired body." % name

        outcome = self._execute(TOOL_NAME, {"name": "x"},
                                workspace=tempfile.mkdtemp(),
                                read_skill_fn=read_skill_fn)
        self.assertEqual(seen, ["x"])
        self.assertIn("wired body.", outcome.result)

    def test_execute_traversal_returns_error(self):
        outcome = self._execute(TOOL_NAME, {"name": "..\\..\\secret"},
                                workspace=tempfile.mkdtemp())
        self.assertIn("error", outcome.result)

    def test_metadata_labels_the_call_with_the_skill_name(self):
        metadata = chat_tool_metadata(TOOL_NAME, {"name": BUILT_IN})
        self.assertEqual(metadata["label"],
                         'read_skill "%s"' % BUILT_IN)

    def test_loop_registry_dispatch_uses_the_loop_consumer(self):
        # The loop registry wires the tool with the ``loop`` consumer's
        # enable map through ``read_skill_fn`` (the host seam), so the
        # loop defaults apply: a skill disabled for the loop consumer
        # errors even though chat would resolve it.
        seen = []

        def read_skill_fn(name):
            seen.append(name)
            return "[built-in skill: %s]\n\nloop body." % name

        outcome = self._loop_execute(TOOL_NAME, {"name": BUILT_IN},
                                     read_skill_fn=read_skill_fn)
        self.assertEqual(seen, [BUILT_IN])
        self.assertIn("loop body.", outcome.result)

    def _loop_execute(self, name, arguments, **kwargs):
        from tools.feature_board.loop_registry_v2 import execute_tool as loop_execute
        return loop_execute(
            name, arguments,
            workspace=Path(tempfile.mkdtemp()), shell=["/bin/sh"],
            shell_kind="posix", timeout=5, max_output=1000, **kwargs)


class RegistryIsolationTests(unittest.TestCase):
    def test_chat_registry_offers_read_skill(self):
        names = {spec["function"]["name"] for spec in CHAT_TOOLS}
        self.assertIn(TOOL_NAME, names)

    def test_v2_loop_registry_offers_read_skill(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertIn(TOOL_NAME, names)


if __name__ == "__main__":
    unittest.main()
