"""Scheduler/coordinator status payloads for the status API.

Extracted from the ``scheduler_service`` module (file-size split): the
status serialisers (scheduler status, coordinator status, blocked
cards).
"""

from __future__ import annotations

from ralphman import paths
from ralphman.consumers import watchdog as consumer_watchdog

from .services import get_scheduler


def scheduler_status() -> dict:
    """Scheduler status for the API: running? current card?

    Also reports ``blockedCards``: the todo cards whose ``depends_on``
    links are not all satisfied, each with its unmet dependencies (so
    the UI and tools can see why the scheduler is idle), the global
    halt: ``halted`` names the feature the scheduler will not pick new
    cards for until attention is resolved (null when nothing is
    flagged), the feature coordinator's state: ``coordinator`` with its
    ``running`` flag, and the consumer liveness watchdog's verdict:
    ``watchdog`` with its restart counters (so "consumer stalled" is
    visible without reading logs).
    """
    sched = get_scheduler()
    return {
        "running": sched.is_running,
        "currentCardId": sched.current_card_id,
        "blockedCards": _blocked_cards_payload(sched.store),
        "halted": _halted_payload(sched.store),
        "coordinator": coordinator_status_payload(),
        "watchdog": consumer_watchdog.watchdog_status(),
    }


def coordinator_status_payload() -> dict:
    """Serialise the coordinator's state for the status API.

    Degrades to a stopped payload when no coordinator exists (the
    status endpoint must never fail because of the coordinator).
    """
    coordinator = paths.coordinator
    if coordinator is None:
        return {"running": False}
    return {"running": coordinator.is_running}


def _halted_payload(store) -> dict | None:
    """Halt naming for the status API (see ``scheduler.halted``)."""
    from ralphman.scheduler.halted import halted_payload
    return halted_payload(store)


def _blocked_cards_payload(store) -> list:
    """Serialise ``store.blocked_cards()`` for the status API.

    Degrades to an empty list when the store cannot be read (the status
    endpoint must never fail because of the blocked-card scan).
    """
    try:
        return [
            {
                "id": card["id"],
                "title": card["title"],
                "position": card["position"],
                "blockedBy": card["blocked_by"],
            }
            for card in store.blocked_cards()
        ]
    except Exception:  # noqa: BLE001 - status must stay readable
        return []
