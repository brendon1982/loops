"""Progress-record read degradation tests for the loop engine.

The system prompt's progress section is a best-effort input (the same
discipline as the comments provider): a failing read — a store error,
an unreadable file — is logged at debug with the traceback and degrades
to no progress section instead of killing the run.

Run with:  python -m unittest ralphman.loop.tests.test_engine_progress_degradation -v
"""

from __future__ import annotations

import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401
from ralphman.loop.engine import run_loop  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

from ralphman.loop.tests.engine_test_base import GOAL, EngineTestBase  # noqa: E402
from ralphman.loop.tests.fakes import FakeChat  # noqa: E402

DONE = {"content": "<promise>COMPLETE</promise>", "tool_calls": []}

#: The file fallback's sentinel record, written by the test base: when
#: the store read degrades to ``None``, the prompt builder falls back
#: to reading PROGRESS.md — its sentinel text is the degraded prompt's
#: progress section.
FILE_SENTINEL = "(PROGRESS.md is missing or empty)"


class _FailingStore:
    """A progress store whose prompt read raises."""

    def read_for_prompt(self, limit=None, round=None):
        raise OSError("progress database is locked")


class TestProgressReadDegradation(EngineTestBase):
    def test_failing_store_read_degrades_run_continues(self):
        # A store error must not kill the run: the prompt is built
        # without the progress section (the empty-record placeholder),
        # the failure is logged at debug, and the run completes.
        sink = MemorySink()
        chat = FakeChat([dict(DONE)])
        with self.assertLogs("ralphman.loop.state", level="DEBUG") as ctx:
            result = run_loop(GOAL, self.workspace, sink, self.settings(),
                              chat=chat, progress_store=_FailingStore())
        self.assertEqual(result.status, "complete")
        prompt = sink.find("system_prompt", 1)
        self.assertIn("## Progress record", prompt["payload"]["content"])
        # The store contributed nothing; the prompt builder's file
        # fallback filled the section with the sentinel record.
        self.assertIn(FILE_SENTINEL, prompt["payload"]["content"])
        joined = "\n".join(ctx.output)
        self.assertIn("progress record read failed", joined)
        self.assertTrue(any(record.exc_info for record in ctx.records))

    def test_failing_file_read_degrades_run_continues(self):
        # The file fallback degrades the same way: an OSError from
        # reading PROGRESS.md (a locked file, a corrupt directory) is
        # logged and treated as "no record" instead of escaping.
        sink = MemorySink()
        chat = FakeChat([dict(DONE)])

        # An unreadable record: a directory in place of PROGRESS.md —
        # ``open()`` on a directory raises ``PermissionError`` (a real
        # OSError, no patch seam needed; the record path itself comes
        # from the test base's workspace).
        progress_path = self.workspace / "PROGRESS.md"
        progress_path.unlink()
        progress_path.mkdir()
        try:
            # Both readers degrade on the same discipline: the state's
            # prompt read and the prompt builder's file fallback.
            with self.assertLogs("ralphman.loop", level="DEBUG") as ctx:
                result = run_loop(GOAL, self.workspace, sink,
                                  self.settings(), chat=chat)
        finally:
            progress_path.rmdir()
            progress_path.write_text("(PROGRESS.md is missing or empty)\n",
                                    encoding="utf-8")
        self.assertEqual(result.status, "complete")
        prompt = sink.find("system_prompt", 1)
        # The unreadable record reads as "no record" in the prompt:
        # the builder's placeholder stands in for it. The degraded
        # read logged at debug (the read failed, and the traceback is
        # kept).
        self.assertIn("## Progress record", prompt["payload"]["content"])
        self.assertIn("(progress record is empty)",
                      prompt["payload"]["content"])
        joined = "\n".join(ctx.output)
        self.assertIn("prompt text read failed", joined)
        self.assertTrue(any(record.exc_info for record in ctx.records))


if __name__ == "__main__":
    unittest.main()
