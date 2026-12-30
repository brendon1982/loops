"""The shared watch contract: register-and-return subscriptions.

Both watch tools — ``goal_watch`` (this module's first consumer)
and ``feature_watch`` — are thin tools on top of
the contract defined here:

* **Register and return immediately.** A watch tool writes one
  ``watch_subscriptions`` row (board migration 13) and returns
  ``"subscription #N created; you will be notified when the condition
  is met"``. There is no polling loop, no blocking, and no timeout
  parameter: the wait is unbounded by design and durability replaces
  it (the subscription survives restarts).
* **Duplicates are rejected at registration.** Re-registering the
  same watch (same chat + target + condition, still pending) does
  NOT insert a second row: the contract returns the existing
  subscription id with a ``"duplicate"`` marker and the tool answers
  the call with an ``error:`` result in the same turn (a duplicate
  must never park — the delivery answers the original call's id).
  One intent therefore never yields two subscriptions. The chat
  engine's batch executor additionally rejects a whole batch
  containing a duplicate watch call before execution (see
  :mod:`ralphman.chat_engine.watch_dedup`).
* **The result arrives later.** The dispatcher evaluates pending
  subscriptions when a target transitions and delivers the
  notification to the chat as an injected tool result.
* **Lazy expiry.** When the watched goal or feature is deleted, its
  pending subscriptions never fire: the dispatcher evaluates
  expiry lazily at fire time via :func:`expire_pending_for` — a
  pending subscription whose target no longer exists is marked
  ``expired``. No deletion hooks are needed.

Condition vocabulary (kept small and explicit; exact predicates
against the board state):

``goal`` (target: a card in ``cards``):

* ``done``   — fires when the card's ``column`` becomes ``'done'``;
* ``failed`` — fires when the card's ``column`` becomes ``'failed'``;
* ``any``    — fires when the card leaves ``'wip'`` (i.e. reaches
  ``done`` or ``failed``);
* ``iteration_completed`` — fires on the durable iteration-finished
  event (``goal.iteration``): one-shot per registration, fired for
  every loop-iteration status including the terminal ones. It is an
  edge condition with no re-evaluable state — the dispatcher's state
  predicates never satisfy it and the sweep skips it.

``feature`` (target: a row in ``features``):

A goal failure sets the feature's ``needs_attention`` flag atomically
with the card move but leaves ``status`` ``'running'``, so the
attention-ish conditions fire on the flag alone (the ``'attention'``
status is retired); ``complete`` is a pure status condition (a flagged
feature is not complete).

* ``complete``     — fires when the feature's ``status`` becomes
  ``'complete'`` (status-only; the flag never satisfies it);
* ``attention``    — fires when the feature's ``needs_attention``
  flag is set (a goal failed); the condition name is kept in the
  vocabulary, the semantics are flag-only;
* ``left_running`` — fires when the feature leaves ``'running'``
  (any terminal-ish move: ``complete``, back to ``draft``, or
  archived) or the flag is set;
* ``iteration_completed`` — fires when any of the feature's goals
  finishes a loop iteration (the durable iteration-finished event;
  one-shot per registration, every iteration status including the
  terminal ones; an edge condition the state predicates never satisfy
  and the sweep skips).

The module is store-agnostic: it only needs a ``BoardStore``-shaped
object exposing ``_board()`` (the connection context manager),
``get_card`` / ``get_feature`` (existence checks), and ``board_path``.
"""

from __future__ import annotations

import time

#: The target kinds a subscription may watch.
TARGET_KINDS = ("goal", "feature")

#: Condition vocabulary per target kind. ``iteration_completed`` is an
#: edge condition on the durable iteration-finished event (not a state
#: predicate): the dispatcher fires it on the event and the sweep never
#: re-evaluates it.
GOAL_CONDITIONS = ("done", "failed", "any", "iteration_completed")
FEATURE_CONDITIONS = ("complete", "attention", "left_running",
                      "iteration_completed")

CONDITIONS_BY_KIND = {
    "goal": GOAL_CONDITIONS,
    "feature": FEATURE_CONDITIONS,
}

