"""Payload tests for the ``reasoning_effort`` parameter on both shared
chat clients (``shared.api_client`` and ``shared.anthropic_client``).

Covers, per dialect: unset (``None``) leaves no reasoning field on the
wire; each effort level reaches the wire in the native shape; and for
Anthropic the temperature interaction (the field is dropped whenever
reasoning is enabled) and the budget<max_tokens constraint.
"""

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/clients/test_reasoning_wire.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared import anthropic_client, api_client, reasoning
from shared.testing import FakeClock


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


class OpenAIReasoningPayloadTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.captured = {}

    def call_chat(self, **kwargs):
        def fake_urlopen(request, timeout=None):
            self.captured["body"] = json.loads(
                request.data.decode("utf-8"))
            return _ok_response({"choices": [
                {"message": {"role": "assistant", "content": "hi"}}]})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            return api_client.chat(
                "http://fake/v1", "key", "model-x",
                [{"role": "user", "content": "hello"}], [],
                clock=self.clock, **kwargs)

    def test_unset_sends_no_reasoning_field(self):
        self.call_chat()
        self.assertNotIn("reasoning_effort", self.captured["body"])

    def test_every_level_reaches_the_wire(self):
        for level in reasoning.REASONING_EFFORTS:
            with self.subTest(level=level):
                self.call_chat(reasoning_effort=level)
                self.assertEqual(
                    self.captured["body"]["reasoning_effort"], level)

    def test_unknown_effort_raises_before_any_request(self):
        with mock.patch.object(api_client.urllib.request, "urlopen"
                               ) as urlopen:
            with self.assertRaises(reasoning.UnknownReasoningEffortError):
                self.call_chat(reasoning_effort="ultra")
        urlopen.assert_not_called()

    def test_temperature_dropped_when_reasoning_enabled(self):
        # The mapping module's decision: reasoning on the wire means
        # no temperature field, even when the caller supplied one.
        self.call_chat(reasoning_effort="high", temperature=0)
        self.assertNotIn("temperature", self.captured["body"])
        self.assertEqual(
            self.captured["body"]["reasoning_effort"], "high")


class AnthropicReasoningPayloadTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.captured = {}

    def call_chat(self, **kwargs):
        # A max_tokens above every placeholder budget (the default
        # 16384 equals the ``high`` budget; the constraint is strict)
        # unless the test pins one explicitly.
        kwargs.setdefault("max_tokens", 32000)

        def fake_urlopen(request, timeout=None):
            self.captured["body"] = json.loads(
                request.data.decode("utf-8"))
            return _ok_response({"content": [
                {"type": "text", "text": "hi"}], "stop_reason": "end_turn"})

        with mock.patch.object(
                anthropic_client.urllib.request, "urlopen",
                side_effect=fake_urlopen):
            return anthropic_client.chat(
                "http://fake/v1", "key", "model-x",
                [{"role": "user", "content": "hello"}],
                clock=self.clock, **kwargs)

    def test_unset_sends_no_thinking_field(self):
        self.call_chat()
        self.assertNotIn("thinking", self.captured["body"])

    def test_enabled_levels_send_budget_blocks(self):
        for level, budget in reasoning.ANTHROPIC_BUDGETS.items():
            with self.subTest(level=level):
                self.call_chat(reasoning_effort=level)
                self.assertEqual(
                    self.captured["body"]["thinking"],
                    {"type": "enabled", "budget_tokens": budget})

    def test_none_level_sends_disabled_block(self):
        self.call_chat(reasoning_effort="none")
        self.assertEqual(self.captured["body"]["thinking"],
                         {"type": "disabled"})

    def test_budget_not_below_max_tokens_raises_and_sends_nothing(self):
        budget = reasoning.ANTHROPIC_BUDGETS["medium"]
        with mock.patch.object(
                anthropic_client.urllib.request, "urlopen"
        ) as urlopen:
            with self.assertRaises(ValueError):
                anthropic_client.chat(
                    "http://fake/v1", "key", "model-x",
                    [{"role": "user", "content": "hello"}],
                    max_tokens=budget,
                    reasoning_effort="medium",
                    clock=self.clock)
        urlopen.assert_not_called()

    def test_injected_budgets_reach_the_wire(self):
        override = {"low": 1111, "medium": 2222, "high": 3333}
        for level, budget in override.items():
            with self.subTest(level=level):
                self.call_chat(reasoning_effort=level,
                               anthropic_thinking_budgets=override)
                self.assertEqual(
                    self.captured["body"]["thinking"],
                    {"type": "enabled", "budget_tokens": budget})

    def test_overridden_budget_not_below_max_tokens_raises(self):
        # The constraint fires against the injected value, not the
        # module default: the default max_tokens (16384) equals the
        # default high budget and would fail, but a max_tokens of
        # 20000 passes the defaults while the override's medium 25000
        # does not.
        with mock.patch.object(
                anthropic_client.urllib.request, "urlopen"
        ) as urlopen:
            with self.assertRaises(ValueError):
                anthropic_client.chat(
                    "http://fake/v1", "key", "model-x",
                    [{"role": "user", "content": "hello"}],
                    max_tokens=20000,
                    reasoning_effort="medium",
                    anthropic_thinking_budgets={
                        "low": 1, "medium": 25000, "high": 1},
                    clock=self.clock)
            urlopen.assert_not_called()
        # Sanity: the same request with the defaults succeeds.
        self.call_chat(max_tokens=20000, reasoning_effort="medium")
        self.assertEqual(self.captured["body"]["thinking"],
                         {"type": "enabled",
                          "budget_tokens": reasoning.ANTHROPIC_BUDGETS[
                              "medium"]})

    def test_temperature_dropped_when_reasoning_enabled(self):
        # Anthropic's extended thinking requires temperature 1: the
        # field is omitted whenever reasoning is enabled, even when
        # the caller supplied a temperature.
        self.call_chat(reasoning_effort="low", temperature=0)
        self.assertNotIn("temperature", self.captured["body"])
        self.assertEqual(self.captured["body"]["thinking"]["type"],
                         "enabled")

    def test_temperature_passes_through_when_reasoning_unset(self):
        # Unset reasoning keeps today's behaviour: a supplied 0
        # reaches the wire verbatim.
        self.call_chat(temperature=0)
        self.assertEqual(self.captured["body"]["temperature"], 0)


class RouterPassThroughTests(unittest.TestCase):
    """``reasoning_effort`` flows through the router to both clients."""

    def test_kwargs_flow_to_both_dialects(self):
        from shared import api_router

        recorded = []

        def recorder(*args, **kwargs):
            recorded.append(kwargs)
            return {"content": "", "tool_calls": None,
                    "usage": None, "finish_reason": None}

        with mock.patch.object(api_client, "chat", side_effect=recorder):
            api_router.chat("http://fake/v1", "key", "m", [],
                            provider="openai-compatible",
                            reasoning_effort="high")
        with mock.patch.object(anthropic_client, "chat",
                               side_effect=recorder):
            api_router.chat("http://fake/v1", "key", "m", [],
                            provider="anthropic",
                            reasoning_effort="high")
        self.assertEqual(
            [kwargs.get("reasoning_effort") for kwargs in recorded],
            ["high", "high"])


if __name__ == "__main__":
    unittest.main()
