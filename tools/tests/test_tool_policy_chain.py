"""Contract tests for the composable tool-policy chain.

The chain (``tools/core/tool_policy.py``) is a chain of
responsibility over ``ToolOutcome`` results: an ordered list of small,
independent policy members, each with the uniform contract
``applies(tool_name, ctx)`` / ``apply(outcome, ctx) -> ToolOutcome``.
The chain knows no member's internals — members are addable,
removable, and conditionally applicable per tool, per engine, and per
call without the chain ever seeing their insides. That composition is
the contract these tests pin; the ``ResultCeilingPolicy`` member's own
truncation arithmetic is covered in
``tools/feature_board/test_board_result_truncation.py``.

Run with:  python -m pytest tools/tests/test_tool_policy_chain.py -q
"""

from ralphman.testing import bootstrap  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from tools.core.dispatch import make_execute_tool  # noqa: E402
from tools.core.outcome import ToolOutcome  # noqa: E402
from tools.support.tools_helpers import detect_test_shell  # noqa: E402
from tools.core.tool_policy import (  # noqa: E402
    DEFAULT_CROSS_TOOL_RESULT_CEILING,
    PolicyContext,
    ResultCeilingPolicy,
    ToolPolicy,
    ToolPolicyChain,
    build_default_chain,
    build_result_ceiling,
    resolve_effective_progress_read,
)


def _outcome(result="base", tool="read_file"):
    """A minimal ToolOutcome for the contract tests."""
    return ToolOutcome(
        result=result, exit_code=None, duration_s=0.0, timed_out=False,
        command="", metadata={"tool": tool})


class _RecordingPolicy(ToolPolicy):
    """A member that records what it saw and appends a marker."""

    def __init__(self, name="recorder", applies_to=None):
        self.name = name
        #: ``None`` applies everywhere; a set applies only to its names.
        self.applies_to = applies_to
        self.seen_tools: list = []
        self.seen_engines: list = []

    def applies(self, tool_name, ctx):
        self.seen_tools.append(tool_name)
        self.seen_engines.append(ctx.engine)
        if self.applies_to is None:
            return True
        return tool_name in self.applies_to

    def apply(self, outcome, ctx):
        return _outcome(outcome.result + "|" + self.name,
                        tool=outcome.metadata.get("tool", ""))


class _DecisionPolicy(ToolPolicy):
    """A member exercising the decision contract: an error outcome.

    A future permission member would replace the result with an
    ``error:`` ToolOutcome instead of modifying it — the uniform
    contract must allow that.
    """

    def __init__(self):
        self.name = "decision"

    def applies(self, tool_name, ctx):
        return tool_name == "run_command"

    def apply(self, outcome, ctx):
        return ToolOutcome(
            result="error: permission denied", exit_code=None,
            duration_s=0.0, timed_out=False, command="",
            metadata=outcome.metadata)


