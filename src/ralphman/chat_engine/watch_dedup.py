#!/usr/bin/env python3
"""The pre-execution duplicate-watch scan for one tool-call batch.

A duplicate watch registration (same chat + target + condition as an
already-pending subscription) used to be absorbed silently at
registration time: the duplicate call's id was never stored anywhere,
so when the subscription fired the delivery answered only the
original call and the duplicate dangled forever in the persisted
history — every later dispatch of that chat logged a malformed
message list.

The batch executor therefore scans the whole batch BEFORE executing
anything (:mod:`ralphman.chat_engine.tool_batch`):

* every watch call is checked against the chat's pending watch
  subscriptions and against the earlier watch calls in the same batch;
* when ANY call is a duplicate, nothing executes: every call in the
  batch gets an ``error:`` tool result explaining the rejection (the
  turn continues, so the model can retry without the duplicate);
* the single-call path keeps the contract's own duplicate signal as
  the backstop for calls that reach execution anyway.

Dedup is watch-family only: ``subagent`` and every other parkable or
non-parkable tool are never deduplicated here.
"""

from __future__ import annotations

import json
import os
import sys

# The repo root (parent of ``src/``) must be importable (the board tools
# live there); the batch executor and the turn module perform the same
# sys.path setup — this mirrors it so the module also works standalone.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
for _root in (_WORKSPACE_ROOT, os.path.join(_WORKSPACE_ROOT, "src")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from .park import is_watch_tool

#: Which JSON argument holds the watch tool's target, per tool name
#: (the tool name and the target kind share the ``goal_watch`` /
#: ``goal`` vocabulary; ``feature_watch`` reads ``feature_id``).
TARGET_ARG_BY_TOOL = {"goal_watch": "goal_id", "feature_watch": "feature_id"}


def _board_store(board_path):
    """A ``BoardStore`` for ``board_path``, or ``None`` when unavailable.

    Built defensively (mirroring the board tools'
    ``get_board_store``): a missing/broken board package degrades to no
    scan — the registration-time duplicate check is the backstop.
    """
    if not board_path:
        return None
    try:
        from ralphman.board import BoardStore
    except ImportError:
        return None
    try:
        return BoardStore(board_path)
    except Exception:  # noqa: BLE001 — the scan is best-effort
        return None


def _watch_call_specs(tool_calls):
    """``(call_id, tool_name, arguments_or_None)`` per watch call.

    ``arguments`` is ``None`` when the call's JSON arguments failed to
    parse (the executor reports the parse error itself); a watch call
    with unparseable arguments can never be a duplicate and never
    executes, so the scan skips it.
    """
    specs = []
    for call in tool_calls or []:
        name = (call.get("function") or {}).get("name", "")
        if not is_watch_tool(name):
            continue
        raw = (call.get("function") or {}).get("arguments") or "{}"
        arguments = None
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                arguments = parsed
        except (json.JSONDecodeError, ValueError):
            arguments = None
        specs.append((call.get("id"), name, arguments))
    return specs


def _find_pending_subscription(store, chat_id, target_kind, target_id,
                               condition):
    """The id of a pending subscription matching the watch, else None.

    Goes through the store's own connection machinery (the
    store-agnostic seam the watch contract itself uses) so lazy schema
    migrations run before the lookup. A broken read counts as "no
    pending subscription": the duplicate backstop at registration
    time still covers it.
    """
    try:
        from tools.feature_board import watch_support
        with store._board() as conn:  # noqa: SLF001 — store-agnostic seam
            row = conn.execute(
                "SELECT id FROM watch_subscriptions "
                "WHERE chat_id = ? AND target_kind = ? AND target_id = ? "
                "AND condition = ? AND status = ? "
                "ORDER BY id LIMIT 1",
                (chat_id, target_kind, target_id, condition,
                 watch_support.STATUS_PENDING)).fetchone()
            return row[0] if row is not None else None
    except Exception:  # noqa: BLE001 — best-effort; the contract backstops
        return None


def _duplicate_description(board_store, chat_id, specs):
    """A human-readable description of the first duplicate, or None.

    Each watch call is checked against the chat's pending
    subscriptions and against the earlier watch calls in the batch
    (intra-batch duplicates count too: the earlier call would insert
    the row, so a later identical call is a duplicate). Unparseable or
    incomplete calls never count as duplicates.
    """
    from tools.feature_board import watch_support

    seen: set = set()  # (target_kind, target_id, condition) already
    # claimed inside this batch — the earlier call's intent.
    for _call_id, name, arguments in specs:
        if arguments is None:
            continue
        kind = "goal" if name == "goal_watch" else "feature"
        target = str(
            arguments.get(TARGET_ARG_BY_TOOL[name], "") or "").strip()
        if not target:
            continue
        condition = watch_support.validate_condition(kind,
                                                     arguments.get("until"))
        if not isinstance(condition, str) or condition.startswith("error:"):
            continue
        key = (kind, target, condition)
        if key in seen:
            return ("duplicate watch call: %s already appears earlier in "
                    "this batch (watching %s %s, condition '%s')"
                    % (name, kind, target, condition))
        seen.add(key)
        sub_id = None
        if board_store is not None:
            sub_id = _find_pending_subscription(board_store, chat_id, kind,
                                                target, condition)
        if sub_id is not None:
            return ("duplicate watch call: subscription #%s is already "
                    "pending for this chat (watching %s %s, condition "
                    "'%s')" % (sub_id, kind, target, condition))
    return None


def scan_duplicate_watch_calls(tool_calls, *, chat_id, board_path=None):
    """Scan one batch for duplicate watch calls; return an error string or None.

    ``None`` means no duplicate was found and the batch may execute.
    An ``error: ...`` string describes the first duplicate found
    (against a pending subscription or an earlier call in the batch);
    the caller must then reject the WHOLE batch with an error result on
    every call — no partial execution. Dedup is watch-family only:
    every non-watch call in the batch is ignored here.
    """
    specs = _watch_call_specs(tool_calls)
    if not specs:
        return None
    try:
        description = _duplicate_description(_board_store(board_path),
                                             chat_id, specs)
    except Exception:  # noqa: BLE001 — the scan is best-effort
        description = None
    if not description:
        return None
    return ("error: tool batch rejected before execution — %s. The "
            "existing watch will deliver when it fires; do not "
            "register another one." % description)
