"""Model-fallback integration tests (goal 22).

The loop's default chat path (``ralphman.loop.engine._make_default_chat``
-> ``ralphman.loop.api.chat`` -> ``shared.api_client.chat``) must
resolve an empty configured model via ``/v1/models`` and, when the
endpoint returns no models, surface a readable
``ModelResolutionError`` as a failed :class:`LoopResult` — never as a
``SystemExit`` that would kill the scheduler's worker thread.

The transport (``urllib.request.urlopen``) is faked; no network.

Run with:  python -m unittest ralphman.loop.tests.test_model_fallback -v
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", ".."))

from shared import api_client  # noqa: E402
from ralphman.loop.engine import LoopResult, run_loop  # noqa: E402
from ralphman.loop.settings import Settings  # noqa: E402
from ralphman.loop.sinks import MemorySink  # noqa: E402

GOAL = "Goal: do the thing."


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


class ModelFallbackTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-model-fallback-")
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
            model="",  # nothing configured: the fallback must kick in
            max_iterations=2,
            max_steps=4,
            progress_steps=2,
            interval=0.0,
        )
        base.update(overrides)
        return Settings(**base)


class TestDefaultChatFallback(ModelFallbackTestBase):
    def test_empty_model_resolves_and_loop_completes(self):
        """The default chat path sends the resolved model id."""
        captured = []

        def fake_urlopen(request, timeout=None):
            captured.append(request.full_url)
            if request.full_url.endswith("/models"):
                return _ok_response({"data": [{"id": "resolved-model"}]})
            body = json.loads(request.data.decode("utf-8"))
            captured.append(body["model"])
            return _ok_response({"choices": [{"message": {
                "role": "assistant",
                "content": "<promise>COMPLETE</promise>"}}]})

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = run_loop(GOAL, self.workspace, MemorySink(),
                              self.settings())

        self.assertEqual(result.status, "complete")
        self.assertEqual(captured[0], "http://fake/v1/models")
        self.assertEqual(captured[1], "http://fake/v1/chat/completions")
        self.assertEqual(captured[2], "resolved-model")

    def test_no_models_returns_failed_result_with_readable_error(self):
        """A model-resolution failure becomes a failed LoopResult.

        The scheduler's ``_apply_result`` moves the card to ``failed``
        with ``result.error``; the engine must never let the exception
        escape ``run_loop`` (that would kill the worker thread).
        """
        def fake_urlopen(request, timeout=None):
            if request.full_url.endswith("/models"):
                return _ok_response({"data": []})
            raise AssertionError("chat/completions must not be called")

        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            result = run_loop(GOAL, self.workspace, MemorySink(),
                              self.settings())

        self.assertIsInstance(result, LoopResult)
        self.assertEqual(result.status, "failed")
        self.assertIn("ModelResolutionError", result.error)
        self.assertIn("http://fake/v1", result.error)
        self.assertIn("configure a model", result.error)
        # Never SystemExit: that would kill the scheduler thread.
        self.assertNotIsInstance(result.error, SystemExit)

    def test_resolution_error_is_not_system_exit(self):
        """The dedicated exception subclasses RuntimeError, not SystemExit."""
        self.assertTrue(issubclass(api_client.ModelResolutionError,
                                   RuntimeError))
        self.assertFalse(issubclass(api_client.ModelResolutionError,
                                    SystemExit))


if __name__ == "__main__":
    unittest.main()
