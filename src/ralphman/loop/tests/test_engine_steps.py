"""Engine step-handling tests: truncated tool calls, board path
plumbing, instructions, and the default chat path.

Run with:  python -m unittest ralphman.loop.tests.test_engine_steps -v
"""

from __future__ import annotations

import sys
import unittest

from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat, tool_call  # noqa: E402


class TestTruncatedToolCall(EngineTestBase):
    """A tool call written as XML text and cut off mid-tag must not end
    the iteration with ``no_action``; the model gets a nudge to retry."""

    TRUNCATED = (
        '<tool_call>\n<function=write_file>\n<parameter=path>\n'
        'big_test.py\n</parameter >\n<parameter=content>\n'
        'x = 1\nself.assertEqual(body'
    )

    def test_truncated_tool_call_is_retried(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": self.TRUNCATED, "tool_calls": []},
            {"content": "", "tool_calls": [
                tool_call("c1", "read_file", {"path": "GOAL.md"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        self.assertIsNotNone(sink.find("truncated_tool_call", 1))
        # The nudge must reach the model on the retry turn: the second
        # call's message list contains the truncated assistant message
        # followed by the user nudge.
        retry_messages = chat.calls[1]
        nudges = [m for m in retry_messages
                  if m["role"] == "user" and "token" in m["content"]]
        self.assertEqual(len(nudges), 1)
        # The truncated turn is kept in the conversation as the assistant
        # message immediately before the nudge.
        nudge_index = retry_messages.index(nudges[0])
        self.assertEqual(retry_messages[nudge_index - 1]["role"], "assistant")
        self.assertEqual(retry_messages[nudge_index - 1]["content"],
                         self.TRUNCATED)

    def test_truncated_tool_call_gives_up_after_limit(self):
        sink = MemorySink()
        chat = FakeChat([{"content": self.TRUNCATED, "tool_calls": []}])
        result = run_loop(GOAL, self.workspace, sink,
                          self.settings(max_steps=8), chat=chat)
        # The iteration ends with no_action, but only after the retries
        # are exhausted (1 initial + 2 retries = 3 truncated turns).
        self.assertEqual(result.status, "failed")  # max iterations hit
        retries = [e for e in sink.events
                   if e["kind"] == "truncated_tool_call"
                   and e["iteration"] == 1]
        self.assertEqual(len(retries), 2)
        self.assertIsNotNone(sink.find("truncated_tool_call_gave_up", 1))

    def test_complete_xml_tool_call_is_not_treated_as_truncated(self):
        # A closed XML block is ordinary content, not a truncation.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<tool_call>\n<function=write_file>\n</tool_call>",
             "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat)
        self.assertIsNone(sink.find("truncated_tool_call", 1))
        self.assertIsNotNone(sink.find("no_action", 1))


class TestBoardPathPlumbing(EngineTestBase):
    """The engine must forward ``settings.board_path`` to execute_tool."""

    def test_board_path_flows_into_execute_tool(self):
        # ``run_loop`` calls the ``execute_tool`` name bound in
        # ``ralphman.loop.tool_calls`` (``from tools.feature_board.loop_registry_v2
        # import execute_tool``), so the spy must replace that module
        # attribute, not the one on ``tools.feature_board.loop_registry_v2``.
        import ralphman.loop.tool_calls as engine_module

        captured: dict = {}
        real_execute = engine_module.execute_tool

        def spy(name, arguments, **kwargs):
            captured.update(kwargs)
            return real_execute(name, arguments, **kwargs)

        engine_module.execute_tool = spy
        try:
            sink = MemorySink()
            chat = FakeChat([
                {"content": "", "tool_calls": [
                    tool_call("c1", "read_file", {"path": "GOAL.md"})]},
                {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
            ])
            board = str(self.workspace / "custom" / "board.db")
            result = run_loop(GOAL, self.workspace, sink,
                              self.settings(board_path=board), chat=chat)
        finally:
            engine_module.execute_tool = real_execute

        self.assertEqual(result.status, "complete")
        self.assertEqual(captured.get("board_path"), board)

    def test_board_path_defaults_to_none(self):
        self.assertIsNone(Settings().board_path)


class TestReadSkillWiring(EngineTestBase):
    """The loop dispatches ``read_skill`` with the loop consumer's
    enable map, resolved against the run's workspace."""

    def _tool_result(self, sink, call_id):
        for event in sink.events:
            if event["kind"] == "tool_result" and \
                    event["payload"].get("call_id") == call_id:
                return event["payload"]["result"]
        return None

    def test_read_skill_dispatches_against_the_workspace(self):
        skills_dir = self.workspace / ".skills"
        skills_dir.mkdir()
        (skills_dir / "team-style").mkdir()
        (skills_dir / "team-style" / "SKILL.md").write_text(
            "---\nname: team-style\ndescription: Team style.\n---\n\n"
            "TEAM STYLE BODY.\n", encoding="utf-8")

        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_skill", {"name": "team-style"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        tool_result = self._tool_result(sink, "c1")
        self.assertIsNotNone(tool_result)
        self.assertIn("[workspace skill: team-style]", tool_result)
        self.assertIn("directory: %s" % (skills_dir / "team-style"),
                      tool_result)
        self.assertIn("TEAM STYLE BODY.", tool_result)

    def test_read_skill_applies_the_loop_consumer_defaults(self):
        # ``goal-drafting`` is a built-in the loop consumer disables by
        # default: the tool reports a disabled error even though the
        # workspace and the built-in root both hold it.
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_skill", {"name": "goal-drafting"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat)
        self.assertEqual(result.status, "complete")
        tool_result = self._tool_result(sink, "c1")
        self.assertIsNotNone(tool_result)
        self.assertIn("error", tool_result)
        self.assertIn("disabled", tool_result)

    def test_loop_map_can_reenable_a_default_off_skill(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "", "tool_calls": [
                tool_call("c1", "read_skill", {"name": "goal-drafting"})]},
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        settings = self.settings(
            skills={"loop": {"goal-drafting": True}})
        result = run_loop(GOAL, self.workspace, sink, settings, chat=chat)
        self.assertEqual(result.status, "complete")
        tool_result = self._tool_result(sink, "c1")
        self.assertIsNotNone(tool_result)
        self.assertIn("[built-in skill: goal-drafting]", tool_result)
        self.assertNotIn("error", tool_result)


class TestInstructions(EngineTestBase):
    """``run_loop(instructions=...)`` drives the emitted system prompt."""

    def test_instructions_appear_in_system_prompt_event(self):
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        result = run_loop(GOAL, self.workspace, sink, self.settings(),
                          chat=chat,
                          instructions="CUSTOM LOOP INSTRUCTIONS MARKER")
        self.assertEqual(result.status, "complete")
        prompt_event = sink.find("system_prompt", 1)
        self.assertIn("CUSTOM LOOP INSTRUCTIONS MARKER",
                      prompt_event["payload"]["content"])

    def test_empty_instructions_fall_back_to_default_prompt(self):
        from ralphman.shared.prompts import DEFAULT_PROMPT

        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat, instructions="   ")
        prompt_event = sink.find("system_prompt", 1)
        self.assertIn(DEFAULT_PROMPT.strip()[:80],
                      prompt_event["payload"]["content"])

    def test_no_prompt_md_read_on_v2_path(self):
        # The v2 path must not read PROMPT.md from the workspace: with a
        # sentinel file present, the emitted prompt must not contain it.
        (self.workspace / "PROMPT.md").write_text(
            "SENTINEL PROMPT FILE CONTENT",
            encoding="utf-8",
        )
        sink = MemorySink()
        chat = FakeChat([
            {"content": "<promise>COMPLETE</promise>", "tool_calls": []},
        ])
        run_loop(GOAL, self.workspace, sink, self.settings(),
                 chat=chat, instructions="ONLY THESE INSTRUCTIONS")
        prompt_event = sink.find("system_prompt", 1)
        self.assertNotIn("SENTINEL PROMPT FILE CONTENT",
                         prompt_event["payload"]["content"])


class TestDefaultChat(EngineTestBase):
    """Regression: the default chat path must not raise TypeError.

    The engine's default chat callable takes only the message list
    (settings are captured by the factory); a previous mismatch between
    the default's signature and the call site crashed every
    scheduler-run goal with ``TypeError: missing 1 required positional
    argument: 'settings'``.
    """
    def test_default_chat_reaches_the_model_call(self):
        import ralphman.loop.api as loop_api

        calls: list[list[dict]] = []

        def fake_api_chat(base_url, api_key, model, messages, **kwargs):
            calls.append(messages)
            if len(calls) == 1:
                return {"content": "", "tool_calls": [
                    tool_call("c1", "read_file", {"path": "GOAL.md"})]}
            return {"content": "<promise>COMPLETE</promise>",
                    "tool_calls": []}

        original = loop_api.chat
        loop_api.chat = fake_api_chat
        try:
            sink = MemorySink()
            result = run_loop(GOAL, self.workspace, sink, self.settings())
        finally:
            loop_api.chat = original

        self.assertEqual(result.status, "complete")
        self.assertEqual(result.error, "")
        # The model was called once per step with the message list only.
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(isinstance(m, list) for m in calls))
        # No TypeError leaked into the event stream.
        errors = [e for e in sink.events if e["kind"] == "error"]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
