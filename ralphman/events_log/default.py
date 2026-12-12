#!/usr/bin/env python3
"""The process-wide default :class:`~events_log.store.EventLog` and the
module-level helper functions (``publish`` / ``read_events`` / ``ack``).

One default log per process; the helpers below use it (``paths.BOARD_DB_FILE``
when available). ``set_default_log`` lets tests point the helpers at a
throwaway database.
"""

from __future__ import annotations

from .store import EventLog

# One EventLog per database path; the helpers below use the default
# (``paths.BOARD_DB_FILE`` when available). ``set_default_log`` lets
# tests point the helpers at a throwaway database.

_default_log: EventLog | None = None


def get_default_log() -> EventLog:
    """The process-wide default log (created lazily)."""
    global _default_log
    if _default_log is None:
        _default_log = EventLog()
    return _default_log


def set_default_log(log: EventLog | None) -> None:
    """Replace (or clear, with ``None``) the process-wide default log."""
    global _default_log
    _default_log = log


def publish(channel: str, event_type: str, payload: dict) -> int:
    """Durable publish on the default log (row + bus fan-out)."""
    return get_default_log().publish(channel, event_type, payload)


def publish_transition(topic: str, payload: dict) -> int:
    """Durable state-transition publish on the default log."""
    return get_default_log().publish_transition(topic, payload)


def read_events(consumer: str, after_seq: int = None, channel: str = None,
                limit: int = None) -> list[dict]:
    """Read events after the consumer's cursor on the default log."""
    return get_default_log().read_events(consumer, after_seq=after_seq,
                                         channel=channel, limit=limit)


def ack(consumer: str, seq: int) -> None:
    """Advance ``consumer``'s cursor on the default log."""
    get_default_log().ack(consumer, seq)


def reset_lagging_cursors() -> dict:
    """Startup cursor hygiene on the default log (goal 33)."""
    return get_default_log().reset_lagging_cursors()
