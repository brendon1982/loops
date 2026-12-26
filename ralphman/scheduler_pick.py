#!/usr/bin/env python3
"""Todo-pick helpers for the scheduler: which card runs next.

Extracted from :mod:`scheduler` so the module stays under the 500-line
limit (AGENTS.md). The helpers are plain functions taking the
scheduler instance as their first argument (same convention as
:mod:`scheduler_lifecycle`).

The cohesive area moved here:

* :func:`next_todo_card` — the to-do pick (dependency gating, the
  eligibility and ordering hooks, one consistent snapshot);
* :func:`queue_blocked` — the global-halt hook consultation;
* :func:`order_key` / :func:`eligible` — the per-card hook
  consultations, each with its broken-hook fallback;
* :func:`hook_accepts_snapshot` — the snapshot-arity probe.

The pick snapshot the hooks are consulted with lives here too: it is
installed by :func:`next_todo_card` for the duration of one pick and
read back through :func:`pick_snapshot`.
"""

from __future__ import annotations

import inspect
import logging

logger = logging.getLogger("ralphman.scheduler")

#: The pick snapshot the per-card hooks are consulted with. Set by
#: :func:`next_todo_card` for the duration of one pick and None
#: outside it, so a hook called standalone (no pick in flight)
#: evaluates against the store directly. Hooks that accept the
#: snapshot read the pick's inputs from it (one consistent instant);
#: hooks that do not accept it are called with the snapshot as a
#: second positional argument only when they declare it.
_PICK_SNAPSHOT = None


def pick_snapshot():
    """The pick snapshot currently in flight, or None (no pick running)."""
    return _PICK_SNAPSHOT


def hook_accepts_snapshot(hook) -> bool:
    """True when ``hook`` declares a second (snapshot) parameter.

    The scheduler passes the pick snapshot to hooks that accept it so
    they read the pick's inputs from one consistent instant; hooks
    with the original single-card signature keep being called with
    just the card (their own store reads).
    """
    try:
        sig = inspect.signature(hook)
    except (TypeError, ValueError):
        return False
    params = [p for p in sig.parameters.values()
              if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return len(params) >= 2


def next_todo_card(scheduler) -> dict | None:
    """Return the lowest-position *eligible* to-do card, or None.

    A card is blocked when any of its ``depends_on`` links points at a
    card not in ``done``; blocked cards are skipped in favour of
    lower-priority eligible ones. When every todo card is blocked the
    scheduler stays idle (None).

    All pick inputs come from one consistent snapshot
    (:meth:`~ralphman.board.BoardStore.todo_pick_snapshot`): the todo
    column, the blocked set, the feature positions, and the global
    halt state are read in a single pass, so a concurrent write can
    never make the pick observe mixed instants (a stale feature
    position could otherwise rank a just-failed card first and re-run
    it).
    """
    snapshot = scheduler.store.todo_pick_snapshot()
    todo = snapshot["cards"]
    if not todo:
        return None
    # A global halt (any feature needs attention) blocks the whole
    # queue; the per-card hooks are not consulted.
    if queue_blocked(scheduler, snapshot):
        return None
    blocked_ids = snapshot["blocked_ids"]
    eligible_cards = [c for c in todo if c["id"] not in blocked_ids]
    # The per-card hooks are consulted with the snapshot installed
    # (module-level, reset in ``finally``) so they read the pick's
    # inputs from one consistent instant instead of fresh per-card
    # queries.
    global _PICK_SNAPSHOT
    _PICK_SNAPSHOT = snapshot
    try:
        if scheduler.eligibility is not None:
            eligible_cards = [c for c in eligible_cards
                              if eligible(scheduler, c)]
        if not eligible_cards:
            return None
        # The ordering hook may reorder the pick (feature ordering is
        # FIFO by feature position); without a hook the plain
        # (position, id) pick applies.
        if scheduler.order_key is not None:
            return min(eligible_cards, key=lambda c: order_key(scheduler, c))
        return min(eligible_cards, key=lambda c: (c["position"], c["id"]))
    finally:
        _PICK_SNAPSHOT = None


def queue_blocked(scheduler, snapshot: dict) -> bool:
    """Consult the global-halt hook; a raising hook means "not halted".

    The hook is the coordinator's whole-queue gate; an exception from
    it must never crash the scheduler, so a broken hook degrades to
    the pre-hook behaviour (per-card gating only).
    """
    hook = scheduler.queue_blocked
    if hook is None:
        return False
    try:
        return bool(hook(snapshot))
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        logger.warning("scheduler: queue_blocked hook failed; "
                       "treating the queue as not halted", exc_info=True)
        return False


def order_key(scheduler, card: dict):
    """Consult the ordering hook; a raising hook falls back to position."""
    hook = scheduler.order_key
    try:
        if hook_accepts_snapshot(hook):
            return hook(card, _PICK_SNAPSHOT)
        return hook(card)
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        # The fallback stays, but a broken hook is logged so the
        # silent reorder is diagnosable.
        logger.warning("scheduler: order_key hook failed for card %s; "
                       "falling back to position",
                       card.get("id"), exc_info=True)
        return (card["position"], card["id"])


def eligible(scheduler, card: dict) -> bool:
    """Consult the eligibility hook; a raising hook means "not eligible".

    The hook is the coordinator's feature-status gate; an exception
    from it must never crash the scheduler, so a broken hook degrades
    to skipping the card.
    """
    hook = scheduler.eligibility
    try:
        if hook_accepts_snapshot(hook):
            return bool(hook(card, _PICK_SNAPSHOT))
        return bool(hook(card))
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        # A broken hook silently skipping cards looks like "the board
        # is flaky" — log it with the card id.
        logger.warning("scheduler: eligibility hook failed for card %s; "
                       "treating card as not eligible",
                       card.get("id"), exc_info=True)
        return False
