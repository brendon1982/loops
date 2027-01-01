#!/usr/bin/env python3
"""Shared fixtures and boot helper for the subagent runner test files
(test_subagent_runner, test_subagent_runner_compaction). Extracted from
the former monolithic test_subagent_runner.py so every split file boots
the runner against the same throwaway workspace; the fixtures are
identical to the originals.
"""

import os
import sys
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import ralphman.migrations  # noqa: F401,E402  (the ralphman-qualified twin
# import registers the schemas no matter which import flavour the caller
# used to reach this module)

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
from chats_helpers import ChatTemplateMixin  # noqa: E402

from ralphman.subagent.runner import run_subagent  # noqa: E402
from ralphman.subagent.settings import SubagentSettings  # noqa: E402

_LOOP_TESTS = os.path.join(_HERE, "..", "loop", "tests")
if _LOOP_TESTS not in sys.path:
    sys.path.insert(0, _LOOP_TESTS)

BRIEF = ("Context: the parent chat is refactoring the parser.\n\n"
         "## Task\nFix the failing parser tests and report the outcome.")
REPORT_ARGS = {"status": "complete", "summary": "Parser fixed.",
               "files_touched": ["parser.py"], "test_results": "all green"}
USAGE = {"prompt_tokens": 100, "completion_tokens": 42}


class SubagentRunnerTemplateMixin(ChatTemplateMixin):
    """The runner tests' shared boot: chat, throwaway workspace, and
    the ``new_run``/``run_it`` helpers both test files use."""

    def setUp(self):
        super().setUp()
        self.chat_id = self.store.create_chat("Parent")["id"]
        self.ws = os.path.join(self.tmpdir, "workspace")
        os.makedirs(self.ws, exist_ok=True)
        with open(os.path.join(self.ws, "marker.txt"), "w",
                  encoding="utf-8") as handle:
            handle.write("marker content\n")

    # -- helpers -------------------------------------------------------------

    def new_run(self, brief=BRIEF):
        return self.store.create_subagent_run(self.chat_id, brief)

    def run_it(self, run_id, chat, **kwargs):
        kwargs.setdefault("workspace", Path(self.ws))
        kwargs.setdefault("settings", SubagentSettings())
        return run_subagent(self.store, run_id, chat=chat, **kwargs)
