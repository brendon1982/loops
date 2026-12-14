#!/usr/bin/env python3
"""Chat engine: runs a chat turn against the OpenAI-compatible API.

The chat uses the chat tool registry (``tools.chat_registry``) and the
same API settings (base URL, model) as the loop, read from the loop
settings file. The API key comes from the environment, exactly like the
loop (``RALPH_API_KEY`` / ``OPENAI_API_KEY``).

Prompt constants and message building live in
:mod:`ralphman.chat_engine.context`; the tool-callable factories and
compaction helpers live in :mod:`ralphman.chat_engine.tools_fn`.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

# The Ralph loop package and the tools registries live in the workspace root
# (the parent of ralphman/); make them importable when the server runs.
# ``chat_engine/`` is one level deeper than the former single module, so the
# workspace root is three levels up from this file.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from .context import (
    CHAT_DUPLICATE_BLOCK_AT,
    CHAT_DUPLICATE_STOP_AT_DEFAULT,
    CHAT_DUPLICATE_WARN_AT,
    STOPPED_DUPLICATE_REPLY,
    TurnCancelled,
    api_key_from_env,
    build_chat_messages,
    is_watch_tool,
    resolve_chat_context,
)
from .tools_fn import (
    _compact_nudge_text,
    _compactable_tool_call_ids,
    _emit_context_usage,
    _load_compactions,
    _make_chat_rename_fn,
    _make_compact_fn,
)

from shared.context_pressure import NudgeDecision

from tools.chat_registry import TOOLS as _CHAT_TOOL_SPECS

logger = logging.getLogger("ralphman.chat_engine.turn")

def run_chat_turn(*, store, chat_id: str, user_text: str, settings: dict,
                  workspace, shell, shell_kind: str, command_timeout: float,
                  max_output: int, api_key: str = None,
                  chat_fn=None, emit=None, should_cancel=None,
                  duplicate_stop_at: int = CHAT_DUPLICATE_STOP_AT_DEFAULT,
                  max_tokens: int = None,
                  poll_interval: float = None,
                  kill_grace_timeout: float = None,
                  taskkill_timeout: float = None,
                  max_write_size: int = None,
                  max_edit_hunks: int = None,
                  read_image_max_size: int = None,
                  query_limit: int = None,
                  search_limit: int = None,
                  search_skip_dirs: list = None,
                  search_context_lines: int = None,
                  search_max_matches: int = None,
                  search_line_max_chars: int = None,
                  user_attachments: list = None) -> dict:
    """Run one chat turn: user message, model turns, tool execution.

    ``chat_fn`` defaults to ``shared.api_router.chat`` and is called with
    the provider-gated tool list from ``tools.chat_registry.tools_for``
    (core + board tools; capability-gated tools like ``read_image`` appear
    only when the provider supports them). It can be replaced in tests.
    Returns the
    assistant reply text.

    ``emit(event_type, payload)`` is called for every lifecycle event
    (``turn_started``, ``message``, ``turn_completed``, ``turn_cancelled``,
    ``turn_error``) plus ``duplicate_warning`` / ``duplicate_blocked`` when
    the duplicate ladder trips; ``message`` events carry the stored message
    (with its ``seq``). ``should_cancel()`` is checked at the loop top and
    between tool calls; when it returns True the turn stops and raises
    :class:`TurnCancelled`. A ``cancel_check`` callable is passed to tool
    execution so in-flight ``run_command`` subprocesses are killed.

    Repeated identical tool calls within one turn are detected by the
    duplicate ladder (warn at 2, block at 3, stop at ``duplicate_stop_at``,
    default 8). Duplicate state is per-turn only: the same command in a
    later turn is never blocked.
    """
    from functools import partial

    from shared import api_router
    workspace = Path(workspace)
    from tools.chat_registry import tools_for, execute_tool, tool_metadata
    from shared.duplicates import (
        ACTION_BLOCK,
        ACTION_STOP,
        ACTION_WARN,
        DuplicateState,
        DuplicateThresholds,
        command_key,
        evaluate_call,
    )
    from shared.provider_capabilities import capabilities_for
    from shared.normalization import normalize_tool_result
    from shared.prompts import chat_reflection_message

    if chat_fn is None:
        # Provider-aware dispatch: the ``provider`` setting selects the
        # client (openai-compatible or anthropic); missing/unknown values
        # fall back to the openai-compatible client.
        chat_fn = partial(api_router.chat,
                          provider=settings.get("provider"))

    thresholds = DuplicateThresholds(
        warn_at=CHAT_DUPLICATE_WARN_AT,
        block_at=CHAT_DUPLICATE_BLOCK_AT,
        stop_at=int(duplicate_stop_at),
    )
    # Per-turn scope: never persist duplicate state across turns.
    # Whether this provider's dialect accepts images in tool results.
    # When off, any image payload a tool produced is dropped from both
    # the API view and the persisted message (with a debug log — the
    # drop is deliberate, not silent).
    provider_caps = capabilities_for(settings.get("provider"))
    tool_result_images = provider_caps.tool_result_images
    # The chat tool list is provider-gated: ``read_image`` is offered
    # only when the provider accepts images in tool results.
    chat_tools = tools_for(provider_caps)

    duplicate_states: dict = {}
    if api_key is None:
        api_key = api_key_from_env()
    if emit is None:
        emit = lambda event_type, payload: None  # noqa: E731
    if should_cancel is None:
        should_cancel = lambda: False  # noqa: E731

    def _add(role, content, **kwargs):
        """Persist one message and emit it as a ``message`` event.

        The event payload wraps the stored message with its ``chatId`` so
        subscribers of the shared stream can tell which chat it belongs to.
        """
        message = store.add_message(chat_id, role, content, **kwargs)
        emit("message", dict(message, chatId=chat_id))
        return message

    base_url = str(settings.get("baseUrl", "")).rstrip("/")
    # An empty model is fine: ``shared.api_client.chat`` resolves the
    # endpoint's first model (cached per base_url) and raises
    # ``ModelResolutionError`` when none is available.
    model = str(settings.get("model") or "")

    emit("turn_started", {"chatId": chat_id})
    history = store.list_messages(chat_id)
    if user_text is not None:
        # Watch parking: a chat with a dangling watch call is parked — the
        # user path is blocked upstream (``chat_api.send_chat_message``
        # rejects while a watch is pending), so no placeholder is ever
        # needed here. A resume turn runs from the persisted history
        # only: the dispatcher-appended result is already stored, no
        # user text is appended.
        _add("user", user_text, attachments=user_attachments)
        history = store.list_messages(chat_id)
    # Inject the current chat's title and id into the system
    # message so the agent knows its own name without any tool call.
    chat_context = resolve_chat_context(store, chat_id)
    # Goal F3: the API view is built from the stored history minus the
    # compacted tool results. The compaction list is loaded at turn
    # start and refreshed after every successful compact tool call so a
    # mid-turn compaction takes effect on the next model call.
    compactions = _load_compactions(store, chat_id)
    messages = build_chat_messages(
        history, settings, chat_context=chat_context,
        compactions=compactions, strip_compacted=True,
        workspace=workspace, tool_specs=_CHAT_TOOL_SPECS)

    # Goal F4: context-pressure nudge state, driven by the shared
    # nudge-decision helper: it tracks the last known percent (from the
    # most recent model call that carried usable usage), enforces the
    # ``compactAtPercent`` threshold, and keeps the nudge to at most
    # once per turn.
    nudge_decision = NudgeDecision()

    reply = ""
    # The chat does not limit how many tool-call rounds a turn may take:
    # the loop keeps running until the model returns a reply without tool
    # calls. Repeated identical calls are handled by the duplicate ladder
    # (warn -> block -> reflect -> stop at the configured threshold).
    while True:
        if should_cancel():
            emit("turn_cancelled", {"chatId": chat_id})
            raise TurnCancelled("Turn cancelled.")
        # Goal F4: before each model call, nudge the model toward the
        # compact tool when the last known context pressure reached the
        # ``compactAtPercent`` threshold. At most once per turn, and
        # skipped entirely when nothing is compactable (no tool results
        # at all, or every one already compacted). The nudge is advisory: it
        # is injected as a user-style message into the API list and the
        # transcript (so the user sees why); the model decides whether
        # to compact. The engine never force-compacts.
        if (_compactable_tool_call_ids(history, compactions)
                and nudge_decision.should_nudge(history, settings)):
            # The chat supplies its own compactability rule and its own
            # wording (the shared helper's generic text points at
            # dropping tool results, which is not the chat's contract);
            # the shared helper owns the guard, threshold, and tracking.
            nudge_text = _compact_nudge_text(nudge_decision.last_percent)
            messages.append({"role": "user", "content": nudge_text})
            _add("user", nudge_text)
        chat_kwargs = {}
        if max_tokens is not None:
            chat_kwargs["max_tokens"] = max_tokens
        message = chat_fn(base_url, api_key, model, messages,
                          tools=chat_tools, **chat_kwargs)
        content = (message.get("content") or "").strip()
        tool_calls = message.get("tool_calls") or []
        # The model call may carry token usage.
        # Persist it on the assistant message when present; when absent
        # (or None) store nothing — no empty dict.
        usage = message.get("usage") or None
        # Publish the usage over the chat's bus channel so the
        # UI can show context pressure. The percent is computed here so
        # the UI stays dumb. When usage is unknown (fake clients,
        # endpoints that omit it) nothing is emitted — never zeros.
        # Goal F4: remember the percent for the next call's nudge check.
        # The percent is computed from this call's fresh usage, so after
        # a mid-turn compaction the next call's usage (and the meter)
        # reflects the stripped conversation - the meter recovers.
        nudge_decision.observe(usage, settings.get("contextWindow"))
        _emit_context_usage(emit, chat_id, usage, settings)
        if tool_calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            })
            _add("assistant", content, tool_calls=tool_calls, usage=usage)
            blocked_commands: list = []
            blocked_targets: list = []
            stop_requested = False
            # Watch parking: watch parking. When the assistant message
            # carries watch tool calls, the turn parks after this
            # message: the watch calls are executed (the subscription
            # is registered) but their results are NOT appended and no
            # further model call runs. The turn completes normally;
            # the waiting state is the dangling watch call in the
            # persisted history. The dispatcher appends the real tool
            # result against the original call_id when the watch
            # fires, then starts the resume turn.
            parked = False
            for call in tool_calls:
                if should_cancel():
                    emit("turn_cancelled", {"chatId": chat_id})
                    raise TurnCancelled("Turn cancelled.")
                call_id = call.get("id")
                name = call.get("function", {}).get("name", "")
                # The image payloads for this call's outcome (reset per
                # call: the append/persist below consumes them).
                images = None
                if is_watch_tool(name):
                    parked = True
                raw_arguments = call.get("function", {}).get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("arguments must be a JSON object")
                except (json.JSONDecodeError, ValueError) as exc:
                    result = "error: tool arguments are not valid JSON: %s" % exc
                else:
                    try:
                        metadata = tool_metadata(name, arguments)
                        label = metadata.get("label", name)
                    except Exception:  # noqa: BLE001 - label is cosmetic
                        metadata = {}
                        label = name
                    key = command_key(name, arguments,
                                      shell_kind=shell_kind)
                    state = duplicate_states.get(key)
                    decision = evaluate_call(state, thresholds=thresholds)
                    if decision.action in (ACTION_BLOCK, ACTION_STOP):
                        # Do not execute the tool; mirror the loop's wording.
                        result = decision.block_text + (
                            f"intent: {key}\n"
                            f"command: {label}"
                        )
                        emit("duplicate_blocked", {
                            "chatId": chat_id,
                            "command": label,
                            "intent": key,
                            "count": decision.count,
                        })
                        if decision.action == ACTION_STOP:
                            stop_requested = True
                        else:
                            state.blocked_count += 1
                            duplicate_states[key] = state
                            blocked_commands.append(label)
                            # The ladder knows the target file from the
                            # call arguments; carry it into the
                            # reflection so it can name the concrete
                            # better action (goal: tool-aware
                            # reflection).
                            blocked_targets.append(
                                str(metadata.get("path") or "") or None)
                    else:
                        tool_kwargs = {}
                        # Chat context for the ``chat_rename`` tool
                        #: the current chat id plus the rename
                        # callable built from this turn's store and the
                        # shared rename helper, so the rename
                        # publishes ``chat_updated`` like every other
                        # rename path. Other tools ignore both kwargs.
                        tool_kwargs["chat_id"] = chat_id
                        # Dispatch context for the watch tools: the
                        # model's per-call id, recorded on the
                        # subscription row so the delivery replay can
                        # find the notification result in the chat.
                        # Other tools ignore the kwarg.
                        tool_kwargs["tool_call_id"] = call_id
                        tool_kwargs["chat_rename_fn"] = (
                            _make_chat_rename_fn(store, chat_id))
                        # Chat context for the ``compact`` tool (goal
                        # C1): the callable built per turn from this
                        # turn's store — it collects every eligible
                        # tool-result id (all not yet compacted) and
                        # records the compaction via goal F1's API.
                        # Other tools ignore the kwarg.
                        tool_kwargs["compact_fn"] = (
                            _make_compact_fn(store, chat_id))
                        if poll_interval is not None:
                            tool_kwargs["poll_interval"] = poll_interval
                        if kill_grace_timeout is not None:
                            tool_kwargs["kill_grace_timeout"] = kill_grace_timeout
                        if taskkill_timeout is not None:
                            tool_kwargs["taskkill_timeout"] = taskkill_timeout
                        if max_write_size is not None:
                            tool_kwargs["max_write_size"] = max_write_size
                        if max_edit_hunks is not None:
                            tool_kwargs["max_hunks"] = max_edit_hunks
                        if read_image_max_size is not None:
                            tool_kwargs["read_image_max_size"] = (
                                read_image_max_size)
                        if query_limit is not None:
                            tool_kwargs["query_limit"] = query_limit
                        if search_limit is not None:
                            tool_kwargs["search_limit"] = search_limit
                        if search_skip_dirs is not None:
                            tool_kwargs["search_skip_dirs"] = search_skip_dirs
                        if search_context_lines is not None:
                            tool_kwargs["search_context_lines"] = (
                                search_context_lines)
                        if search_max_matches is not None:
                            tool_kwargs["search_max_matches"] = (
                                search_max_matches)
                        if search_line_max_chars is not None:
                            tool_kwargs["search_line_max_chars"] = (
                                search_line_max_chars)
                        outcome = execute_tool(
                            name,
                            arguments,
                            workspace=workspace,
                            shell=shell,
                            shell_kind=shell_kind,
                            timeout=command_timeout,
                            max_output=max_output,
                            cancel_check=should_cancel,
                            **tool_kwargs,
                        )
                        result = outcome.result
                        # The tool's image payloads (currently only
                        # ``read_image`` produces them) ride alongside
                        # the text result — when this provider's dialect
                        # accepts tool-result images. Otherwise the
                        # images are dropped from the API view and the
                        # persisted message (debug-logged: the drop is
                        # deliberate, never silent).
                        images = outcome.images
                        if images and not tool_result_images:
                            logger.debug(
                                "provider %r does not accept tool-result "
                                "images; dropping %d image(s) from the "
                                "result of %s",
                                settings.get("provider"), len(images), name)
                            images = None
                        normalized = normalize_tool_result(result)
                        if state is None or normalized != state.last_result:
                            state = DuplicateState(last_result=normalized)
                        else:
                            state.same_count += 1
                            state.blocked_count = 0
                        duplicate_states[key] = state
                        if decision.action == ACTION_WARN:
                            result += decision.warning
                            emit("duplicate_warning", {
                                "chatId": chat_id,
                                "command": label,
                                "intent": key,
                                "count": state.same_count,
                            })
                # Goal F3: a successful compact tool call records a
                # compaction; refresh the turn's compaction list and
                # rebuild the API message list from the store so the
                # next model call sees the stripped conversation with
                # the summary anchored. The stored transcript is
                # untouched - only the in-memory API view changes.
                if name == "compact" and not result.startswith("error:"):
                    compactions = _load_compactions(store, chat_id)
                    history = store.list_messages(chat_id)
                    messages = build_chat_messages(
                        history, settings, chat_context=chat_context,
                        compactions=compactions, strip_compacted=True,
                        workspace=workspace, tool_specs=_CHAT_TOOL_SPECS)
                elif is_watch_tool(name):
                    # Watch parking: park — the watch call stays dangling in
                    # the persisted history; no tool result is appended
                    # (neither to the API view nor to the store). The
                    # real result arrives from the dispatcher against
                    # this same call_id when the watch fires.
                    pass
                else:
                    tool_message = {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": result,
                    }
                    if images:
                        tool_message["attachments"] = images
                    messages.append(tool_message)
                # The compact result is a normal tool result and is
                # persisted like any other; the API view rebuild above
                # reads the store before the result lands, so the
                # compact result reaches the model on the next turn's
                # build (the compact call's own result is never
                # stripped).
                if not is_watch_tool(name):
                    if images:
                        _add("tool", result, tool_call_id=call_id,
                             attachments=images)
                    else:
                        _add("tool", result, tool_call_id=call_id)
                # Goal F4: refresh the turn's history after every tool
                # result is persisted so the next iteration's nudge check
                # sees the freshly stored tool result (the turn-start
                # history would miss it and wrongly report nothing
                # compactable). Cheap: the compact branch above already
                # does the same.
                history = store.list_messages(chat_id)
            if stop_requested:
                # The ladder hit the chat stop threshold: end the turn with
                # an explanatory message instead of looping forever.
                reply = STOPPED_DUPLICATE_REPLY
                _add("assistant", reply)
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": reply}
            if parked:
                # Watch parking: the turn parked on a watch call — end it
                # without another model call. The waiting state is
                # detectable from the history shape (the dangling watch
                # call); the dispatcher resumes the chat when the watch
                # fires.
                emit("turn_completed", {"chatId": chat_id})
                return {"reply": "", "parked": True}
            if blocked_commands:
                reflection = chat_reflection_message(
                    blocked_commands[0],
                    target=next((t for t in blocked_targets if t), None))
                messages.append({"role": "user", "content": reflection})
                _add("user", reflection)
                reflected = True
            continue
        reply = content
        break

    _add("assistant", reply, usage=usage)
    emit("turn_completed", {"chatId": chat_id})
    return {"reply": reply}
