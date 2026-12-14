#!/usr/bin/env python3
"""Shared helpers for the coordinator test modules.

Split out of the former ``test_coordinator.py`` (goal: split by area).
The agent runner is injected as a fake, so no network, no model, and no
subprocesses are involved. The board store is a real ``BoardStore`` in a
temp dir (the pipeline/proposal tables are part of the contract under
test).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
import coordinator as coordinator_module  # noqa: E402
# The coordinator imports the package-qualified ``ralphman.events_log``
# (its try-branch succeeds whenever the parent dir is importable), so
# the top-level ``events_log`` and the coordinator's module can be two
# distinct module objects with separate ``_default_log`` globals.
# Alias the coordinator's object so ``set_default_log`` below reaches
# the coordinator's publishes (handoff included).
events_log = coordinator_module.events_log  # noqa: E402
# ``coordinator/publishing.py``'s try-branch succeeds in tests (the
# parent dir is importable), so it binds the package-qualified
# ``ralphman.events_log`` module object, while this helper's
# ``events_log`` alias (``coordinator_module.events_log``) and
# ``board_api._common`` bind the *top-level* ``events_log`` object.
# The two objects have separate ``_default_log`` globals, so the test
# base must set the default on both.
_pkg_events_log = sys.modules.get("ralphman.events_log")  # noqa: E402
# ``board_api._common`` does a plain ``import events_log`` and always
# binds the *top-level* module object — the one whose lazily-created
# default log points at the real ``ralphman/data/board.db``. The
# coordinator's pipeline publishes go through
# ``board_api._publish_pipeline``, so the test base must set the
# default log on this module too, or every publish leaks a durable
# row into the real database.
import events_log as _top_events_log  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import BoardTemplateMixin  # noqa: E402
from coordinator import (  # noqa: E402
    GOAL_TEXT_TEMPLATE,
    PIPELINE_INTERRUPTED_EVENT,
    RECOVERY_ERROR,
    Coordinator,
)
from pipeline_consumer import PipelineConsumer  # noqa: E402
from scheduler import Scheduler  # noqa: E402


class FakeResult:
    """Stand-in for ralphman.agent.runner.AgentResult."""

    def __init__(self, status: str, error: str = "", *, tokens=None):
        self.status = status
        self.error = error
        self.iterations = 1
        self.steps = 1
        #: The run's summed token usage; distinct from
        #: ``iterations``.
        self.tokens = tokens


class FakeAgentRunner:
    """Scripted agent runner for the coordinator's pipeline runs.

    Every call is recorded as a dict of the keyword arguments the
    coordinator passes (``registry``, ``proposal_context``,
    ``goal_text``, ...). The scripted result for a call is chosen by
    the ``responder`` callable ``(call_index, call) -> FakeResult |
    str``; a string result is treated as ``FakeResult(string)``. When
    the responder returns None the call performs no side effect and
    returns ``FakeResult("complete")``.
    """

    def __init__(self, responder=None):
        self.responder = responder or (lambda index, call: None)
        self.calls = []
        self._lock = threading.Lock()

    def __call__(self, goal_text, instructions, sink, settings,
                 cancel_event, *, model=None, max_iterations=None,
                 max_steps=None, progress_steps=None, registry=None,
                 proposal_context=None, workspace=None,
                 progress_store=None, progress_round=None):
        with self._lock:
            call = {
                "goal_text": goal_text,
                "instructions": instructions,
                "sink": sink,
                "settings": settings,
                "cancel_event": cancel_event,
                "model": model,
                "max_iterations": max_iterations,
                "max_steps": max_steps,
                "progress_steps": progress_steps,
                "registry": registry,
                "proposal_context": proposal_context,
                "workspace": workspace,
                "progress_store": progress_store,
                "progress_round": progress_round,
            }
            index = len(self.calls)
            self.calls.append(call)
        result = self.responder(index, call)
        if result is None:
            return FakeResult("complete")
        if isinstance(result, str):
            return FakeResult(result)
        return result


class CoordinatorTestBase(BoardTemplateMixin, unittest.TestCase):
    # NOTE: this module deliberately keeps the WAL default (no
    # ``journal_mode="OFF"`` seam). The coordinator's pipeline steps
    # touch the board database concurrently (store + sink + agent
    # responder), and ``PRAGMA journal_mode=OFF`` is unsafe on a
    # database that is being read/written concurrently — it fails
    # with "database is locked". The WAL default matches production
    # behaviour; the module's cost is sqlite churn, not the
    # server/sleep patterns the other modules had.
    template_journal_mode = None

    def setUp(self):
        super().setUp()
        # Point the durable event log at this test's board db
        # so the coordinator's pipeline publishes write durable rows
        # into the throwaway database instead of the real data/board.db.
        # This module keeps the WAL default, so the log does too.
        self.log = events_log.EventLog(self.board_path)
        events_log.set_default_log(self.log)
        # The package-qualified twin module (bound by
        # ``coordinator/publishing.py``) needs the same default log,
        # otherwise its publishes land in the real data/board.db and
        # the consumer never sees them.
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(self.log)
        # ``board_api._common`` binds the top-level ``events_log``
        # module; without this set, ``board_api._publish_pipeline``
        # (reached via ``publishing.publish_pipeline``) lazily creates
        # a default log over the real data/board.db and the durable
        # rows leak out of the test.
        _top_events_log.set_default_log(self.log)
        self.settings = {
            "reviewPipeline": [
                {"name": "lint", "systemPrompt": "Check the lint."},
                {"name": "docs", "systemPrompt": "Check the docs."},
            ],
            "maxPipelineRounds": 2,
        }
        self.coordinator = Coordinator(
            self.store,
            agent_runner=FakeAgentRunner(),
            settings_provider=lambda: self.settings,
            board_path=self.board_path,
            workspace=self.tmpdir,
            refresh_interval=0.02,
        )
        # The pipeline consumer is the handoff thread — it
        # reads ``feature.reviewable`` events off the durable queue and
        # runs the pipelines. Tests start it explicitly (like the
        # coordinator's housekeeping thread) so the rollup hook itself
        # stays synchronous and assertable.
        self.consumer = PipelineConsumer(
            self.coordinator, event_log=self.log, poll_interval=0.02)

    def tearDown(self):
        self.consumer.stop()
        events_log.set_default_log(None)
        if _pkg_events_log is not None:
            _pkg_events_log.set_default_log(None)
        _top_events_log.set_default_log(None)
        self.coordinator.stop()
        super().tearDown()

    # -- helpers -----------------------------------------------------------

    def make_feature(self, title="Feature", status="running",
                     position=None) -> dict:
        return self.store.create_feature(title, status=status,
                                         position=position)

    def make_card(self, feature_id=None, title="Card",
                  column="todo") -> dict:
        # Every card must be scoped to a feature; when the caller does
        # not supply one, create a fresh ``running`` feature so the
        # card is eligible by default.
        if not feature_id:
            feature_id = self.make_feature(status="running")["id"]
        return self.store.create_card(title, column=column,
                                      feature_id=feature_id)

    def wait_for(self, predicate, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def start_coordinator(self):
        self.coordinator.start()
        self.assertTrue(self.wait_for(lambda: self.coordinator.is_running))

    def start_consumer(self):
        """Start the pipeline consumer (idempotent helper)."""
        self.consumer.start()
        self.assertTrue(self.wait_for(lambda: self.consumer.is_running))

    def start_handoff(self):
        """Start the coordinator and the pipeline consumer together."""
        self.start_coordinator()
        self.start_consumer()
