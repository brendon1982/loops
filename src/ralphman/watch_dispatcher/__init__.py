#!/usr/bin/env python3
"""The watch dispatcher package: evaluate, fire, serialize per chat.

The consumer side of the watch machinery (goals 28/29/33). The former
single-module ``ralphman/watch_dispatcher.py`` was split into focused
submodules (no file exceeds ~500 lines); see the
:mod:`ralphman.watch_dispatcher.core` module docstring for the design
documentation and the submodule map.

This ``__init__`` re-exports the public API so every existing
``from ralphman import watch_dispatcher`` / ``import watch_dispatcher``
consumer keeps working unchanged.
"""

from __future__ import annotations

from ._common import (
    CONSUMER_NAME,
    HISTORY_ROWS,
    POLL_INTERVAL,
    RELEVANT_TOPICS,
    STOP_GRACE_TIMEOUT,
    events_log,
)
from .core import WatchDispatcher

__all__ = [
    "CONSUMER_NAME",
    "HISTORY_ROWS",
    "POLL_INTERVAL",
    "RELEVANT_TOPICS",
    "STOP_GRACE_TIMEOUT",
    "WatchDispatcher",
    "events_log",
]
