#!/usr/bin/env python3
"""Execution of one assistant tool-call batch inside a chat turn.

Extracted from :mod:`ralphman.chat_engine.turn` (the turn module had
outgrown the file-size guardrail): the whole tool-batch loop —
watch parking, compaction rebuilds, and tool-result persistence —
lives here so the turn loop reads as model call -> batch execution ->
injection boundary -> repeat.

The factory returns a per-turn runner closing over the turn's mutable
state (compaction list, the API-view / history rebuild). All side
effects (persistence via ``add_message``, bus events via ``emit``) go
through the injected callables, so the execution path itself never
touches the store or the turn loop.
"""

from __future__ import annotations

import json
import logging
import os
import sys

# The repo root (parent of ``src/``) must be importable (the tools
# registries live there); the turn module already performs the same
# sys.path setup, this mirrors it so the module also works standalone.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
for _root in (_WORKSPACE_ROOT, os.path.join(_WORKSPACE_ROOT, "src")):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from shared.context_stats import (
    CONTEXT_WINDOW_STATS_TOOL_NAME as _CONTEXT_WINDOW_STATS_TOOL_NAME,
)
from .compact_view import resolve_compact_mode
from .context import (
    COMPACT_MODE_STRIP,
    POST_COMPACT_NUDGE_TEXT,
    TurnCancelled as _TurnCancelled,
)
from .park import is_parkable_tool
from .tools_fn import _load_compactions
from .watch_dedup import scan_duplicate_watch_calls

from tools.chat_support.chat_registry import (
    execute_tool as _execute_tool,
    tool_metadata as _tool_metadata,
)

# Logger name kept at the turn module's: the drop-debug log site
# moved here but its log identity is part of the observable behavior
# (tests assert against this logger name).
logger = logging.getLogger("ralphman.chat_engine.turn")


