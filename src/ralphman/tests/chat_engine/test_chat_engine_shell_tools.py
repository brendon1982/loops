#!/usr/bin/env python3
"""The chat's per-turn tool list carries a shell-aware ``run_command``
description.

``run_chat_turn`` builds its provider-gated tool list per turn and,
when the caller resolved a shell label (``chat_api``'s detection),
replaces the ``run_command`` description with the shell-aware variant
(``tools.file_tools.shell_aware_tools``). Without a label the list stays static.
The shared module-level specs are never mutated.

The model is faked via ``chat_fn`` injection; no network.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_shell_tools -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_engine_helpers import ChatEngineTestCase, fake_chat_fn  # noqa: E402
from tools.file_tools.run_command import BASE_DESCRIPTION  # noqa: E402

#: A resolved shell triple injected straight into the turn — no host
#: detection happens for an injected shell.
SHELL = ["/bin/bash"]
SHELL_KIND = "posix"
SHELL_LABEL = "Test Shell"

EXPECTED_DESCRIPTION = (
    BASE_DESCRIPTION
    + " Commands run through Test Shell (`/bin/bash -c \"<command>\"`)."
)


def _run_command_description(tools):
    """Pull the ``run_command`` description out of a tool list."""
    for tool in tools:
        function = tool.get("function") or tool
        if function.get("name") == "run_command":
            return function.get("description", "")
    raise AssertionError("run_command not offered to the model")


class ChatShellAwareToolListTests(ChatEngineTestCase):
    def _captured_tools(self, **overrides):
        """Run one turn with a capturing chat_fn; return its tools."""
        captured = {}

        def chat_fn(base_url, api_key, model, messages, **kwargs):
            captured.setdefault("tools", kwargs.get("tools"))
            return {"content": "done"}

        result = self._turn(chat_fn, **overrides)
        self.assertEqual(result["reply"], "done")
        return captured["tools"]

    def test_per_turn_description_names_the_resolved_shell(self):
        tools = self._captured_tools(shell=SHELL, shell_kind=SHELL_KIND,
                                     shell_label=SHELL_LABEL)
        self.assertIn("run_command",
                      [(t.get("function") or t).get("name") for t in tools])
        self.assertEqual(_run_command_description(tools),
                         EXPECTED_DESCRIPTION)

    def test_description_stays_static_without_a_label(self):
        """No label resolved: the list is the registry's static one."""
        tools = self._captured_tools(shell=SHELL, shell_kind=SHELL_KIND)
        self.assertEqual(_run_command_description(tools), BASE_DESCRIPTION)

    def test_shared_specs_not_mutated_by_a_shell_aware_build(self):
        from tools.chat_support import chat_registry
        self._captured_tools(shell=SHELL, shell_kind=SHELL_KIND,
                             shell_label=SHELL_LABEL)
        # The registry's own list still carries the static description.
        self.assertEqual(_run_command_description(chat_registry.TOOLS),
                         BASE_DESCRIPTION)


if __name__ == "__main__":
    unittest.main()
