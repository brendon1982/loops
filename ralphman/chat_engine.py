#!/usr/bin/env python3
"""Chat engine: runs a chat turn against the OpenAI-compatible API.

The chat uses the chat tool registry (``tools.chat_registry``) and the
same API settings (base URL, model) as the loop, read from the loop
settings file. The API key comes from the environment, exactly like the
loop (``RALPH_API_KEY`` / ``OPENAI_API_KEY``).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# The Ralph loop package and the tools registries live in the workspace root
# (the parent of ralphman/); make them importable when the server runs.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

CHAT_SYSTEM_PROMPT = (
    "You are a helpful assistant in the RalphMan chat. You have tools "
    "for running commands, reading and editing files, searching files "
    "for patterns, managing the shared task board, and inspecting loop "
    "runs. Use them when they help answer the user. For locating code, "
    "prefer the file-search tool with context lines instead of grep/sed "
    "chains; after 2-3 searches for the same concept, stop searching and "
    "read the likely region directly. The current chat's title is "
    "provided in the system context; use the chat_rename tool to rename "
    "it when the user asks."
)

#: The compact-tool note (goal F4), appended to the system prompt after
#: the configured/default prompt so the model always knows the compact
#: tool exists - even when ``chatSystemPrompt`` is user-configured.
COMPACT_TOOL_NOTE = (
    "A compact tool is available for managing context: when the user "
    "asks to compact the conversation, or when a context-pressure "
    "nudge arrives, call it with a short summary. It drops all prior "
    "tool results (the most recent ones are kept) and replaces them "
    "with your summary."
)

#: The context-pressure nudge (goal F4). Injected as a user-style message
#: when the last known context usage reaches ``compactAtPercent`` of the
#: window and something is compactable. Advisory only: the model decides
#: whether to call the compact tool; the engine never force-compacts.
COMPACT_NUDGE_TEXT = (
    "Context is at {percent}% of the window. Call the compact tool to "
    "summarize and drop old tool results before continuing."
)

#: Fallback threshold when the ``compactAtPercent`` setting is missing or
#: invalid (the engine reads settings dicts that tests build by hand).
COMPACT_AT_PERCENT_DEFAULT = 80

# Chat duplicate ladder: warn/block match the loop, but the stop count is
# much higher so a user who legitimately repeats a command is not cut off.
CHAT_DUPLICATE_WARN_AT = 2
CHAT_DUPLICATE_BLOCK_AT = 3
CHAT_DUPLICATE_STOP_AT_DEFAULT = 8

STOPPED_DUPLICATE_REPLY = (
    "I stopped this turn because the same tool call kept returning the "
    "same result and was blocked repeatedly. Please rephrase the request "
    "or tell me what you expected, and I will try a different approach."
)


def chat_system_prompt(settings: dict) -> str:
    """Return the system prompt for a chat turn.

    The prompt comes from the ``chatSystemPrompt`` setting; when the setting
    is missing or blank the built-in default is used instead.
    """
    prompt = str((settings or {}).get("chatSystemPrompt") or "").strip()
    return prompt or CHAT_SYSTEM_PROMPT

def api_key_from_env() -> str:
    """Same environment lookup the Ralph loop uses."""
    return os.environ.get("RALPH_API_KEY") or os.environ.get("OPENAI_API_KEY", "")


def stripped_tool_call_ids(compactions) -> set:
    """Return the set of tool-call ids marked compacted by ``compactions``.

    ``compactions`` is the list of recorded compactions from
    :meth:`chats.ChatStore.list_compactions` (each a dict with a
    ``tool_call_ids`` list). Missing/empty input yields an empty set;
    malformed entries are skipped defensively.
    """
    ids = set()
    for compaction in compactions or []:
        try:
            tool_call_ids = compaction.get("tool_call_ids") or []
        except AttributeError:
            continue
        ids.update(str(t) for t in tool_call_ids)
    return ids


def build_chat_messages(history: list[dict], settings: dict = None,
                        chat_context: str = None, compactions=None,
                        strip_compacted: bool = True) -> list[dict]:
    """Convert stored chat messages into API messages (system first).

    The system prompt is taken from the ``chatSystemPrompt`` setting (via
    :func:`chat_system_prompt`), so every new turn - including the first
    turn of a brand-new chat - flows the configured prompt to the model.

    ``chat_context`` is an optional extra line appended to the system
    message (goal 5: the current chat's title and id). The classifier
    reuses this function without it, so its trimmed history is unaffected.

    ``compactions`` (goal F1) is the optional list of recorded compactions
    (see :meth:`chats.ChatStore.list_compactions`). Goal F3 turned the
    identification into behaviour; goal C2 simplified it for
    all-or-nothing compaction: with ``strip_compacted`` on (the default)
    tool messages whose ``tool_call_id`` is in the compacted set are
    dropped from the API view, and the assistant messages whose
    ``tool_calls`` arrays become empty as a result are omitted too
    (unless they carry non-empty content). The stored transcript is
    never touched.

    Group rules (goal C2):

    1. A stripped tool result's message is omitted from the API list.
    2. An assistant message whose ``tool_calls`` entries all point at
       stripped results loses those entries; when the array empties and
       the message's content is empty, the whole message is omitted.
       With all-or-nothing compaction (goal C1) this is the common
       case: one compaction covers every eligible group, so the
       "partially stripped" case does not arise in practice. The
       array is still edited down defensively when a recorded
       compaction covers only some of an assistant message's calls,
       so the API list stays group-consistent (the hard constraint:
       OpenAI-compatible endpoints reject orphan tool messages or
       orphan ``tool_calls`` entries).
    3. The most recent tool-result group (not in any compaction) stays
       with its assistant message intact.
    4. The compact tool's own result message (carrying the summary) is
       never stripped: its ``tool_call_id`` is never in the compacted
       set (the compact tool refuses to compact its own group), so it
       keeps its assistant message intact by construction.
    """
    system = chat_system_prompt(settings)
    # Goal F4: the compact-tool note rides on every system message, even
    # a user-configured prompt, so the model always knows the tool
    # exists (the user-initiated "compact this conversation" path).
    system = system + "\n\n" + COMPACT_TOOL_NOTE
    if chat_context:
        system = system + "\n\n" + chat_context
    messages = [{"role": "system", "content": system}]
    compacted = (stripped_tool_call_ids(compactions)
                 if strip_compacted and compactions else set())
    if not compacted:
        # No compactions: the plain path, unchanged from before goal F3.
        for message in history:
            entry = {"role": message["role"],
                     "content": message.get("content") or ""}
            if message.get("tool_calls"):
                entry["tool_calls"] = message["tool_calls"]
            if message.get("tool_call_id"):
                entry["tool_call_id"] = message["tool_call_id"]
            messages.append(entry)
        return messages

    def _is_stripped(message) -> bool:
        """True when this stored tool result was compacted away."""
        tool_call_id = message.get("tool_call_id")
        return (message.get("role") == "tool"
                and tool_call_id is not None
                and str(tool_call_id) in compacted)

    def _surviving_calls(message) -> list:
        """The assistant message's tool_calls minus the stripped ones."""
        calls = message.get("tool_calls") or []
        return [call for call in calls
                if str(call.get("id")) not in compacted]

    for message in history:
        if _is_stripped(message):
            # Rule 1: the compacted tool result is omitted entirely.
            continue
        if message.get("role") == "assistant" and message.get("tool_calls"):
            survivors = _surviving_calls(message)
            if not survivors:
                # Rule 2: every call's result was stripped. Drop the
                # whole message when its content is empty; keep it as a
                # plain message otherwise (content still matters).
                if not (message.get("content") or "").strip():
                    continue
                messages.append({"role": "assistant",
                                 "content": message.get("content") or ""})
                continue
            entry = {"role": "assistant",
                     "content": message.get("content") or ""}
            if len(survivors) == len(message["tool_calls"]):
                entry["tool_calls"] = message["tool_calls"]
            else:
                # Rule 3: edit the array down to the survivors.
                entry["tool_calls"] = survivors
            messages.append(entry)
            continue
        entry = {"role": message["role"],
                 "content": message.get("content") or ""}
        if message.get("tool_calls"):
            entry["tool_calls"] = message["tool_calls"]
        if message.get("tool_call_id"):
            entry["tool_call_id"] = message["tool_call_id"]
        messages.append(entry)
    return messages


class TurnCancelled(Exception):
    """Raised inside :func:`run_chat_turn` when the turn is cancelled."""


def _watch_subscription_for_chat(board_store, chat_id: str) -> dict | None:
    """Return the chat's oldest pending watch subscription, or ``None``.

    The placeholder-injection lookup (goal 30): a user turn must not
    start while the chat's last assistant message carries a dangling
    watch tool call. The subscription row carries the id, target kind,
    target id and condition the placeholder wording needs. The board
    store is resolved lazily through ``paths`` (tests replace it);
    when the lookup fails (no board store, unreadable table) the
    injection is skipped — a missing placeholder must never break the
    user turn.
    """
    try:
        import paths
        store = paths.get_board_store()
        with store._board() as conn:  # noqa: SLF001 - store seam
            row = conn.execute(
                "SELECT id, target_kind, target_id, condition "
                "FROM watch_subscriptions "
                "WHERE chat_id = ? AND status = 'pending' "
                "ORDER BY id LIMIT 1",
                (chat_id,)).fetchone()
    except Exception:  # noqa: BLE001 - no board store: no injection
        return None
    return dict(row) if row is not None else None


def _watch_target_title(board_store, sub: dict) -> str:
    """The watched target's title (best-effort; empty when unreadable)."""
    try:
        if sub["target_kind"] == "goal":
            return str(board_store.get_card(sub["target_id"])["title"])
        return str(board_store.get_feature(sub["target_id"])["title"])
    except Exception:  # noqa: BLE001 - the title is decoration
        return ""


def watch_placeholder_text(sub: dict, title: str = "") -> str:
    """The settled placeholder wording (goal 30, item 3).

    The final sentence matters: without it the model may helpfully
    re-register the same watch during the user turn, creating a
    duplicate subscription for one intent.
    """
    return (
        'watch pending: subscription #%s (%s "%s", waiting for %s) has '
        "not been satisfied yet — there is no result. The user's message "
        "below is unrelated to this watch; respond to it normally. The "
        "watch result will arrive later as a tool result for a new call. "
        "Do not register this watch again."
        % (sub["id"], sub["target_kind"], title, sub["condition"])
    )


def _dangling_watch_call(history: list[dict]) -> dict | None:
    """The last assistant message's tool call when no result follows it.

    Returns the call dict (with its ``id``) when the *last* assistant
    message in ``history`` carries a ``tool_calls`` entry that has no
    matching ``tool``-role result yet (a dangling watch call), and
    ``None`` otherwise. Only the last assistant message is considered:
    an older dangling call is not the user-path case this goal covers.
    """
    last_assistant = None
    for message in history:
        if message.get("role") == "assistant":
            last_assistant = message
    if not last_assistant or not last_assistant.get("tool_calls"):
        return None
    call = last_assistant["tool_calls"][0]
    call_id = call.get("id")
    if not call_id:
        return None
    for message in history:
        if message.get("role") == "tool" and message.get("tool_call_id") == call_id:
            return None
    return call


def inject_watch_placeholder(store, chat_id: str, history: list[dict]) -> None:
    """Persist a synthetic tool result for a dangling watch call (goal 30).

    When the *last* assistant message in ``history`` carries a dangling
    tool call (no matching result yet) and the chat has a pending watch
    subscription, a synthetic ``tool`` result is appended **immediately
    after that assistant message** — before the user message is added —
    so the hydrated history stays well-formed for strict OpenAI-compatible
    servers (every ``tool_calls`` entry needs its result directly after
    the assistant message carrying the call).

    The placeholder is persisted as a real ``tool`` message (the goal's
    recommendation): the real result arrives later against a *different*
    call_id (the dispatcher's fresh copy), so the pair stays well-formed
    and the history stays honest. ``history`` is mutated in place so the
    caller's subsequent :func:`build_chat_messages` sees the placeholder.
    """
    call = _dangling_watch_call(history)
    if call is None:
        return
    board_store = None
    try:
        import paths
        board_store = paths.get_board_store()
    except Exception:  # noqa: BLE001 - no board store: no injection
        return
    sub = _watch_subscription_for_chat(board_store, chat_id)
    if sub is None:
        return
    text = watch_placeholder_text(sub, _watch_target_title(board_store, sub))
    message = store.add_message(chat_id, "tool", text,
                                tool_call_id=call.get("id"))
    history.append(message)


def resolve_chat_context(store, chat_id: str) -> str:
    """Return the ``Current chat: "<title>" (id: <chat_id>)`` line.

    Resolved per turn from the store so a rename from a previous turn is
    reflected. When the lookup fails (chat vanished mid-turn) the line is
    omitted rather than breaking the turn.
    """
    try:
        chat = store.get_chat(chat_id)
        title = str(chat.get("title") or "").strip()
    except Exception:  # noqa: BLE001 - a vanished chat is not an error
        return ""
    return 'Current chat: "%s" (id: %s)' % (title, chat_id)


def _make_chat_rename_fn(store, chat_id: str):
    """Build the ``chat_rename_fn`` callable for one chat turn.

    The rename goes through goal 1's shared helper
    (``ralphman/chat_api.py::rename_chat``) so the store rename and the
    ``chat_updated`` SSE event cannot drift from the other rename paths.
    The helper resolves the store through ``paths.get_chat_store()``;
    when that global is not this turn's store (tests inject one, or the
    helper is unavailable), the rename falls back to the turn's own
    store plus a direct publish on the chat's bus channel — the same
    two steps the helper performs.
    """
    def rename(title: str) -> dict:
        try:
            import chat_api
            if chat_api.paths.get_chat_store() is store:
                return chat_api.rename_chat(chat_id, title)
        except Exception:  # noqa: BLE001 - fall through to the direct path
            pass
        chat = store.rename_chat(chat_id, title)
        try:
            import events as events_module
            events_module.bus.publish(chat_id, "chat_updated", {
                "chatId": chat["id"],
                "title": chat["title"],
            })
        except Exception:  # noqa: BLE001 - the rename itself succeeded
            pass
        return chat

    return rename


def _make_compact_fn(store, chat_id: str):
    """Build the ``compact_fn`` callable for one chat turn (goal C1).

    The callable ``compact(summary) -> dict`` is all-or-nothing: it
    collects every eligible tool-result id (all stored tool messages
    except the most recent group — the keep-recent guard from goal F2
    stays) and records the compaction through goal F1's store API
    (``ChatStore.record_compaction``). It never deletes or modifies
    stored messages. Raises ``ValueError`` when nothing is compactable
    (the tool turns exceptions into ``error:`` results); on success
    returns the stored record plus a ``stripped_chars`` estimate (the
    character count of the stripped tool results) for the confirmation
    message.
    """
    def compact(summary: str) -> dict:
        messages = store.list_messages(chat_id)
        # Tool results stored in this chat, in chronological order.
        tool_messages = [m for m in messages
                         if m.get("role") == "tool"
                         and m.get("tool_call_id")]
        # Keep-recent guard: the most recent tool-result group (the
        # current turn's in-flight results) survives — the model may
        # still need them. A group is a maximal run of tool messages
        # sharing one tool_call_id (the same id can legitimately appear
        # in consecutive results, e.g. a watch placeholder).
        groups = []
        for message in tool_messages:
            if groups and groups[-1][0] == message["tool_call_id"]:
                groups[-1][1].append(message)
            else:
                groups.append((message["tool_call_id"], [message]))
        if len(groups) < 2:
            raise ValueError(
                "nothing to compact: no tool results older than the most "
                "recent group. The current turn's results are kept — you "
                "may still need them.")
        # Every stored tool message outside the most recent group is
        # eligible; ids already compacted are skipped (re-recording
        # them would be a no-op at best).
        try:
            compactions = store.list_compactions(chat_id)
        except Exception:  # noqa: BLE001 - a vanished chat is not our error
            compactions = []
        already = stripped_tool_call_ids(compactions)
        ids = []
        for tool_call_id, group_messages in groups[:-1]:
            if tool_call_id in already:
                continue
            if tool_call_id not in ids:
                ids.append(tool_call_id)
        if not ids:
            raise ValueError(
                "nothing to compact: every older tool result is already "
                "compacted.")
        # Success: record via goal F1's API and estimate the characters
        # the stripped results carried (for the confirmation message).
        stripped_chars = sum(
            len(str(m.get("content") or ""))
            for m in tool_messages if m["tool_call_id"] in set(ids))
        record = store.record_compaction(chat_id, ids, summary)
        record["stripped_chars"] = stripped_chars
        return record

    return compact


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
                  query_limit: int = None,
                  search_limit: int = None,
                  search_skip_dirs: list = None,
                  search_context_lines: int = None,
                  search_max_matches: int = None,
                  search_line_max_chars: int = None) -> dict:
    """Run one chat turn: user message, model turns, tool execution.

    ``chat_fn`` defaults to ``shared.api_client.chat`` and is called with
    ``tools=TOOLS`` from ``tools.chat_registry`` (the full chat tool set,
    core tools plus board tools). It can be replaced in tests. Returns the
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
    from shared.api_client import chat as default_chat_fn
    workspace = Path(workspace)
    from tools.chat_registry import TOOLS, execute_tool, tool_metadata
    from shared.duplicates import (
        ACTION_BLOCK,
        ACTION_STOP,
        ACTION_WARN,
        DuplicateState,
        DuplicateThresholds,
        command_key,
        evaluate_call,
    )
    from shared.normalization import normalize_tool_result
    from shared.prompts import chat_reflection_message

    if chat_fn is None:
        chat_fn = default_chat_fn

    thresholds = DuplicateThresholds(
        warn_at=CHAT_DUPLICATE_WARN_AT,
        block_at=CHAT_DUPLICATE_BLOCK_AT,
        stop_at=int(duplicate_stop_at),
    )
    # Per-turn scope: never persist duplicate state across turns.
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
        # Goal 30: when the last assistant message carries a dangling
        # watch tool call, persist the synthetic placeholder result
        # *before* the user message is appended — the tool result must
        # directly follow its call (strict ordering).
        inject_watch_placeholder(store, chat_id, history)
        # A resume turn (goal 29/30) runs from the persisted history
        # only: the notification pair is already stored, no user text
        # is appended.
        _add("user", user_text)
        # The placeholder was injected against the pre-user history; the
        # model must also see the user message just appended, so refresh
        # the list (the placeholder sits directly before it).
        history = store.list_messages(chat_id)
    # Goal 5: inject the current chat's title and id into the system
    # message so the agent knows its own name without any tool call.
    chat_context = resolve_chat_context(store, chat_id)
    # Goal F3: the API view is built from the stored history minus the
    # compacted tool results. The compaction list is loaded at turn
    # start and refreshed after every successful compact tool call so a
    # mid-turn compaction takes effect on the next model call.
    compactions = _load_compactions(store, chat_id)
    messages = build_chat_messages(
        history, settings, chat_context=chat_context,
        compactions=compactions, strip_compacted=True)

    # Goal F4: context-pressure nudge state. ``last_usage_percent`` is
    # the percent from the most recent model call that carried usage;
    # ``nudge_injected`` keeps the nudge to at most once per turn.
    last_usage_percent = None
    nudge_injected = False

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
        # older than the keep-recent guard). The nudge is advisory: it
        # is injected as a user-style message into the API list and the
        # transcript (so the user sees why); the model decides whether
        # to compact. The engine never force-compacts.
        if (not nudge_injected
                and last_usage_percent is not None
                and last_usage_percent >= _resolve_compact_at_percent(settings)):
            if _compactable_tool_call_ids(history, compactions):
                nudge_text = _compact_nudge_text(last_usage_percent)
                messages.append({"role": "user", "content": nudge_text})
                _add("user", nudge_text)
                nudge_injected = True
        chat_kwargs = {}
        if max_tokens is not None:
            chat_kwargs["max_tokens"] = max_tokens
        message = chat_fn(base_url, api_key, model, messages,
                          tools=TOOLS, **chat_kwargs)
        content = (message.get("content") or "").strip()
        tool_calls = message.get("tool_calls") or []
        # Goal 47: the model call may carry token usage (goal 46).
        # Persist it on the assistant message when present; when absent
        # (or None) store nothing — no empty dict.
        usage = message.get("usage") or None
        # Goal 48: publish the usage over the chat's bus channel so the
        # UI can show context pressure. The percent is computed here so
        # the UI stays dumb. When usage is unknown (fake clients,
        # endpoints that omit it) nothing is emitted — never zeros.
        # Goal F4: remember the percent for the next call's nudge check.
        # The percent is computed from this call's fresh usage, so after
        # a mid-turn compaction the next call's usage (and the meter)
        # reflects the stripped conversation - the meter recovers.
        if usage:
            try:
                _nudge_prompt_tokens = int(usage.get("prompt_tokens"))
            except (TypeError, ValueError):
                _nudge_prompt_tokens = None
            _nudge_window = int(settings.get("contextWindow") or 0)
            if (_nudge_prompt_tokens is not None and _nudge_window >= 1):
                last_usage_percent = round(
                    _nudge_prompt_tokens * 100 / _nudge_window)
        _emit_context_usage(emit, chat_id, usage, settings)
        if tool_calls:
            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            })
            _add("assistant", content, tool_calls=tool_calls, usage=usage)
            blocked_commands: list = []
            stop_requested = False
            for call in tool_calls:
                if should_cancel():
                    emit("turn_cancelled", {"chatId": chat_id})
                    raise TurnCancelled("Turn cancelled.")
                call_id = call.get("id")
                name = call.get("function", {}).get("name", "")
                raw_arguments = call.get("function", {}).get("arguments") or "{}"
                try:
                    arguments = json.loads(raw_arguments)
                    if not isinstance(arguments, dict):
                        raise ValueError("arguments must be a JSON object")
                except (json.JSONDecodeError, ValueError) as exc:
                    result = "error: tool arguments are not valid JSON: %s" % exc
                else:
                    try:
                        label = tool_metadata(name, arguments).get("label", name)
                    except Exception:  # noqa: BLE001 - label is cosmetic
                        label = name
                    key = command_key(name, arguments)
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
                    else:
                        tool_kwargs = {}
                        # Chat context for the ``chat_rename`` tool
                        # (goal 3): the current chat id plus the rename
                        # callable built from this turn's store and the
                        # shared rename helper (goal 1), so the rename
                        # publishes ``chat_updated`` like every other
                        # rename path. Other tools ignore both kwargs.
                        tool_kwargs["chat_id"] = chat_id
                        tool_kwargs["chat_rename_fn"] = (
                            _make_chat_rename_fn(store, chat_id))
                        # Chat context for the ``compact`` tool (goal
                        # C1): the callable built per turn from this
                        # turn's store — it collects every eligible
                        # tool-result id (all but the most recent group)
                        # and records the compaction via goal F1's API.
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
                        compactions=compactions, strip_compacted=True)
                else:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": result,
                    })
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
            if blocked_commands:
                reflection = chat_reflection_message(blocked_commands[0])
                messages.append({"role": "user", "content": reflection})
                _add("user", reflection)
                reflected = True
            continue
        reply = content
        break

    _add("assistant", reply, usage=usage)
    emit("turn_completed", {"chatId": chat_id})
    return {"reply": reply}


def _compactable_tool_call_ids(history: list[dict], compactions) -> list:
    """Return the tool-call ids the compact tool could strip right now.

    Mirrors the compact tool's keep-recent guard (goal F2): the most
    recent tool-result group cannot be selected, so it never counts as
    compactable. Ids already compacted (goal F1's records) are excluded.
    A group is a maximal run of tool messages sharing one tool_call_id.
    """
    already = stripped_tool_call_ids(compactions)
    groups = []
    for message in history:
        if message.get("role") != "tool" or not message.get("tool_call_id"):
            continue
        tool_call_id = str(message["tool_call_id"])
        if groups and groups[-1][0] == tool_call_id:
            groups[-1][1].append(message)
        else:
            groups.append((tool_call_id, [message]))
    if not groups:
        return []
    # The keep-recent guard: the most recent group is excluded. Within
    # the older groups every distinct id is compactable (the compact
    # tool refuses the whole latest group, not individual ids).
    older_ids = []
    for tool_call_id, _messages in groups[:-1]:
        if tool_call_id not in older_ids:
            older_ids.append(tool_call_id)
    return [t for t in older_ids if t not in already]


def _compact_nudge_text(percent: int) -> str:
    """The nudge wording for one percent value (goal F4)."""
    return COMPACT_NUDGE_TEXT.format(percent=percent)


def _resolve_compact_at_percent(settings: dict) -> int:
    """Return the validated ``compactAtPercent`` threshold.

    Falls back to :data:`COMPACT_AT_PERCENT_DEFAULT` when the setting is
    missing or malformed (the engine must never break a turn over a
    settings value; ``ralphman/settings.py`` validates it on save).
    """
    try:
        value = int((settings or {}).get("compactAtPercent"))
    except (TypeError, ValueError):
        return COMPACT_AT_PERCENT_DEFAULT
    if value < 1:
        return COMPACT_AT_PERCENT_DEFAULT
    return value


def _load_compactions(store, chat_id: str) -> list:
    """Return the chat's recorded compactions, or an empty list.

    A vanished chat or an unreadable table must never break a turn:
    the API view simply falls back to the unstripped history.
    """
    try:
        return store.list_compactions(chat_id)
    except Exception:  # noqa: BLE001 - no compactions: no stripping
        return []


def _emit_context_usage(emit, chat_id: str, usage, settings: dict) -> None:
    """Publish a ``context_usage`` event for one model call (goal 48).

    ``usage`` is the raw OpenAI-style usage dict from the model response
    (or None). The event carries the prompt/completion token counts, the
    configured ``contextWindow`` and the rounded ``percent`` of the
    window the prompt fills. When usage is missing or carries no prompt
    token count, nothing is emitted: the UI must never see zeros or
    garbage.
    """
    if not usage:
        return
    try:
        prompt_tokens = int(usage.get("prompt_tokens"))
        completion_tokens = int(usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        return
    context_window = int(settings.get("contextWindow") or 0)
    if context_window < 1:
        return
    percent = round(prompt_tokens * 100 / context_window)
    emit("context_usage", {
        "chatId": chat_id,
        "promptTokens": prompt_tokens,
        "completionTokens": completion_tokens,
        "contextWindow": context_window,
        "percent": percent,
    })
