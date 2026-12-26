#!/usr/bin/env python3
"""The durable queue's message contract: one shape, two sides.

This module is the single source of truth for the shape of an
``events_log`` payload. Producers build payloads through the
``make_*`` constructors below; consumers decode rows through
:func:`decode_event`. No side hand-rolls the payload shape — the
board-channel bug (producer published ``{"card": ...}`` with
no ``type``, consumer looked for ``payload["type"]``) is a shape
violation this module makes impossible to express silently.

The contract, in prose
----------------------

Every event that crosses the durable queue carries:

* a ``type`` — the event kind (the board-channel lifecycle names, the
  topic name for internal topics). The durable row's ``type`` column
  mirrors it (message parity); the payload stamp is the pre-migration
  fallback.
* the identifying record(s) the consumer reads: ``card`` / ``feature``
  (the full record), ``cardId`` / ``featureId`` / ``chatId`` (the id
  alone), and ``data`` for the wrapped board-mirror convention.

Producers
---------

Build payloads with the constructors (``make_card_moved(card)``,
``make_goal_transition(card_id)``, ...). Each constructor returns the
exact dict the consumer-side decoder accepts for that event kind, so
the two sides cannot drift.

Consumers
---------

Decode through :func:`decode_event`, which validates the row's shape
against the contract and raises :class:`ContractError` on a mismatch
rather than returning a partial dict. Under the ack contract
a raising handler is a ``failed`` outcome (retry, then dead-letter),
so a shape violation is loud, not silent. Per the logging discipline,
a rejection is logged with the row's identifying ids before raising.

Typed shapes
------------

Each event kind also has a :class:`~typing.TypedDict` describing its
payload (``CardEventPayload``, ``GoalTransitionPayload``, ...). The
TypedDicts are the static-typing surface (the mypy guardrail checks
this module and its coupled producers/consumers); the constructors and
the decoder are the runtime surface.
"""

from __future__ import annotations

import logging
from typing import Any, Literal, TypedDict

logger = logging.getLogger("ralphman.events-contract")

#: The board-channel event types that carry a full card record.
CARD_RECORD_EVENTS = ("card_created", "card_updated", "card_moved")

#: The board-channel event types that carry a full feature record.
FEATURE_RECORD_EVENTS = ("feature_created", "feature_updated",
                         "feature_moved")

#: The board-channel event types that carry only an id.
CARD_ID_EVENTS = ("card_deleted", "card_stop_requested",
                  "card_force_progress_requested")
FEATURE_ID_EVENTS = ("feature_deleted", "feature_stop_requested",
                     "feature_archived", "feature_unarchived")

# -- the static event-name types (Literal aliases) -----------------------------
#
# Each alias mirrors the runtime constant above it: same members, same
# meaning. The mirrors are pinned together by a static-check test
# (``typing.get_args(alias) == constant``), so drift in either direction
# fails loudly.

#: Static mirror of :data:`CARD_RECORD_EVENTS`.
CardEventType = Literal["card_created", "card_updated", "card_moved"]

#: Static mirror of :data:`FEATURE_RECORD_EVENTS`.
FeatureEventType = Literal["feature_created", "feature_updated",
                           "feature_moved"]

#: The ``cardId``-carrying card events: :data:`CARD_ID_EVENTS` plus the
#: record event ``card_moved``, the union the card-id consumer decodes.
CardIdEventType = Literal["card_created", "card_updated", "card_moved",
                          "card_deleted", "card_stop_requested",
                          "card_force_progress_requested"]

#: The ``featureId``-carrying feature events: :data:`FEATURE_ID_EVENTS`
#: plus the record event ``feature_moved``, the union the feature-id
#: consumer decodes.
FeatureIdEventType = Literal["feature_created", "feature_updated",
                             "feature_moved", "feature_deleted",
                             "feature_stop_requested", "feature_archived",
                             "feature_unarchived"]

GoalTransitionEventType = Literal["goal.transition"]
GoalIterationEventType = Literal["goal.iteration"]
FeatureTransitionEventType = Literal["feature.transition"]
ChatClassifyEventType = Literal["chat.classify"]
SubagentJobEventType = Literal["subagent.job"]

