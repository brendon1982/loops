"""Scheduler/coordinator status payloads for the status API.

Extracted from the ``scheduler_service`` module (file-size split): the
status serialisers (scheduler status, coordinator status, blocked
cards).
"""

from __future__ import annotations

import paths

try:
    from ralphman.consumers import watchdog as consumer_watchdog
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # Import through the package name so the diagnostics surface reads
    # the SAME registry the watchdog writes (a bare import would fork
    # it into a second module object).
    import os as _os
    import sys as _sys
    _pkg_root = _os.path.dirname(_os.path.dirname(
        _os.path.abspath(__file__)))
    if _pkg_root not in _sys.path:
        _sys.path.insert(0, _pkg_root)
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
    try:
        from ralphman.scheduler.halted import halted_payload
    except ImportError:  # running with ralphman/ itself on sys.path (server)
        import scheduler.halted as halted_module
        halted_payload = halted_module.halted_payload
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