class ChainCompositionTests(unittest.TestCase):
    """Add / remove / ordering / conditionality — the chain's contract."""

    def test_members_run_in_order(self):
        first = _RecordingPolicy(name="first")
        second = _RecordingPolicy(name="second")
        chain = ToolPolicyChain([first, second])
        out = chain.run(_outcome("base"), "read_file")
        # Each member replaced the outcome it was handed, in order.
        self.assertEqual(out.result, "base|first|second")

    def test_add_appends_and_run_sees_the_new_member(self):
        chain = ToolPolicyChain()
        chain.add(_RecordingPolicy(name="early"))
        late = _RecordingPolicy(name="late")
        chain.add(late)
        out = chain.run(_outcome("base"), "read_file")
        self.assertEqual(out.result, "base|early|late")

    def test_remove_drops_by_name(self):
        keep = _RecordingPolicy(name="keep")
        drop = _RecordingPolicy(name="drop")
        chain = ToolPolicyChain([keep, drop])
        self.assertTrue(chain.remove("drop"))
        self.assertFalse(chain.remove("drop"))  # already gone
        out = chain.run(_outcome("base"), "read_file")
        self.assertEqual(out.result, "base|keep")

    def test_conditionally_applicable_per_tool(self):
        # A member whose ``applies`` filters by tool name only runs
        # where it applies; the chain never asks WHY.
        gated = _RecordingPolicy(name="gated", applies_to={"run_command"})
        chain = ToolPolicyChain([gated])
        out = chain.run(_outcome("base"), "read_file")
        self.assertEqual(out.result, "base")  # not applicable: untouched
        out = chain.run(_outcome("base"), "run_command")
        self.assertEqual(out.result, "base|gated")
        # The member SAW both calls (condition evaluation is its job).
        self.assertEqual(gated.seen_tools, ["read_file", "run_command"])

    def test_conditionally_applicable_per_engine_via_context(self):
        # The context carries the engine name; a member conditions on
        # it. The same member behaves differently per registry without
        # the chain knowing anything about engines.
        gated = _RecordingPolicy(name="loop_only")

        def _applies(tool_name, ctx):
            return ctx.engine == "loop"

        gated.applies = _applies
        chain = ToolPolicyChain([gated])
        chat_ctx = PolicyContext(engine="chat")
        loop_ctx = PolicyContext(engine="loop")
        self.assertEqual(
            chain.run(_outcome("base"), "read_file", chat_ctx).result,
            "base")
        self.assertEqual(
            chain.run(_outcome("base"), "read_file", loop_ctx).result,
            "base|loop_only")

    def test_per_call_context_extra_flags_reach_the_member(self):
        seen = {}
        flag_policy = _RecordingPolicy(name="flag")
        original_apply = flag_policy.apply

        def _record(outcome, ctx):
            seen.update(ctx.extra)
            return original_apply(outcome, ctx)

        flag_policy.apply = _record
        chain = ToolPolicyChain([flag_policy])
        ctx = PolicyContext(engine="chat", extra={"dry_run": True})
        chain.run(_outcome("base"), "read_file", ctx)
        self.assertEqual(seen, {"dry_run": True})

    def test_decision_member_may_replace_the_result_with_an_error(self):
        # The contract allows decision members (a future permission
        # member): replacing the outcome with an error ToolOutcome is
        # just as valid as modifying the result.
        recorder = _RecordingPolicy(name="after")
        chain = ToolPolicyChain([_DecisionPolicy(), recorder])
        out = chain.run(_outcome("base"), "run_command")
        self.assertEqual(out.result, "error: permission denied|after")
        # The later member still ran over the REPLACED outcome: the
        # decision did not halt the walk (``after`` appended its marker).
        self.assertIn("after", out.result)
        # Metadata rides through the replacement untouched.
        self.assertEqual(out.metadata, {"tool": "read_file"})

    def test_base_contract_raises_so_a_half_built_member_fails_loudly(self):
        member = ToolPolicy()
        with self.assertRaises(NotImplementedError):
            member.applies("read_file", PolicyContext())
        with self.assertRaises(NotImplementedError):
            member.apply(_outcome(), PolicyContext())


class ChainFailureIsolationTests(unittest.TestCase):
    """A misbehaving member must never kill a tool call."""

    def test_raising_member_is_logged_and_passed_through(self):
        class _Broken(ToolPolicy):
            name = "broken"

            def applies(self, tool_name, ctx):
                return True

            def apply(self, outcome, ctx):
                raise RuntimeError("member bug")

        healthy = _RecordingPolicy(name="healthy")
        chain = ToolPolicyChain([_Broken(), healthy])
        with self.assertLogs("ralphman.tools.policy", level="WARNING") \
                as logs:
            out = chain.run(_outcome("base"), "read_file")
        # The outcome survives: pass-through for the broken member,
        # the healthy one still runs, and the failure is logged.
        self.assertEqual(out.result, "base|healthy")
        self.assertIn("broken", logs.output[0])

    def test_member_returning_none_keeps_the_previous_outcome(self):
        class _NoneReturner(ToolPolicy):
            name = "none_returner"

            def applies(self, tool_name, ctx):
                return True

            def apply(self, outcome, ctx):
                return None

        chain = ToolPolicyChain([_NoneReturner()])
        with self.assertLogs("ralphman.tools.policy", level="WARNING"):
            out = chain.run(_outcome("base"), "read_file")
        self.assertEqual(out.result, "base")