class ContractError(ValueError):
    """A durable-log row violates the message contract."""


# -- the typed shapes (static-typing surface) --------------------------------


class CardEventPayload(TypedDict, total=False):
    """Board-channel event carrying a full card record."""
    type: CardEventType
    card: dict


class FeatureEventPayload(TypedDict, total=False):
    """Board-channel event carrying a full feature record."""
    type: FeatureEventType
    feature: dict


class CardIdEventPayload(TypedDict, total=False):
    """Board-channel event carrying only a card id."""
    type: CardIdEventType
    cardId: str


class FeatureIdEventPayload(TypedDict, total=False):
    """Board-channel event carrying only a feature id."""
    type: FeatureIdEventType
    featureId: str


class GoalTransitionPayload(TypedDict, total=False):
    """The ``goal.transition`` topic payload."""
    type: GoalTransitionEventType
    cardId: str


class GoalIterationPayload(TypedDict, total=False):
    """The ``goal.iteration`` topic payload: one loop iteration finished.

    ``steps`` is the iteration's step count or ``None`` when the
    producer did not know it; the dispatcher renders it only when
    present.
    """
    type: GoalIterationEventType
    cardId: str
    iteration: int
    status: str
    steps: int | None


class FeatureTransitionPayload(TypedDict, total=False):
    """The ``feature.transition`` topic payload."""
    type: FeatureTransitionEventType
    featureId: str


class ChatClassifyPayload(TypedDict, total=False):
    """The ``chat.classify`` handoff payload."""
    type: ChatClassifyEventType
    chatId: str


class BoardMirrorPayload(TypedDict, total=False):
    """The board-channel ``{type, data}`` mirror convention."""
    # ``type`` stays ``str`` deliberately: the mirror convention is a
    # passthrough — it forwards an arbitrary inner event type the
    # contract's static taxonomy does not enumerate. This is the one
    # exempt payload; every other TypedDict narrows to a Literal.
    type: str
    data: Any


class SubagentJobPayload(TypedDict, total=False):
    """The ``subagent.job`` handoff payload."""
    type: SubagentJobEventType
    runId: str


# -- producer constructors ----------------------------------------------------


def make_card_event(event_type: CardEventType, card: dict) -> CardEventPayload:
    """A board-channel event carrying a full card record."""
    return {"type": event_type, "card": card}


def make_card_moved(card: dict) -> CardEventPayload:
    """The ``card_moved`` board-channel event."""
    return make_card_event("card_moved", card)


def make_feature_event(event_type: FeatureEventType,
                       feature: dict) -> FeatureEventPayload:
    """A board-channel event carrying a full feature record."""
    return {"type": event_type, "feature": feature}


def make_card_id_event(event_type: CardIdEventType,
                       card_id: str) -> CardIdEventPayload:
    """A board-channel event carrying only a card id."""
    return {"type": event_type, "cardId": card_id}


def make_feature_id_event(event_type: FeatureIdEventType,
                          feature_id: str) -> FeatureIdEventPayload:
    """A board-channel event carrying only a feature id."""
    return {"type": event_type, "featureId": feature_id}


def make_goal_transition(card_id: str) -> GoalTransitionPayload:
    """The ``goal.transition`` topic payload for one card."""
    return {"type": "goal.transition", "cardId": card_id}


def make_goal_iteration(card_id: str, iteration: int, status: str,
                        steps: int | None = None) -> GoalIterationPayload:
    """The ``goal.iteration`` topic payload for one finished iteration."""
    return {"type": "goal.iteration", "cardId": card_id,
            "iteration": iteration, "status": status, "steps": steps}


def make_feature_transition(feature_id: str) -> FeatureTransitionPayload:
    """The ``feature.transition`` topic payload for one feature."""
    return {"type": "feature.transition", "featureId": feature_id}


def make_chat_classify(chat_id: str) -> ChatClassifyPayload:
    """The ``chat.classify`` handoff payload."""
    return {"type": "chat.classify", "chatId": chat_id}


