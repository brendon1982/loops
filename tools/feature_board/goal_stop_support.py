"""Shared stop-loop core for the ``goal_stop`` tool and the board API.

The stop logic used to live only in the HTTP layer
(``ralphman/board_api/cards.py``). The chat tool
(``tools/feature_board/goal_tools.py``) must offer the same behaviour without
importing the HTTP layer, so the guard sequence lives here and both
callers delegate to it.

The scheduler boundary is injected: callers pass the scheduler object
(``is_running`` / ``current_card_id`` / ``stop_current()``) they
resolved. Production callers resolve it through ``ralphman.paths``;
tests inject a fake. The module never imports ``ralphman`` at load
time — the scheduler duck-typing and the ``CardNotFoundError``
fallback keep it usable in a standalone workspace.
"""

from __future__ import annotations

#: The guard messages, shared verbatim by the tool and the endpoint so
#: both surfaces report identical refusals.
MSG_NOT_WIP = "Only wip cards can be stopped."
MSG_SCHEDULER_NOT_RUNNING = "Scheduler is not running."
MSG_NO_LOOP_FOR_CARD = "No loop is running for this card."
MSG_NO_LOOP_RUNNING = "No loop is running."
#: Deleting a card whose loop is mid-flight would delete its goal
#: database out from under the running loop, so both delete surfaces
#: refuse while the loop runs.
MSG_DELETE_RUNNING_LOOP = ("This goal's loop is running; stop it first "
                           "(goal_stop) before deleting it.")


def check_delete_guards(card, scheduler):
    """Validate the delete preconditions; return an error message or None.

    Deletion is refused only while the card's own loop is actually
    running (wip + the scheduler's current card + scheduler running):
    deleting the card would remove the goal database out from under
    the running loop. Every other state (todo/backlog/done/failed,
    wip that is not the current card) deletes freely.
    """
    if card["column"] != "wip":
        return None
    if scheduler is None or not scheduler.is_running:
        return None
    if scheduler.current_card_id != card["id"]:
        return None
    return MSG_DELETE_RUNNING_LOOP


def _card_not_found_error() -> type:
    """The store's CardNotFoundError class, or a local fallback.

    ``ralphman.board`` may be missing in a standalone workspace; the
    fallback keeps the isinstance check working (it simply never
    matches, and the caller's own lookup already failed by then).
    The feature stop support module imports this copy (it is the
    canonical one for both stop surfaces).
    """
    try:
        from ralphman.board import CardNotFoundError
        return CardNotFoundError
    except ImportError:
        class CardNotFoundError(Exception):
            pass
        return CardNotFoundError


def check_stop_guards(card, scheduler):
    """Validate the stop preconditions; return an error message or None.

    ``card`` is the catalogue record (already fetched by the caller);
    ``scheduler`` may be ``None``. The checks mirror the board API's
    stop endpoint: the card must be in wip, the scheduler must be
    running, and the card must be the scheduler's current card.
    """
    if card["column"] != "wip":
        return MSG_NOT_WIP
    if scheduler is None or not scheduler.is_running:
        return MSG_SCHEDULER_NOT_RUNNING
    if scheduler.current_card_id != card["id"]:
        return MSG_NO_LOOP_FOR_CARD
    return None


def request_stop(card, scheduler):
    """Signal the running loop's cancel event; return (ok, message).

    ``ok`` is True only when the scheduler confirmed a loop was
    running. The scheduler itself keeps running and picks the next
    todo card once the loop observes the cancellation.
    """
    if not scheduler.stop_current():
        return False, MSG_NO_LOOP_RUNNING
    return True, "Loop stop requested."


def stop_goal_loop(store, card_id: str, scheduler):
    """Stop the running loop for one goal; return (ok, message).

    ``store`` is the board store (``get_card`` raises
    CardNotFoundError for an unknown id — the caller maps that to its
    own not-found surface). ``scheduler`` is the injected scheduler
    boundary (see module docstring).
    """
    try:
        card = store.get_card(card_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a message
        if isinstance(exc, _card_not_found_error()):
            return False, "Card not found: %s" % card_id
        raise
    error = check_stop_guards(card, scheduler)
    if error:
        return False, error
    return request_stop(card, scheduler)