#: The default condition per target kind (the first vocabulary entry
#: is NOT the default: a goal's default is ``any``, a feature's is
#: ``left_running``).
DEFAULT_CONDITIONS = {
    "goal": "any",
    "feature": "left_running",
}

#: Condition aliases per target kind: ``any`` is the user-facing alias
#: for a feature's default ``left_running``; a goal's ``any``
#: is a vocabulary entry of its own and is not aliased.
CONDITION_ALIASES = {
    "goal": {},
    "feature": {"any": "left_running"},
}

#: The subscription statuses (mirrors the table's CHECK constraint).
STATUS_PENDING = "pending"
STATUS_FIRED = "fired"
STATUS_EXPIRED = "expired"
#: The user cancelled the watch (cancel-watch endpoint, chat deletion,
#: or the sweep's orphan backstop). A cancelled subscription never fires.
STATUS_CANCELLED = "cancelled"


def cancel_pending_for_chat(store, chat_id: str) -> int:
    """Mark every pending subscription for ``chat_id`` ``cancelled``.

    Used by the eager cleanup paths (chat deletion, cancel-watch):
    the chat is gone (or the user cancelled the wait), so the pending
    subscriptions must never fire. Returns the number of rows
    cancelled. Best-effort: a broken write returns 0.
    """
    try:
        with store._board() as conn:  # noqa: SLF001 — store-agnostic seam
            cur = conn.execute(
                "UPDATE watch_subscriptions SET status = ? "
                "WHERE chat_id = ? AND status = ?",
                (STATUS_CANCELLED, chat_id, STATUS_PENDING),
            )
            return cur.rowcount
    except Exception:  # noqa: BLE001 — cancellation is best-effort
        return 0


def validate_condition(target_kind: str, condition) -> str:
    """Return the normalised condition for ``target_kind``, or an error.

    The condition is lower-cased and stripped; the default per kind is
    ``any`` for goals and ``left_running`` for features (see
    :data:`DEFAULT_CONDITIONS`).
    """
    if target_kind not in CONDITIONS_BY_KIND:
        return ("error: unknown target kind %r (allowed: %s)"
                % (target_kind, ", ".join(TARGET_KINDS)))
    allowed = CONDITIONS_BY_KIND[target_kind]
    condition = (str(condition or "").strip().lower()
                 or DEFAULT_CONDITIONS[target_kind])
    condition = CONDITION_ALIASES[target_kind].get(condition, condition)
    if condition not in allowed:
        return ("error: invalid condition %r for a %s watch "
                "(allowed: %s)" % (condition, target_kind,
                                   ", ".join(allowed)))
    return condition


# The non-error signal ``register_subscription`` returns as the
# ``error`` slot when the registration was absorbed as a duplicate
# (an identical pending subscription already exists).
DUPLICATE = "duplicate"