def make_subagent_job(run_id: str) -> SubagentJobPayload:
    """The ``subagent.job`` handoff payload."""
    return {"type": "subagent.job", "runId": run_id}


def make_board_mirror(event_type: str, data: Any) -> BoardMirrorPayload:
    """The board-channel ``{type, data}`` mirror convention."""
    return {"type": event_type, "data": data}


def mirror_payload(mirror: BoardMirrorPayload) -> dict:
    """The plain ``dict`` a board mirror wraps (mypy narrowing).

    ``BoardMirrorPayload.data`` is typed ``Any`` (the wrapped event's
    shape is the inner producer's business), so passing ``mirror["data"]``
    to a ``dict``-typed parameter needs this explicit narrowing helper.
    """
    data = mirror["data"]
    assert isinstance(data, dict)
    return data


# -- the consumer-side decoder -------------------------------------------------


def decode_event(row: dict) -> dict:
    """Validate one durable-log row against the contract; return its payload.

    ``row`` is a row as :meth:`events_log.EventLog.read_events` returns
    it (``seq``, ``channel``, ``type``, ``payload``, ``created``). The
    payload must carry a ``type`` and the identifying fields the
    channel's event kind requires; anything else raises
    :class:`ContractError` (logged with the row's identifying ids
    first, per the logging discipline). Under the ack contract
    the raise becomes a ``failed`` outcome: retry, then dead-letter —
    a shape violation is loud, not silent.
    """
    channel = row.get("channel")
    payload = row.get("payload")
    if not isinstance(payload, dict):
        _reject(row, "payload is not a dict")
    assert isinstance(payload, dict)  # _reject raised otherwise
    event_type = payload.get("type")
    if not isinstance(event_type, str) or not event_type:
        _reject(row, "payload carries no type stamp")
    assert isinstance(event_type, str)  # _reject raised otherwise
    if channel == "board":
        _decode_board_event(row, payload, event_type)
    elif channel == "goal.transition":
        _require_id(row, payload, "cardId")
    elif channel == "goal.iteration":
        _decode_goal_iteration_event(row, payload)
    elif channel == "feature.transition":
        _require_id(row, payload, "featureId")
    elif channel == "chat.classify":
        _require_id(row, payload, "chatId")
    elif channel == "subagent.job":
        _require_id(row, payload, "runId")
    # Any other channel is outside the contract's taxonomy (e.g. a
    # producer's own topic): the type stamp is all we require.
    return payload


def _decode_board_event(row: dict, payload: dict, event_type: str) -> None:
    """Validate one board-channel payload against its event kind."""
    if event_type in CARD_RECORD_EVENTS:
        card = payload.get("card")
        if not isinstance(card, dict) or not card.get("id"):
            _reject(row, "%s payload carries no card record with an id"
                    % event_type)
    elif event_type in FEATURE_RECORD_EVENTS:
        feature = payload.get("feature")
        if not isinstance(feature, dict) or not feature.get("id"):
            _reject(row, "%s payload carries no feature record with an id"
                    % event_type)
    elif event_type in CARD_ID_EVENTS:
        _require_id(row, payload, "cardId")
    elif event_type in FEATURE_ID_EVENTS:
        _require_id(row, payload, "featureId")
    elif event_type in ("scheduler_status", "coordinator_status",
                        "card_tags_updated", "card_comment_added",
                        "card_comment_updated"):
        # Status/annotation events: the type stamp is the contract;
        # the payload's extra fields are the producer's business.
        pass
    else:
        # The board mirror convention ({type, data}) and any other
        # board event: the type stamp is all we require.
        pass


def _decode_goal_iteration_event(row: dict, payload: dict) -> None:
    """Validate one ``goal.iteration`` payload against its contract.

    The identifying card id is required; ``iteration`` and ``status``
    are the event's content — a row without them is malformed (the
    dispatcher has nothing to render), so they are required too.
    ``steps`` is decoration: absent or ``None`` is valid.
    """
    _require_id(row, payload, "cardId")
    iteration = payload.get("iteration")
    if not isinstance(iteration, int):
        _reject(row, "payload carries no iteration number")
    status = payload.get("status")
    if not isinstance(status, str) or not status:
        _reject(row, "payload carries no status stamp")
    steps = payload.get("steps")
    if steps is not None and not isinstance(steps, int):
        _reject(row, "payload carries a non-integer steps count")


