#!/usr/bin/env python3
"""The forced-recovery ladder exhausted: ``context_exhausted``.

Split out of ``test_context_recovery.py`` (the shared fakes, budget
constants, and helpers stay there and are imported as siblings, the
pattern ``test_sink_publish.py`` already uses): this module owns the
scenario where the reactive ladder runs out of checkpoints and the
iteration must report ``context_exhausted`` instead of sending a
doomed retry.

Run with:  python -m unittest ralphman.loop.tests.test_context_recovery_forced -v
"""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared.network_guard import setUpModule, tearDownModule  # noqa: E402,F401
from ralphman.loop import steps as steps_module  # noqa: E402
from ralphman.loop.context_recovery import CONTEXT_EXHAUSTED_ERROR  # noqa: E402
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.test_context_recovery import (  # noqa: E402
    WINDOW,
    CAP,
    COOL_USAGE,
    DONE,
    RaisingChat,
    _context_400,
    _events_of,
    _read_turn,
)


class ForcedLadderExhaustedTests(EngineTestBase):
    """The reactive ladder fails: context_exhausted, never a doomed send.

    The pre-flight estimate says the request fits (the anchor is
    under the cliff), so the request is sent — but the provider
    rejects it and the forced ladder cannot clear the budget either
    (collapse has nothing to free, every rewind lands over the cliff):
    the checkpoints run out. The iteration must report
    ``context_exhausted`` instead of retrying a request that
    provably cannot fit — the retry would draw the identical 400 and
    surface as a raw provider error instead of the legible ladder
    failure.

    The recovery object is a plain mock driving the two decision
    points directly (preflight passes, ladder exhausted); the step
    loop and the exhausted branch are exercised for real.
    """

    def test_failed_ladder_reports_exhausted_without_retry(self):
        sink = MemorySink()
        chat = RaisingChat([
            _read_turn("c1", 1, usage=COOL_USAGE),
            _context_400(),
            dict(DONE),
        ])
        # A plain mock (no wraps): the pre-flight estimate is under the
        # cliff (the request is sent) and the forced ladder comes back
        # exhausted; every other recovery method is inert. The
        # exhausted branch calls ``estimate()`` once for the event
        # payload — a MagicMock value is fine there.
        with mock.patch.object(steps_module, "ContextRecovery") as cls:
            recovery = cls.return_value
            recovery.over_budget.return_value = False
            recovery.recover_after_rejection.return_value = False
            result = run_loop(GOAL, self.workspace, sink,
                              self.settings(context_window=WINDOW,
                                            max_tokens=CAP,
                                            max_steps=4, progress_steps=1,
                                            max_iterations=1),
                              chat=chat)
        # The iteration failed legibly with the ladder's error text —
        # not with the raw provider 400.
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error, CONTEXT_EXHAUSTED_ERROR)
        # No doomed retry: the script was consumed exactly — the
        # read turn and the 400, and nothing after them. (The fake
        # repeats its last entry past the end of the script, so a
        # doomed retry would draw the DONE entry and show up as a
        # third call.)
        self.assertEqual(len(chat.calls), 2)
        self.assertEqual(chat.index, 2)
        # The context_exhausted event fired, naming the budget inputs.
        exhausted = _events_of(sink, "context_exhausted")
        self.assertEqual(len(exhausted), 1)
        self.assertEqual(exhausted[0]["payload"]["context_window"], WINDOW)
        self.assertEqual(exhausted[0]["payload"]["max_tokens"], CAP)
        # The iteration row still ends with a terminal status.
        self.assertEqual(sink.iterations[-1]["status"],
                         "context_exhausted")


if __name__ == "__main__":
    unittest.main()