class ChainAtDispatchTests(unittest.TestCase):
    """The factory seam: a baked chain runs over every return."""

    def _build(self, chain=None, per_call_chain=None):
        """A tiny registry (read_file only) + its execute_tool."""
        tools = [{"type": "function", "function": {
            "name": "read_file",
            "parameters": {"type": "object", "properties": {}}}}]
        execute = make_execute_tool(tools, policy_chain=chain)
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, "note.txt"), "w",
                      encoding="utf-8") as fh:
                fh.write("\n".join("y" * 300 for _ in range(4)))
            outcome = execute(
                "read_file", {"path": "note.txt"},
                policy_chain=per_call_chain,
                workspace=Path(tmpdir),
                shell=["cmd", "/c"], shell_kind="cmd", timeout=5,
                max_output=102400)
        return outcome

    def test_baked_chain_truncates_the_result(self):
        chain = build_default_chain("chat", {"toolPolicy": {
            "resultCeiling": {"chars": 500}}})
        outcome = self._build(chain=chain)
        self.assertIn("chars omitted (toolPolicy.resultCeiling.chars=500)",
                      outcome.result)
        self.assertLessEqual(len(outcome.result), 500)

    def test_per_call_chain_overrides_the_baked_one(self):
        baked = build_default_chain("chat", {"toolPolicy": {
            "resultCeiling": {"chars": 500}}})
        per_call = build_default_chain("chat", {"toolPolicy": {
            "resultCeiling": {"chars": 100000}}})
        outcome = self._build(chain=baked, per_call_chain=per_call)
        # The per-call chain wins: the small baked ceiling never bites.
        self.assertNotIn("omitted", outcome.result)

    def test_no_chain_keeps_the_result_uncapped(self):
        outcome = self._build()
        self.assertNotIn("omitted", outcome.result)
        self.assertGreater(len(outcome.result), 300)

    def test_run_command_result_is_truncated_by_the_chain(self):
        # run_command returns its FULL output (the tool does no
        # in-tool cut); the chain's ceiling does the cut at the
        # dispatch choke point, with the marker naming the block
        # key that capped the result.
        chain = build_default_chain("chat", {"toolPolicy": {
            "resultCeiling": {"chars": 1000}}})
        shell, shell_kind = detect_test_shell()
        specs = [{"type": "function", "function": {
            "name": "run_command",
            "parameters": {"type": "object", "properties": {}}}}]
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = make_execute_tool(
                specs, policy_chain=chain)(
                "run_command", {"command": "echo %s" % ("x" * 4000,)},
                workspace=Path(tmpdir),
                shell=shell, shell_kind=shell_kind, timeout=30)
        # The tool returns the full output; the chain cut it, and the
        # marker names the block key that capped the result (the
        # run_command per-tool override path — the override read the
        # cross-tool chars here, so the marker names the key it read).
        # The total may exceed the ceiling by exactly one marker line
        # (the helper's tail-seam arithmetic).
        self.assertIn(
            "chars omitted (toolPolicy.resultCeiling.tools.run_command=1000)",
            outcome.result)
        marker_at = outcome.result.index("... truncated:") - 1
        self.assertLessEqual(marker_at, 1000)

    def test_unknown_tool_outcome_still_runs_through_the_chain(self):
        # EVERY return of the closure is a chain point — including the
        # unknown-tool error branch (a member may decide on it).
        recorder = _RecordingPolicy(name="recorder")
        chain = ToolPolicyChain([recorder])
        with tempfile.TemporaryDirectory() as tmpdir:
            execute = make_execute_tool([], policy_chain=chain)
            outcome = execute(
                "no_such_tool", {}, workspace=Path(tmpdir),
                shell=["cmd", "/c"], shell_kind="cmd", timeout=5,
                max_output=100)
        self.assertIn("error: unknown tool", outcome.result)
        self.assertEqual(recorder.seen_tools, ["no_such_tool"])


