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

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401

from ralphman.migrations import chat_migrations  # (registers the schemas)
from ralphman.tests.chats_helpers import ChatTemplateMixin

from ralphman.subagent.runner import run_subagent
from ralphman.subagent.settings import SubagentSettings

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
