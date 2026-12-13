"""The tool-precedence nudge reaches all four prompt assembly points.

One check per assembly point, asserting the nudge block is present in
the prompt each point actually builds:

- v1 loop: ``ralph/context.py::build_system_prompt``
- v2 loop: ``ralphman/loop/context.py::build_system_prompt``
- review/consolidation agent: ``ralphman/agent/runner.py``
  (``_build_system_prompt`` via ``run_agent``), including the
  read-only variant for the review registry
- chat: ``ralphman/chat_engine/context.py::build_chat_messages``

The per-module nudge tests cover the details; this module is the
single place that proves every point is wired.

Run with:  python -m unittest tests.test_nudge_assembly_points -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

from ralph.context import build_system_prompt as build_v1_prompt  # noqa: E402
from ralph.iteration import tool_precedence_nudge as v1_nudge  # noqa: E402
from ralphman.agent.runner import run_agent  # noqa: E402
from ralphman.chat_engine.context import build_chat_messages  # noqa: E402
from ralphman.loop.context import build_system_prompt as build_v2_prompt  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402
from tools import consolidation_registry, review_registry  # noqa: E402
from tools.chat_registry import TOOLS as CHAT_TOOL_SPECS  # noqa: E402
from tools.loop_registry import TOOLS as V1_TOOL_SPECS  # noqa: E402
from tools.loop_registry_v2 import TOOLS as V2_TOOL_SPECS  # noqa: E402

GOAL = "Goal: do the thing."
INSTRUCTIONS = "You are a code reviewer. Report concrete problems."


def _nudge_tool_names(registry_specs):
    """The registry's tool names the nudge generator actually renders.

    The generator only mentions tools it knows how to describe; the
    rest (progress bookkeeping, chat board, rename, compact) are
    described elsewhere in the prompt.
    """
    from tools.nudge import _CODE_TOOLS, _FILE_TOOLS  # noqa: PLC0415
    nudgeable = set(_CODE_TOOLS) | set(_FILE_TOOLS) | {"run_command"}
    return [spec["function"]["name"] for spec in registry_specs
            if spec["function"]["name"] in nudgeable]

#: Tool names the read-only registries must never mention in the nudge.
WRITE_ONLY_TOOLS = ("code_edit_node", "code_wrap_node", "write_file",
                    "edit_file")


class FakeChat:
    """Minimal chat client: one text reply, no tool calls."""

    def __init__(self):
        self.calls = []

    def __call__(self, messages, **kwargs):
        self.calls.append(messages)
        return {"content": "done", "tool_calls": []}


class NudgeAssemblyPointTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralph-nudge-points-test-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text("(none)\n",
                                                    encoding="utf-8")
        (self.workspace / "PROMPT.md").write_text("BASE PROMPT MARKER",
                                                  encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _assert_nudge_present(self, prompt: str):
        self.assertIn("Tool precedence", prompt)
        self.assertIn("1. Code tools", prompt)
        self.assertIn("2. File tools", prompt)
        self.assertIn("3. run_command", prompt)

    def test_v1_loop_prompt_carries_the_nudge(self):
        prompt = build_v1_prompt(
            workspace=self.workspace,
            prompt_path=self.workspace / "PROMPT.md",
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=None,
            shell_label="test-shell",
            nudge=v1_nudge(),
        )
        self._assert_nudge_present(prompt)
        # The block is generated from the v1 loop registry's specs.
        for name in _nudge_tool_names(V1_TOOL_SPECS):
            self.assertIn(name, prompt)

    def test_v2_loop_prompt_carries_the_nudge(self):
        prompt = build_v2_prompt(
            workspace=self.workspace,
            goal_path=self.workspace / "GOAL.md",
            progress_path=self.workspace / "PROGRESS.md",
            goal_override=GOAL,
            shell_label="test-shell",
            instructions="BASE INSTRUCTIONS MARKER",
        )
        self._assert_nudge_present(prompt)
        for name in _nudge_tool_names(V2_TOOL_SPECS):
            self.assertIn(name, prompt)

    def _agent_prompt(self, registry=None) -> str:
        sink = MemorySink()
        chat = FakeChat()
        run_agent(
            GOAL, INSTRUCTIONS, sink,
            Settings(max_iterations=1, max_steps=2, interval=0.0),
            workspace=self.workspace, chat=chat,
            shell=["sh", "-c"], shell_kind="posix", shell_label="sh -c",
            registry=registry,
        )
        event = sink.find("system_prompt")
        self.assertIsNotNone(event)
        return event["payload"]["content"]

    def test_review_agent_prompt_carries_readonly_nudge(self):
        prompt = self._agent_prompt(registry=review_registry)
        self._assert_nudge_present(prompt)
        for name in WRITE_ONLY_TOOLS:
            self.assertNotIn(name, prompt)

    def test_consolidation_agent_prompt_carries_readonly_nudge(self):
        prompt = self._agent_prompt(registry=consolidation_registry)
        self._assert_nudge_present(prompt)
        for name in WRITE_ONLY_TOOLS:
            self.assertNotIn(name, prompt)

    def test_default_registry_agent_prompt_carries_readonly_nudge(self):
        # ``run_agent`` defaults to the review registry, so even a run
        # that passes no registry gets the read-only variant.
        prompt = self._agent_prompt()
        self._assert_nudge_present(prompt)
        for name in WRITE_ONLY_TOOLS:
            self.assertNotIn(name, prompt)

    def test_chat_system_message_carries_the_nudge(self):
        tool_names = [spec["function"]["name"] for spec in CHAT_TOOL_SPECS]
        built = build_chat_messages([], tool_names=tool_names)
        system = built[0]["content"]
        self._assert_nudge_present(system)
        for name in _nudge_tool_names(CHAT_TOOL_SPECS):
            self.assertIn(name, system)


if __name__ == "__main__":
    unittest.main()