def _require_id(row: dict, payload: dict, key: str) -> None:
    """Require a non-empty string id field on the payload."""
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        _reject(row, "payload carries no %s" % key)


def _reject(row: dict, reason: str) -> None:
    """Log the rejection with the row's identifying ids, then raise.

    Logging discipline: the log line names the seq, channel, type, and
    the payload's identifying ids so a dead-lettered row is diagnosable
    from the log alone.
    """
    raw = row.get("payload")
    payload = raw if isinstance(raw, dict) else {}
    logger.error(
        "events contract: rejecting row seq=%s channel=%s type=%s "
        "cardId=%s featureId=%s chatId=%s: %s",
        row.get("seq"), row.get("channel"), row.get("type"),
        payload.get("cardId"), payload.get("featureId"),
        payload.get("chatId"), reason)
    raise ContractError(
        "events contract violation on seq %s (channel %s): %s"
        % (row.get("seq"), row.get("channel"), reason))


def decode_chat_classify(row: dict) -> str:
    """Decode a ``chat.classify`` row; return the chat id.

    Raises :class:`ContractError` when the row is not a well-formed
    classify job (the chat consumer treats that as ``ignored`` — a
    malformed job is never its work).
    """
    payload = decode_event(row)
    return payload["chatId"]


def decode_subagent_job(row: dict) -> str:
    """Decode a ``subagent.job`` row; return the run id.

    Raises :class:`ContractError` when the row is not a well-formed
    subagent job (the subagent worker treats that as ``ignored`` — a
    malformed job is never its work).
    """
    payload = decode_event(row)
    return payload["runId"]


def decode_goal_iteration(row: dict) -> dict:
    """Decode a ``goal.iteration`` row; return its payload.

    The dispatcher reads ``cardId``, ``iteration``, ``status`` and
    (optionally) ``steps`` from the result. Raises
    :class:`ContractError` on a malformed row (the consumer loop turns
    that into a retry, then dead-letter).
    """
    payload = decode_event(row)
    return payload


def decode_transition(row: dict, key: str) -> str:
    """Decode a transition-topic row; return the ``key`` id field.

    ``key`` is ``cardId`` (goal.transition) or ``featureId``
    (feature.transition).
    """
    payload = decode_event(row)
    return payload[key]


def decode_board_card_id(row: dict) -> str:
    """Decode a board-channel row; return its card id.

    Accepts either shape the contract allows for a card event: a full
    ``card`` record (``card.id``) or a bare ``cardId`` stamp.
    """
    payload = decode_event(row)
    card = payload.get("card")
    if isinstance(card, dict) and card.get("id"):
        return card["id"]
    return payload["cardId"]


def decode_board_feature_id(row: dict) -> str:
    """Decode a board-channel row; return its feature id.

    Accepts either a full ``feature`` record (``feature.id``) or a
    bare ``featureId`` stamp.
    """
    payload = decode_event(row)
    feature = payload.get("feature")
    if isinstance(feature, dict) and feature.get("id"):
        return feature["id"]
    return payload["featureId"]


def board_event_type(row: dict) -> str:
    """The board-channel event type of a decoded row (or ``""``)."""
    payload = row.get("payload")
    if isinstance(payload, dict):
        event_type = payload.get("type")
        if isinstance(event_type, str):
            return event_type
    return ""


def is_card_event(event_type: str) -> bool:
    """Whether a board event type is one the dispatcher reacts to."""
    return event_type in CARD_RECORD_EVENTS + CARD_ID_EVENTS


def is_feature_event(event_type: str) -> bool:
    """Whether a board event type is one the dispatcher reacts to."""
    return event_type in FEATURE_RECORD_EVENTS + FEATURE_ID_EVENTS
