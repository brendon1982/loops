"""The loop offers a shell-aware ``run_command`` description to the model.

The default chat path builds the per-model-call tool list from the run's
resolved shell triple (``ralphman.loop.engine`` + ``tools.file_tools.shell_aware_tools``):
the ``run_command`` description names the shell the run actually executes
with. The shared module-level spec dicts are never mutated, and a
description-build failure degrades to the static description.

The transport (``urlopen``) is faked; no network.

Run with:  python -m unittest ralphman.loop.tests.test_shell_aware_tools -v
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

from shared import api_client  # noqa: E402
from shared.network_guard import setUpModule, tearDownModule  # noqa: E402,F401
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402
from tools.feature_board import loop_registry_v2  # noqa: E402
from tools.file_tools import shell_aware_tools  # noqa: E402
from tools.file_tools.run_command import BASE_DESCRIPTION, TOOL_SPEC  # noqa: E402

GOAL = "Goal: do the thing."

#: A resolved shell triple injected straight into ``run_loop`` — no
#: host detection happens for an injected shell.
SHELL = ["/bin/bash"]
SHELL_KIND = "posix"
SHELL_LABEL = "Test Shell"

#: What the injected triple must produce in the description: the static
#: base sentence plus the invocation clause (flag layout probed from
#: ``shell_argv`` itself, so ``-c`` for a posix shell).
EXPECTED_DESCRIPTION = (
    BASE_DESCRIPTION
    + " Commands run through Test Shell (`/bin/bash -c \"<command>\"`)."
)


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __init__(self, payload: dict):
        super().__init__(json.dumps(payload).encode("utf-8"))

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _complete_payload():
    return {"choices": [{"message": {"role": "assistant",
                                     "content": "<promise>COMPLETE</promise>"}}]}


def _run_command_description(sent_tools) -> str:
    """Pull the ``run_command`` description out of an outgoing payload."""
    for tool in sent_tools:
        function = tool.get("function") or tool
        if function.get("name") == "run_command":
            return function.get("description", "")
    raise AssertionError("run_command not offered to the model")


class ShellAwareLoopToolListTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-loop-shell-")
        self.workspace = Path(self.tmpdir)
        (self.workspace / "GOAL.md").write_text(GOAL, encoding="utf-8")
        (self.workspace / "PROGRESS.md").write_text(
            "(PROGRESS.md is missing or empty)\n", encoding="utf-8"
        )
        api_client.clear_model_cache()
        self.addCleanup(api_client.clear_model_cache)
        mock.patch.object(api_client.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def settings(self) -> Settings:
        return Settings(
            base_url="http://fake/v1",
            api_key="key",
            model="model",
            max_iterations=1,
            max_steps=2,
            progress_steps=2,
            interval=0.0,
        )

    def _sent_tools(self, **shell_kwargs):
        """Run one loop iteration; return the tools the model was offered."""
        captured = []

        def fake_urlopen(request, timeout=None):
            body = json.loads(request.data.decode("utf-8"))
            captured.append(body.get("tools"))
            return _FakeResponse(_complete_payload())

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = run_loop(GOAL, self.workspace, MemorySink(),
                              self.settings(), **shell_kwargs)
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(captured), 1)
        return captured[0]

    def test_outgoing_description_names_the_injected_shell(self):
        """The payload's ``run_command`` description matches the shell
        triple the run executes with."""
        sent = self._sent_tools(shell=SHELL, shell_kind=SHELL_KIND,
                                shell_label=SHELL_LABEL)
        self.assertIn("run_command",
                      [(t.get("function") or t).get("name") for t in sent])
        self.assertEqual(_run_command_description(sent),
                         EXPECTED_DESCRIPTION)

    def test_description_present_with_host_shell_detection(self):
        """With no shell kwargs the run detects the host shell itself;
        the description still arrives (host-specific), always prefixed
        with the base sentence."""
        sent = self._sent_tools()
        description = _run_command_description(sent)
        self.assertTrue(description.startswith(BASE_DESCRIPTION))


class SharedSpecPurityTests(unittest.TestCase):
    """Building a shell-aware list must not leak into the shared specs."""

    def test_registry_specs_are_not_mutated(self):
        before = TOOL_SPEC["function"]["description"]
        built = shell_aware_tools.shell_aware_specs(
            loop_registry_v2.TOOLS, SHELL, SHELL_KIND, SHELL_LABEL)
        # The built list carries the shell-aware description...
        self.assertEqual(_run_command_description(built),
                         EXPECTED_DESCRIPTION)
        # ...but the module-level literals are untouched, and every spec
        # in the built list is a fresh copy, not the shared dict.
        self.assertEqual(TOOL_SPEC["function"]["description"], before)
        self.assertEqual(before, BASE_DESCRIPTION)
        shared_ids = {id(spec) for spec in loop_registry_v2.TOOLS}
        for spec in built:
            self.assertNotIn(id(spec), shared_ids)


class DescriptionFallbackTests(unittest.TestCase):
    """A description-build failure degrades to the static description."""

    def test_system_exit_falls_back_to_the_static_description(self):
        specs = [TOOL_SPEC]
        with mock.patch.object(shell_aware_tools,
                               "build_shell_aware_description",
                               side_effect=SystemExit("RALPH_SHELL not found")):
            with self.assertLogs("tools.file_tools.shell_aware_tools", level="DEBUG") as logs:
                built = shell_aware_tools.shell_aware_specs(
                    specs, SHELL, SHELL_KIND, SHELL_LABEL)
        self.assertEqual(built[0]["function"]["description"], BASE_DESCRIPTION)
        # The fallback is logged (debug), never silent and never fatal.
        self.assertTrue(any(record.levelname == "DEBUG"
                            for record in logs.records))


if __name__ == "__main__":
    unittest.main()
