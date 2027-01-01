#!/usr/bin/env python3
"""Shared harness pieces for the read_image integration test module.

Extracted from the integration test so the test module stays within the
repo's file-size limit. Nothing here changes behaviour: these are the
same constants, fixtures, and test doubles the integration tests use.

Contents
--------
- Wire fixtures: the tiny PNG, settings dict, shell commands.
- ``tool_call`` / ``store_tool_images``: building and persisting a
  stored read_image call + its image-bearing tool row.
- ``FakeResponse`` / ``ok_response``: minimal urlopen stand-ins.
- ``CooperativeFakeClock``: the injected virtual clock for the store's
  flush timer and the API clients' retry backoff. Unlike a purely
  recording clock double, it cooperates with real time so a polling
  thread never busy-spins while the test body runs.

The integration module imports from here package-qualified; the
helpers module itself never imports the test module, so there is no
# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
import cycle.
"""

import base64
import io
import json
import os
import threading
import time as real_time

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PNG_B64 = base64.b64encode(PNG).decode("ascii")

SETTINGS = {
    "model": "test-model",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "provider": "anthropic",
    "commandTimeout": 120,
    "maxOutput": 102400,
}

SHELL = ["sh", "-c"] if os.name != "nt" else ["cmd", "/c"]
SHELL_KIND = "posix" if os.name != "nt" else "cmd"


def tool_call(call_id, name, arguments):
    """Build an OpenAI-shaped tool-call dict."""
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


def store_tool_images(store, chat_id, call_id="call1"):
    """Store an assistant read_image call + its image-bearing tool row."""
    store.add_message(
        chat_id, "assistant", "",
        tool_calls=[tool_call(call_id, "read_image",
                              {"path": "pic.png"})])
    store.add_message(
        chat_id, "tool", "path: pic.png (image attached)",
        tool_call_id=call_id,
        attachments=[{"name": "pic.png", "mime": "image/png",
                      "data": PNG_B64}])


class FakeResponse(io.BytesIO):
    """Minimal stand-in for the urlopen context manager."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def ok_response(payload):
    """A :class:`FakeResponse` carrying ``payload`` as JSON."""
    return FakeResponse(json.dumps(payload).encode("utf-8"))


class CooperativeFakeClock:
    """A virtual clock that never busy-spins, unlike a purely recording
    double.

    A recording fake (``shared.testing.FakeClock``) returns from
    ``sleep()`` instantly, so a thread that loops on the clock (the
    chat store's flush timer) spins at full speed and burns CPU
    (millions of lock-guarded sleep calls per test) while the test body
    runs. This clock cooperates with real time -- sleeping only a tiny
    slice per call and advancing -- so a polling thread wakes a few
    hundred times per test instead of millions. The clock stays virtual
    (the requested duration is burned as virtual time), so no
    real-time wait ever accumulates.
    """

    def __init__(self, start=0.0):
        self._lock = threading.Lock()
        self._now = float(start)

    def now(self):
        with self._lock:
            return self._now

    def monotonic(self):
        with self._lock:
            return self._now

    def sleep(self, seconds):
        # Sleep a hair of real time per call so any polling loop on the
        # clock stays cooperative, then burn the full request as virtual
        # time.
        real_time.sleep(0.0001)
        with self._lock:
            self._now += float(seconds)

    def advance(self, seconds):
        with self._lock:
            self._now += float(seconds)