def register_subscription(store, chat_id: str, target_kind: str,
                          target_id: str, condition=None, call_id=None):
    """Register a watch subscription.

    Returns ``(sub_id, None)`` on a fresh registration, ``(sub_id,
    DUPLICATE)`` when an identical pending subscription already
    exists (no second row is inserted; the tool turns the marker
    into an ``error:`` tool result), or ``(None, error_string)``
    on a validation/existence/insert failure.

    Validates the arguments, checks the target exists (a watch on a
    deleted/unknown target is an error, not a subscription that can
    never fire), and inserts one ``pending`` row — unless a PENDING
    subscription for the same chat + target + condition already
    exists, in which case that row's id is returned with the
    :data:`DUPLICATE` marker. The condition is normalised before the
    lookup, so the ``any`` alias does not defeat dedup; a DIFFERENT
    condition on the same target is a legitimately distinct watch
    and still gets its own row.

    ``call_id`` (optional) is the id of the watch tool call that
    created the subscription — dispatch context, not a
    model-supplied argument. It is recorded on the row so the
    delivery replay can scan the chat for the notification result
    answering that call. ``None`` keeps the column NULL (the replay
    falls back to inferring the call from the target).
    """
    chat_id = str(chat_id or "").strip()
    if not chat_id:
        return None, "error: chat_id is required"
    if target_kind not in TARGET_KINDS:
        return None, ("error: unknown target kind %r (allowed: %s)"
                      % (target_kind, ", ".join(TARGET_KINDS)))
    target_id = str(target_id or "").strip()
    if not target_id:
        return None, "error: %s_id is required" % target_kind
    condition = validate_condition(target_kind, condition)
    if isinstance(condition, str) and condition.startswith("error:"):
        return None, condition

    # Existence check: the target must exist now, or the subscription
    # would sit pending forever (expiry only applies to deletion after
    # registration).
    try:
        if target_kind == "goal":
            store.get_card(target_id)
        else:
            store.get_feature(target_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return None, "error: %s: %s" % (type(exc).__name__, exc)

    # Dedup: an identical pending subscription already covers this
    # intent — absorb the duplicate instead of inserting a second row
    # (one intent must never produce two notifications).
    try:
        with store._board() as conn:  # noqa: SLF001 — store-agnostic seam
            row = conn.execute(
                "SELECT id FROM watch_subscriptions "
                "WHERE chat_id = ? AND target_kind = ? AND target_id = ? "
                "AND condition = ? AND status = ? "
                "ORDER BY id LIMIT 1",
                (chat_id, target_kind, target_id, condition,
                 STATUS_PENDING)).fetchone()
            if row is not None:
                return row[0], DUPLICATE
            cur = conn.execute(
                "INSERT INTO watch_subscriptions "
                "(chat_id, target_kind, target_id, condition, status, "
                "created, call_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (chat_id, target_kind, target_id, condition,
                 STATUS_PENDING, time.time(),
                 str(call_id) if call_id else None),
            )
            sub_id = cur.lastrowid
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return None, "error: %s: %s" % (type(exc).__name__, exc)
    return sub_id, None


def target_exists(store, target_kind: str, target_id: str) -> bool:
    """Whether the watched target still exists (lazy-expiry predicate)."""
    try:
        if target_kind == "goal":
            store.get_card(target_id)
        else:
            store.get_feature(target_id)
    except Exception:  # noqa: BLE001 — a broken read counts as gone
        return False
    return True


def expire_pending_for(store, target_kind: str, target_id: str) -> int:
    """Mark a deleted target's pending subscriptions ``expired``.

    Lazy evaluation: the dispatcher calls
    this at fire time — a pending subscription whose target no longer
    exists is expired and never fires. Returns the number of rows
    expired.
    """
    if target_exists(store, target_kind, target_id):
        return 0
    try:
        with store._board() as conn:  # noqa: SLF001 — store-agnostic seam
            cur = conn.execute(
                "UPDATE watch_subscriptions SET status = ? "
                "WHERE target_kind = ? AND target_id = ? "
                "AND status = ?",
                (STATUS_EXPIRED, target_kind, target_id, STATUS_PENDING),
            )
            return cur.rowcount
    except Exception:  # noqa: BLE001 — expiry is best-effort decoration
        return 0


def format_registration(target_kind: str, target_id: str, condition: str,
                        sub_id: int) -> str:
    """The register-and-return result string (shared by both tools)."""
    return ("subscription #%s created; you will be notified when the "
            "%s condition is met (watching %s %s, condition '%s')"
            % (sub_id, target_kind, target_kind, target_id, condition))


def format_duplicate_error(target_kind: str, target_id: str,
                           condition: str, sub_id: int) -> str:
    """The error tool result when an identical watch is already pending.

    Shared by both tools' single-call path: the duplicate call is
    answered in the same turn with an ``error:`` result naming the
    existing subscription. A duplicate call must never park (a parked
    call's result only arrives from the delivery, which answers the
    ORIGINAL call's id) — answering it here keeps it out of the
    dangling set and lets the model retry or move on.
    """
    return ("error: a watch on %s %s (condition '%s') is already "
            "pending — subscription #%s covers it and the "
            "notification will arrive when the condition is met; do "
            "not register another one" % (target_kind, target_id,
                                          condition, sub_id))