class ProgressReadBudgetResolutionTests(unittest.TestCase):
    """``progress_update`` read-budget resolution — the two tiers (feed
    ``max_read_size`` and chain override) must resolve to the SAME
    number, with the fallback ladder: ``progressRead.chars`` wins;
    empty falls back to the cross-tool ceiling; no ceiling anywhere
    falls back to the shipped default; an explicitly disabled ceiling
    means uncapped.
    """

    def test_configured_progress_read_wins(self):
        settings = {"toolPolicy": {
            "progressRead": {"chars": 4096},
            "resultCeiling": {"chars": 32000}}}
        # Feed side: the dedicated value governs.
        self.assertEqual(
            resolve_effective_progress_read(settings, engine="loop"), 4096)
        # Chain side: the same number lands as the tool override.
        ceiling = build_result_ceiling(settings, engine="loop")
        self.assertEqual(ceiling.tool_overrides["progress_update"], 4096)

    def test_empty_progress_read_falls_back_to_cross_tool_ceiling(self):
        settings = {"toolPolicy": {
            "progressRead": {"chars": None},
            "resultCeiling": {"chars": 5000}}}
        self.assertEqual(
            resolve_effective_progress_read(settings, engine="loop"), 5000)
        ceiling = build_result_ceiling(settings, engine="loop")
        # Both tiers fed the same number: the chain sees a within-budget
        # result and passes it through untouched.
        self.assertEqual(ceiling.tool_overrides["progress_update"], 5000)
        self.assertEqual(ceiling.default_chars, 5000)

    def test_no_configuration_falls_back_to_the_shipped_default(self):
        # Ceiling key absent entirely: the cross-tool default governs.
        self.assertEqual(
            resolve_effective_progress_read(None, engine="loop"),
            DEFAULT_CROSS_TOOL_RESULT_CEILING)
        self.assertEqual(
            resolve_effective_progress_read({}, engine="loop"),
            DEFAULT_CROSS_TOOL_RESULT_CEILING)
        ceiling = build_result_ceiling({}, engine="loop")
        self.assertEqual(ceiling.tool_overrides["progress_update"],
                         DEFAULT_CROSS_TOOL_RESULT_CEILING)

    def test_explicitly_disabled_ceiling_means_uncapped(self):
        # ``resultCeiling.chars`` present but null (disabled): the read
        # is uncapped on BOTH tiers — the feed gets ``None`` and the
        # chain override is ``None``.
        settings = {"toolPolicy": {
            "progressRead": {"chars": None},
            "resultCeiling": {"chars": None}}}
        self.assertIsNone(
            resolve_effective_progress_read(settings, engine="loop"))
        ceiling = build_result_ceiling(settings, engine="loop")
        self.assertIsNone(ceiling.tool_overrides["progress_update"])

    def test_explicit_per_tool_entry_wins_on_the_chain_side(self):
        # An explicit ``resultCeiling.tools.progress_update`` entry caps
        # the rendered result regardless of the feed-side resolution
        # (the feed budget still follows progressRead semantics).
        settings = {"toolPolicy": {
            "progressRead": {"chars": 4096},
            "resultCeiling": {"tools": {"progress_update": 900}}}}
        ceiling = build_result_ceiling(settings, engine="loop")
        self.assertEqual(ceiling.tool_overrides["progress_update"], 900)
        # The feed side ignores the explicit tool entry.
        self.assertEqual(
            resolve_effective_progress_read(settings, engine="loop",
                                            include_explicit_tool_override=
                                            False),
            4096)

    def test_within_budget_result_passes_through_the_chain(self):
        # End-to-end shape check: a result sized to the effective budget
        # (what the tool guarantees) carries no truncation marker once
        # the chain carries the same number.
        settings = {"toolPolicy": {"progressRead": {"chars": 200}}}
        ceiling = build_result_ceiling(settings, engine="loop")
        ctx = PolicyContext()
        result = "x" * 200
        out = ceiling.apply(_outcome(result, tool="progress_update"), ctx)
        self.assertEqual(out.result, result)
        # An over-budget result IS cut by the same member.
        out = ceiling.apply(_outcome("x" * 500, tool="progress_update"), ctx)
        self.assertLess(len(out.result), 500)
        self.assertIn("truncated", out.result)


if __name__ == "__main__":
    unittest.main()
