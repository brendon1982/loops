#!/usr/bin/env python3
"""Shared constants and imports for the watch dispatcher package.

The former single-module ``ralphman/watch_dispatcher.py`` was split into
focused submodules (no file exceeds ~500 lines); this module holds the
constants and the dual-import bootstrap (``ralphman``-qualified vs.
``ralphman/`` itself on ``sys.path``) shared by the mixins and the core.
"""

from __future__ import annotations

import os
import sys

try:
    from ralphman import events_log
    from ralphman.chat_support import turns as turn_manager_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    import events_log
    from chat_support import turns as turn_manager_module

try:
    from ralphman.events_log import contract
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from events_log import contract

try:
    from tools.feature_board import watch_support
except ImportError:  # running with ralphman/ itself on sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from tools.feature_board import watch_support

#: The durable-queue consumer name for the dispatcher thread.
CONSUMER_NAME = "watch-dispatcher"

#: How long the consumer thread sleeps between queue polls (seconds).
POLL_INTERVAL = 0.25

#: Bounded drain grace period (seconds): the consumer thread
#: checks the stop event at its loop top and between polls, so a
#: well-behaved thread exits within one poll interval. A thread still
#: alive after the grace period is abandoned (logged) instead of
#: blocking shutdown forever.
STOP_GRACE_TIMEOUT = 5.0

#: How many history rows the notification result carries (bounded).
HISTORY_ROWS = 5

#: The durable topics the dispatcher reacts to.
RELEVANT_TOPICS = (
    events_log.GOAL_TRANSITION_TOPIC,
    events_log.FEATURE_TRANSITION_TOPIC,
    events_log.GOAL_ITERATION_TOPIC,
    events_log.BOARD_CHANNEL,
)

#: The board-channel event types that carry a card/feature record.
#: (The shapes live in the contract module; these names are
#: the dispatcher's reaction set, kept here.)
_CARD_EVENTS = ("card_moved", "card_updated", "card_deleted")
_FEATURE_EVENTS = ("feature_moved", "feature_updated", "feature_deleted")
