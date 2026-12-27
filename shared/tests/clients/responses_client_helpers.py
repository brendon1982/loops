"""Shared fixtures for the ``shared.responses_client`` test modules.

The transport (``urllib.request.urlopen``) is faked by patching
``shared.responses_client.urllib.request.urlopen``, and the retry
backoff is driven by an injected ``FakeClock`` (the client's ``clock=``
seam) so no backoff actually waits and no global ``time.sleep`` patch
is needed. No real network is used (the shared network guard is
installed on top of that).

Extracted from the responses-client test module so its test areas can
live in cohesive sibling modules under the file-size guardrail.
"""

import io
import json
import sys
import urllib.error
from pathlib import Path
from unittest import mock

# Allow running this module directly
# (`python shared/tests/clients/responses_client_helpers.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared import responses_client
from shared.testing import FakeClock


class _FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def _ok_response(payload: dict):
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


def _http_error(code: int, detail: str = "boom"):
    return urllib.error.HTTPError(
        "http://fake/v1/responses", code, "err", {},
        io.BytesIO(detail.encode("utf-8"))
    )


def _completed(text: str, usage: dict | None = None):
    payload = {
        "status": "completed",
        "output": [{"type": "message",
                    "content": [{"type": "text", "text": text}]}],
    }
    if usage is not None:
        payload["usage"] = usage
    return _ok_response(payload)


class _CapturingChatMixin:
    """Patch urlopen with a responder that records the request.

    Every ``chat`` call in these tests must pass ``clock=self.clock``
    so the retry backoff lands on a per-test ``FakeClock`` instead of
    the process-wide ``time.sleep`` (a global patch would also record
    sleeps from unrelated live threads).
    """

    def setUp(self):
        self.clock = FakeClock()
        self.captured = {}
        responses_client.clear_model_cache()

    def capture(self, responder):
        def fake_urlopen(request, timeout=None):
            self.captured["url"] = request.full_url
            self.captured["method"] = request.get_method()
            self.captured["headers"] = dict(request.headers)
            self.captured["body"] = json.loads(request.data.decode("utf-8"))
            return responder(request)
        return mock.patch.object(
            responses_client.urllib.request, "urlopen",
            side_effect=fake_urlopen)
