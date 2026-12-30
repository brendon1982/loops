"""Shared stop-tool result formatting for the ``feature_stop``/``goal_stop`` tools.

Both stop tools share the success-string shape (the loop-stop
confirmation with the entity's title resolved); only the entity noun
and the title-lookup accessor differ. A failed title lookup degrades
to a "title unavailable" string: the stop already happened and must
still report success.
"""

from __future__ import annotations


def _fmt_stop_result(store, entity_id: str, noun: str, title_getter) -> str:
    """The loop-stop success string, title resolved."""
    try:
        title = title_getter(entity_id)["title"]
    except Exception as exc:  # noqa: BLE001 — the stop already happened
        return ("Loop stop requested for %s %s (title unavailable: "
                "%s)" % (noun, entity_id, exc))
    return "Loop stop requested for %s %s (%r); the scheduler keeps " \
           "running and will pick the next queued goal." % (noun, entity_id, title)
