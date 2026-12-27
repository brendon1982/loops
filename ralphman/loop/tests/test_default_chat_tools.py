"""The v2 loop's default chat path sends the provider-gated tool list.

``ralphman.loop.engine._make_default_chat`` must compute the tool list
from the configured provider's capabilities
(``shared.provider_capabilities`` + ``tools.feature_board.loop_registry_v2.tools_for``)
and pass it per turn — the binding no longer pre-binds ``tools`` at
import. The transport (``urlopen``) and the resolver's clients are
faked; no network.

Run with:  python -m unittest ralphman.loop.tests.test_default_chat_tools -v
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared import anthropic_client, api_client  # noqa: E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

GOAL = "Goal: do the thing."


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __init__(self, payload: dict | bytes):
        body = payload if isinstance(payload, bytes) \
            else json.dumps(payload).encode("utf-8")
        super().__init__(body)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _tool_name(tool: dict) -> str:
    """Tool name across dialects: OpenAI nests under ``function``,
    the Anthropic Messages shape is flat."""
    function = tool.get("function") or tool
    return function.get("name", "")


def _complete_payload():
    return {"choices": [{"message": {"role": "assistant",
                                     "content": "<promise>COMPLETE</promise>"}}]}


class DefaultChatToolGatingTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-gating-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8"
        )
        api_client.clear_model_cache()
        self.addCleanup(api_client.clear_model_cache)
        mock.patch.object(api_client.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def settings(self, **overrides) -> Settings:
        base = dict(
            base_url="http://fake/v1",
            api_key="key",
            model="model",
            max_iterations=1,
            max_steps=2,
            progress_steps=2,
            interval=0.0,
        )
        base.update(overrides)
        return Settings(**base)

    def _run_and_capture_sent_tools(self, settings: Settings):
        captured = []

        def fake_urlopen(request, timeout=None):
            body = json.loads(request.data.decode("utf-8"))
            captured.append(body.get("tools"))
            url = request.full_url if hasattr(request, "full_url") \
                else request.get_full_url()
            if url.rstrip("/").endswith("/messages"):
                # The Anthropic Messages dialect: the reply carries
                # content blocks, not OpenAI choices.
                return _FakeResponse(json.dumps(
                    {"content": [{"type": "text",
                                  "text": "<promise>COMPLETE</promise>"}]},
                ).encode("utf-8"))
            return _FakeResponse(_complete_payload())

        # The provider selects the transport module: anthropic routes
        # to ``shared.anthropic_client``, anything else to
        # ``shared.api_client``.
        transport = (anthropic_client if settings.provider == "anthropic"
                     else api_client)
        with mock.patch.object(transport.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = run_loop(GOAL, self.workspace, MemorySink(), settings)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(captured), 1)
        return captured[0]

    def test_anthropic_provider_sends_the_gated_tool_list(self):
        """The anthropic dialect accepts images in tool results: the
        default chat path offers the ``read_image`` slot."""
        sent = self._run_and_capture_sent_tools(
            self.settings(provider="anthropic"))
        names = [_tool_name(tool) for tool in sent]
        self.assertIn("read_image", names)
        self.assertIn("progress_update", names)

    def test_openai_compatible_provider_sends_the_conservative_list(self):
        """The default dialect never sees the gated slot."""
        sent = self._run_and_capture_sent_tools(
            self.settings(provider="openai-compatible"))
        names = [_tool_name(tool) for tool in sent]
        self.assertNotIn("read_image", names)
        self.assertIn("progress_update", names)

    def _compact_summary_description(self, sent: list) -> str:
        for tool in sent:
            function = tool.get("function") or tool
            if function.get("name") == "compact":
                return function["parameters"]["properties"]["summary"][
                    "description"]
        self.fail("no compact tool in the sent tool list")

    def test_compact_spec_description_shows_the_configured_cap(self):
        """The per-turn compact spec carries the configured summary
        cap in its ``summary`` description — the number the compact
        branch enforces."""
        sent = self._run_and_capture_sent_tools(
            self.settings(compact_summary_max_chars=100))
        description = self._compact_summary_description(sent)
        self.assertIn("at most 100 characters", description)
        self.assertNotIn("a few KB", description)

    def test_compact_spec_description_defaults_to_the_module_cap(self):
        """Unset cap: the description shows the 8000 default."""
        sent = self._run_and_capture_sent_tools(self.settings())
        description = self._compact_summary_description(sent)
        self.assertIn("at most 8000 characters", description)

    def test_unknown_provider_is_conservative(self):
        """A stale/unrecognised provider value gets the safest list."""
        sent = self._run_and_capture_sent_tools(
            self.settings(provider="some-future-dialect"))
        names = [_tool_name(tool) for tool in sent]
        self.assertNotIn("read_image", names)


if __name__ == "__main__":
    unittest.main()
