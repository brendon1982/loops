#!/usr/bin/env python3
"""Shared boot fixture for the subagent worker test files.

Extracted from ``test_subagent_worker.py`` when that file grew past the
line limit: every worker test file boots the same throwaway catalogue,
durable log, and stored-scope directory, and the workspace-resolution
tests move to ``test_subagent_worker_workspace.py`` — this module is
identical to the original fixture.

The network guard is per-module (installed by each test file's own
``setUpModule``, AGENTS.md); this module only carries the shared
fixture.
"""

import os
import sys
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, os.path.join(_HERE, "..", "ralphman"))

try:
    from ralphman import migrations  # noqa: F401
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import migrations  # noqa: F401

from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
import ralphman.paths  # noqa: E402
paths = ralphman.paths  # noqa: F811
from chats_helpers import ChatTemplateMixin  # noqa: E402

from ralphman import consumers as consumer_loop, events_log  # noqa: E402
from ralphman.consumers import MAX_FAILURES  # noqa: E402
from ralphman.subagent.queue import publish_subagent_job  # noqa: E402
from ralphman.subagent.worker import (  # noqa: E402
    CONSUMER_NAME,
    SubagentWorker,
    _CompositeCancelEvent,
)

TOPIC = events_log.SUBAGENT_JOB_TOPIC


class SubagentWorkerFixtureMixin(ChatTemplateMixin):
    """The worker tests' shared boot: chat, durable log, and the
    throwaway stored-scope directory every fixture run carries."""

    def setUp(self):
        super().setUp()
        # The chat store (run records) and the durable log (the queue)
        # live in separate throwaway files — the log rides the board
        # schema's ``events_log`` tables.
        self.board_path = os.path.join(self.tmpdir, "board.db")
        conn = migrations.connect(self.board_path, journal_mode="OFF")
        try:
            from ralphman.migrations import board_migrations
            board_migrations.BOARD_SCHEMA.migrate(conn)
        finally:
            conn.close()
        self.log = events_log.EventLog(self.board_path,
                                       journal_mode="OFF")
        self.chat_id = self.store.create_chat("Parent")["id"]
        # Isolate the module-level failure budget (consumers).
        consumer_loop._failures.clear()
        self.jobs = []
        # A throwaway workspace directory: the spawn contract hands
        # every run a stored scope (worker tests exercise the
        # resolution explicitly, but the fixture must stay valid).
        self.scope_dir = os.path.join(self.tmpdir, "scope")
        os.makedirs(self.scope_dir, exist_ok=True)

    def tearDown(self):
        consumer_loop._failures.clear()
        super().tearDown()

    # -- helpers -------------------------------------------------------------

    def new_run(self, brief="Do the thing.", **kwargs):
        kwargs.setdefault("workspace", self.scope_dir)
        return self.store.create_subagent_run(self.chat_id, brief,
                                              **kwargs)

    def publish(self, run_id):
        return publish_subagent_job(self.log, run_id)

    def worker(self, run_fn=None, on_run_finished=None,
               cancel_event_factory=None, cancel_event=None):
        def tracking(run):
            self.jobs.append(run["id"])
            if run_fn is not None:
                run_fn(run)

        return SubagentWorker(
            self.store, event_log=self.log, run_fn=tracking,
            on_run_finished=on_run_finished,
            cancel_event=cancel_event,
            cancel_event_factory=cancel_event_factory)
