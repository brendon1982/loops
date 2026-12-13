"""The agent runner's system prompt carries the tool-precedence nudge.

``ralphman/agent/runner.py`` generates the nudge from the run's
registry's actual tool specs and appends it after the instructions
text. Review and consolidation runs (which reuse the read-only review
registry) get the read-only variant automatically.

Run with:  python -m unittest ralphman.agent.tests.test_runner_nudge -v
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from tools import consolidation_registry, review_registry  # noqa: E402

from ralphman.loop.tests.fakes import FakeChat  # noqa: E402

from ralphman.agent.tests.runner_test_base import (  # noqa: E402
    INSTRUCTIONS, RunnerTestBase,
)


class RunnerNudgeTest(RunnerTestBase):
    def _prompt(self, registry=None):
        from ralphman.loop.sinks import MemorySink
        sink = MemorySink()
        chat = FakeChat([{"content": "done", "tool_calls": []}])
        self.run_agent(chat, sink, registry=registry)
        event = sink.find("system_prompt")
        self.assertIsNotNone(event)
        return event["payload"]["content"]

    def test_review_registry_prompt_has_readonly_variant(self):
        prompt = self._prompt(registry=review_registry)
        self.assertIn("Tool precedence", prompt)
        self.assertIn("1. Code tools", prompt)
        self.assertIn("2. File tools", prompt)
        self.assertIn("3. run_command", prompt)
        # The read-only variant: no write tools are mentioned.
        for name in ("code_edit_node", "code_wrap_node", "write_file",
                     "edit_file"):
            self.assertNotIn(name, prompt)

    def test_consolidation_prompt_has_readonly_variant(self):
        # Consolidation reuses the review registry (plus propose_goal),
        # so its prompt carries the same read-only variant.
        prompt = self._prompt(registry=consolidation_registry)
        self.assertIn("Tool precedence", prompt)
        for name in ("code_edit_node", "code_wrap_node", "write_file",
                     "edit_file"):
            self.assertNotIn(name, prompt)

    def test_nudge_follows_the_instructions_text(self):
        prompt = self._prompt(registry=review_registry)
        instructions_at = prompt.index(INSTRUCTIONS)
        nudge_at = prompt.index("Tool precedence")
        goal_at = prompt.index("## Goal")
        self.assertLess(instructions_at, nudge_at)
        self.assertLess(nudge_at, goal_at)

    def test_default_registry_still_gets_the_nudge(self):
        # ``run_agent`` defaults to the review registry, so even a run
        # that passes no registry gets the read-only variant.
        prompt = self._prompt()
        self.assertIn("Tool precedence", prompt)
        self.assertIn(INSTRUCTIONS, prompt)
        for name in ("code_edit_node", "write_file", "edit_file"):
            self.assertNotIn(name, prompt)


if __name__ == "__main__":
    unittest.main()