def make_batch_executor(*, store, chat_id, settings, messages, workspace,
                        shell, shell_kind, command_timeout, max_output,
                        add_message, emit, tool_kwargs_fn,
                        tool_result_images,
                        should_cancel, refresh_history,
                        rebuild_messages, state_box,
                        context_stats_fn=None, set_mode=None):
    """Build ``run_batch`` for one chat turn.

    ``run_batch`` executes one assistant message's complete tool-call
    batch and returns one of three outcomes (the turn loop decides
    what each means):

    * ``{"parked": True}`` — a parkable call in the batch parked the
      turn; no result was appended for it.
    * ``{}`` — the batch ran to completion; every result is
      persisted, ready for the injection boundary.
    (The turn loop treats any other truthy outcome the same as ``{}``.)

    The API-view list is mutated in place — appended tool results,
    rebuilt after a compact call through ``rebuild_messages`` — and is
    never rebound: the turn loop must mutate its own view in place too
    (``messages[:] = ...``), or the executor would append to an
    orphaned list. ``state_box`` is the turn loop's compaction cell
    (``{"compactions": list}``) — a successful compact call refreshes
    it in place so the loop's next API-view rebuild sees the stripped
    conversation. The injected
    callables are all turn-scoped: ``emit(event_type, payload)``
    publishes lifecycle events, ``add_message(role, content,
    **kwargs)`` persists one message, ``should_cancel()`` is the
    between-calls cancel check, ``refresh_history()`` re-reads the
    turn's history after each persisted result, and ``rebuild_messages(
    history)`` returns a fresh API view over the given history.
    ``context_stats_fn`` (optional) is the turn's bound
    ``context_window_stats`` result builder (see
    :mod:`chat_engine.context_stats_fn`); without one a stats call
    reports ``error:`` — the turn never reaches dispatch that way.
    ``set_mode(mode)`` (optional) mirrors the executing phase into the
    caller's own state right next to the ``turn_status`` event (the
    turn manager in production); default None mirrors nothing.
    """
    def run_batch(tool_calls):
        """Execute one tool-call batch, mutating ``messages`` in place.

        Every branch below produces a result string for the call it
        is handling; the persistence decision at the bottom of the
        loop keys on ``parks`` (set in the park branch only).
        """
        # Parking: when the assistant message carries a parkable tool
        # call (see :mod:`ralphman.chat_engine.park`), the turn parks
        # after this message: the call is executed (its subscription
        # registers) but its result is NOT appended and no further
        # model call runs. The turn completes normally; the waiting
        # state is the dangling call in the persisted history. The
        # delivery appends the real tool result against the original
        # call_id when the call fires, then starts the resume turn.
        parked = False  # set when ANY parkable call actually parks
        # Cancel persistence: the call ids of this batch already
        # answered by a persisted result. The cancel checks below (the
        # between-calls check and the in-flight tool's cancel_check)
        # raise TurnCancelled from arbitrary points; on the way out
        # every announced call without a result is interrupted — the
        # cancel path persists a placeholder for each so the stored
        # transcript never keeps a dangling announcement.
        executed_ids: set = set()
        # Pre-execution duplicate-watch scan: a watch call that
        # duplicates a pending subscription (same chat + target +
        # condition), or an earlier watch call in this very batch,
        # rejects the WHOLE batch before anything executes — every
        # call gets an error result and the turn continues, so the
        # model can retry. Absorbing duplicates silently is not an
        # option: the duplicate call's id would never be stored
        # anywhere, and when the subscription fires the delivery
        # answers only the original call — the duplicate dangles in
        # the persisted history forever, making every later dispatch
        # of this chat malformed.
        rejection = scan_duplicate_watch_calls(
            tool_calls, chat_id=chat_id,
            board_path=(tool_kwargs_fn(tool_calls[0]["id"])
                        if tool_calls else {}).get("board_path"))
        if rejection:
            logger.warning(
                "chat %s: tool batch rejected before execution "
                "(duplicate watch registration): %s", chat_id,
                rejection)
            for call in tool_calls:
                call_id = call.get("id")
                if not call_id:
                    continue
                tool_message = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": rejection,
                }
                messages.append(tool_message)
                executed_ids.add(call_id)
                add_message("tool", rejection, tool_call_id=call_id)
            refresh_history()
            return {}
        # The compact mode this batch runs under (resolved once per
        # batch from the turn's settings): strip mode appends the
        # post-compact nudge after a successful compact (see below).
        compact_mode = resolve_compact_mode(settings)

        def _cancel(exc=None):
            """Raise TurnCancelled carrying this batch's cancel context.

            ``exc`` is a pre-built exception (e.g. the in-flight
            cancel's own message) whose cancel context is filled in
            from this batch; without one, a plain turn-cancelled
            exception is raised. The ``turn_cancelled`` event is
            published here exactly as it always was (the loop-top
            cancel check lived inside this module before the batch
            executor was extracted): a duplicate event when the
            in-flight cancel lands while one was already published
            is a pre-existing property of that path, and the
            transcript order is unaffected either way.
            """
            emit("turn_cancelled", {"chatId": chat_id})
            if exc is not None:
                exc.announced = tool_calls
                exc.executed_ids = set(executed_ids)
                raise exc
            raise _TurnCancelled(
                "Turn cancelled.",
                announced=tool_calls,
                executed_ids=executed_ids)

        for call in tool_calls:
            if should_cancel():
                _cancel()
            call_id = call.get("id")
            name = call.get("function", {}).get("name", "")
            if name == _CONTEXT_WINDOW_STATS_TOOL_NAME:
                # Read-only stats: no workspace scope, no side
                # effects.
                if context_stats_fn is None:
                    result = ("error: context stats are unavailable "
                              "for this turn")
                else:
                    result = context_stats_fn()
                tool_message = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": result,
                }
                messages.append(tool_message)
                executed_ids.add(call_id)
                add_message("tool", result, tool_call_id=call_id)
                refresh_history()
                continue
            # The image payloads for this call's outcome (reset per
            # call: the append/persist below consumes them).
            images = None
            # Whether this call parked the turn: a parkable call
            # parks ONLY when it executed and yielded a real result.
            # An ``error:`` result does not park — the turn
            # continues with the result persisted. Otherwise the
            # call would dangle forever: a parked
            # call's result is never persisted (it arrives from the
            # delivery against the call_id), so a spawn that failed
            # at dispatch time would leave the chat parked on a
            # delivery that can never come.
            parks = False
            raw_arguments = call.get("function", {}).get("arguments") or "{}"
            try:
                arguments = json.loads(raw_arguments)
                if not isinstance(arguments, dict):
                    raise ValueError("arguments must be a JSON object")
            except (json.JSONDecodeError, ValueError) as exc:
                result = "error: tool arguments are not valid JSON: %s" % exc
            else:
                # The client placeholder's "executing" phase
                # event, fired per executed call at the dispatch
                # site: an "executing" status means the tool is
                # about to run. The stats call never executes, so
                # it carries no executing label (mirrors the loop
                # engine's goal_phase semantics).
                emit("turn_status", {"chatId": chat_id,
                                     "mode": "executing"})
                if set_mode is not None:
                    set_mode("executing")
                # The in-flight cancel: a tool that observes the
                # cancel check (run_command kills its subprocess
                # tree) polls it from deep inside execution; the
                # check returning True is the signal for the tool
                # to kill its subprocess and unwind. The poll
                # mirrors ``should_cancel`` exactly, except that
                # a True answer additionally raises from the tool's
                # frame as the engine's TurnCancelled carrying
                # what was announced and what already ran — the
                # tool cannot persist the batch's context itself,
                # so the exception must ride out through the
                # batch's cancel handler.
                def _inflight_cancel():
                    if should_cancel():
                        _cancel(_TurnCancelled(
                            "Tool cancelled mid-execution."))
                    return False

                try:
                    outcome = _execute_tool(
                        name, arguments,
                        workspace=workspace, shell=shell,
                        shell_kind=shell_kind,
                        timeout=command_timeout,
                        max_output=max_output,
                        cancel_check=_inflight_cancel,
                        **tool_kwargs_fn(call_id),
                    )
                except _TurnCancelled:
                    raise
                except Exception:
                    # The flag may have landed during a tool that
                    # observes cancellation by raising instead of
                    # returning False (e.g. ``asyncio.Cancelled
                    # Error`` under a cooperative shutdown). The
                    # flag is the only cancel trigger: when it is
                    # set, convert the tool's unwind into the
                    # batch's TurnCancelled so the cancel path
                    # persists the batch context; any other tool
                    # failure rides out unchanged.
                    if should_cancel():
                        _cancel(_TurnCancelled(
                            "Tool cancelled mid-execution."))
                    raise

                result = outcome.result
                # The tool's image payloads (currently only
                # ``read_image`` produces them) ride alongside
                # the text result — when this provider's dialect
                # accepts tool-result images. Otherwise the
                # images are dropped from both the API view and
                # the persisted message (debug-logged: the drop
                # is deliberate, never silent).
                images = outcome.images
                if images and not tool_result_images:
                    logger.debug(
                        "provider %r does not accept tool-result "
                        "images; dropping %d image(s) from the "
                        "result of %s",
                        settings.get("provider"), len(images), name)
                    images = None
            # A successful compact tool call records a compaction.
            # The result is persisted BEFORE the API-view rebuild so
            # the rebuild (which reads the store) already carries it:
            # the next model call then sees the stripped conversation
            # WITH the compact result anchoring the summary - no
            # orphaned compact ``tool_calls`` entry. The stored
            # transcript is untouched - only the in-memory API view
            # changes.
            if name == "compact" and not result.startswith("error:"):
                executed_ids.add(call_id)
                if images:
                    add_message("tool", result, tool_call_id=call_id,
                                attachments=images)
                else:
                    add_message("tool", result, tool_call_id=call_id)
                refresh_history()
                state_box["compactions"] = _load_compactions(store, chat_id)
                history = store.list_messages(chat_id)
                messages[:] = rebuild_messages(history)
                # Strip mode is the only mode that surgically drops the
                # assistant's own tool_calls entries from the API view:
                # the rebuilt transcript reads as action-less narration,
                # and a small model pattern-completes that register
                # instead of acting. One ephemeral user-role nudge —
                # in-memory only, never persisted, never a stored
                # ``message`` event (a synthetic "continue" message next
                # to a stripped turn would itself be a corrupting
                # exemplar) — nudges the next model call to keep working
                # with tool calls. Placeholder/truncate keep the rows in
                # place, so their register is not corrupted.
                if compact_mode == COMPACT_MODE_STRIP:
                    messages.append({
                        "role": "user",
                        "content": POST_COMPACT_NUDGE_TEXT,
                    })
                    emit("post_compact_nudge", {"chatId": chat_id})
                # The compact result is already persisted and in the
                # rebuilt view; skip the generic append/persist/refresh
                # below for this call.
                continue
            elif is_parkable_tool(name) and not result.startswith("error:"):
                # Parked: the parkable call stays dangling in the
                # persisted history; no tool result is appended
                # (neither to the API view nor to the store). The real
                # result arrives from the delivery against this same
                # call_id when the call fires. An ``error:`` result
                # does NOT park (no delivery can arrive for it) — it
                # falls through to the generic persist below and the
                # turn continues.
                parks = parked = True
            else:
                tool_message = {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": result,
                }
                if images:
                    tool_message["attachments"] = images
                messages.append(tool_message)
            # Every non-parking result is appended to the API view and
            # persisted like any other message (a parked call's result
            # is not persisted - see the park branch above). A parkable
            # call that came back as an ``error:`` result does not
            # park: its result is persisted here and the turn
            # continues.
            if not parks:
                executed_ids.add(call_id)
                if images:
                    add_message("tool", result, tool_call_id=call_id,
                                attachments=images)
                else:
                    add_message("tool", result, tool_call_id=call_id)
            # Refresh the turn's history after every tool result is
            # persisted so the loop's next nudge check sees the
            # freshly stored tool result (the turn-start history
            # would miss it and wrongly report nothing compactable).
            # Cheap: the compact branch above already does the same.
            refresh_history()
        if parked:
            return {"parked": True}
        return {}

    return run_batch
