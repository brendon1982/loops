"""Shared helpers for the :mod:`board_api` package.

Extracted from the original ``board_api.py`` monolith (route-group
split): id validation, SSE channel-name helpers, the durable-publish
helpers, and the query-string parser used by the route handlers.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

import events_log
from events_log import contract
import paths

try:
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    from tools import sqlite_conn

# ``board`` may already be imported under its plain name (the server runs
# with ralphman/ itself on sys.path); prefer that module object so the
# exception classes raised by the store are the ones caught here.
if board_module is not globals().get("board"):
    try:
        import board as _plain_board
        if _plain_board is not board_module:
            board_module = _plain_board
    except ImportError:
        pass

#: Card ids are uuid4 hex (see board.create_card); anything else is a 404.
_CARD_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: Feature ids are uuid4 hex too (see board.create_feature).
_FEATURE_ID_RE = _CARD_ID_RE

#: SSE channel names: the board channel, per-card channels, and the
#: per-feature pipeline channel (goal 16).
BOARD_CHANNEL = "board"
CARD_CHANNEL_PREFIX = "card-"
FEATURE_CHANNEL_PREFIX = "feature-"


def validate_card_id(card_id: str) -> str:
    """Validate a card id; raises ValueError (mapped to 404) if invalid."""
    card_id = (card_id or "").strip()
    if not _CARD_ID_RE.match(card_id):
        raise ValueError("Card not found: %s" % card_id)
    return card_id


def validate_feature_id(feature_id: str) -> str:
    """Validate a feature id; raises ValueError (mapped to 404) if invalid."""
    feature_id = (feature_id or "").strip()
    if not _FEATURE_ID_RE.match(feature_id):
        raise ValueError("Feature not found: %s" % feature_id)
    return feature_id


def _publish_board(event_type: str, payload: Any) -> None:
    """Publish one event on the board-scoped SSE channel.

    Durable (goal 27): the event is also written to the ``events_log``
    table in the board database (one step: row committed, then bus
    fan-out), so the watch machinery can consume it at-least-once.

    Goal 82: the durable row stores only ``(channel, payload)`` — the
    event type is a separate argument to ``events_log.publish`` and is
    used for the in-memory bus fan-out only. The watch dispatcher
    re-reads durable rows and matches on ``payload["type"]``, so the
    type is stamped into the payload here (shallow copy; the caller's
    dict is never mutated). ``setdefault`` keeps the ``type`` that
    :func:`_publish_pipeline` already sets.
    """
    # Goal 91: the payload shape comes from the contract module — the
    # type stamp is the contract's, not a hand-rolled dict key.
    stamped = dict(payload or {})
    stamped.setdefault("type", event_type)
    events_log.publish(BOARD_CHANNEL, event_type, stamped)


logger = logging.getLogger("ralphman.board_api")


def _card_channel(card_id: str) -> str:
    return CARD_CHANNEL_PREFIX + card_id


def _feature_channel(feature_id: str) -> str:
    return FEATURE_CHANNEL_PREFIX + feature_id


def _publish_goal_transition(card_id: str) -> None:
    """Publish the durable ``goal.transition`` topic for one card.

    Best-effort: the watch dispatcher's sweep backstop (goal 29)
    re-evaluates pending subscriptions periodically, so a failed
    publish never loses a notification — the hook path is just faster.
    """
    try:
        events_log.publish_transition(
            events_log.GOAL_TRANSITION_TOPIC,
            contract.make_goal_transition(card_id))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        # Goal 77: best-effort stays, but log at debug so a failed
        # publish is findable without being noisy.
        logger.debug("goal transition publish failed for card %s",
                     card_id, exc_info=True)


def _publish_feature_transition(feature_id: str) -> None:
    """Publish the durable ``feature.transition`` topic for one feature.

    Same best-effort contract as :func:`_publish_goal_transition`.
    """
    try:
        events_log.publish_transition(
            events_log.FEATURE_TRANSITION_TOPIC,
            contract.make_feature_transition(feature_id))
    except Exception:  # noqa: BLE001 - publishing is best-effort
        # Goal 77: same best-effort contract — log at debug.
        logger.debug("feature transition publish failed for feature %s",
                     feature_id, exc_info=True)


def _publish_pipeline(feature_id: str, event_type: str, payload: dict) -> None:
    """Publish one pipeline event on the feature's SSE channel.

    The board channel also gets the event (wrapped as ``{type, data}``,
    the ``scheduler_status`` convention) so the board view reconciles
    without a second subscription.
    """
    events_log.publish(_feature_channel(feature_id), event_type, payload)
    # Goal 91: the board mirror's {type, data} shape comes from the
    # contract module.
    _publish_board(event_type,
                   contract.make_board_mirror(event_type, payload))
    # (mypy: the mirror's ``data`` is typed ``Any``; the narrowing
    # helper exists for callers that need the plain dict.)
    if event_type == "pipeline_run_finished":
        # Internal topic (goal 27 taxonomy): "any pipeline finished",
        # so the watch machinery need not know feature ids.
        events_log.publish_transition(
            events_log.PIPELINE_FINISHED_TOPIC,
            contract.make_pipeline_finished(feature_id, payload))


def _query_params(query: str) -> dict:
    """Parse a URL query string into a dict (last value wins)."""
    params = {}
    for pair in query.split("&"):
        if "=" in pair:
            key, value = pair.split("=", 1)
            params[key] = value
    return params