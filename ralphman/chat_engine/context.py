#!/usr/bin/env python3
"""Chat context: system prompt, message building, and watch resolution.

Holds the prompt constants (:data:`CHAT_SYSTEM_PROMPT`,
:data:`COMPACT_TOOL_NOTE`, ...), the prompt/settings helpers
(:func:`chat_system_prompt`, :func:`api_key_from_env`,
:func:`stripped_tool_call_ids`), the message builder
(:func:`build_chat_messages`), the :class:`TurnCancelled` exception, and
the watch-placeholder / chat-context resolution helpers used by
:mod:`ralphman.chat_engine.turn`.
"""

from __future__ import annotations

import os
import sys

# The workspace root (parent of ``ralphman/``) holds the ``shared/``
# package; make it importable when the module is loaded directly.
_WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, _WORKSPACE_ROOT)

from shared.prompt_files import guidance_sections  # noqa: E402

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
    "tool results and replaces them with your summary."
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


def build_guidance_section(settings: dict = None,
                           workspace=None) -> str | None:
    """Return the ``## Project guidance`` section, or ``None`` when empty.

    Built from the ``promptFiles`` / ``projectGuidanceHint`` settings
    (goal 12). The files are re-read on every call so edits between
    turns take effect immediately. The section is omitted entirely when
    ``promptFiles`` is empty or no listed file exists/is readable.
    """
    settings = settings or {}
    prompt_files = settings.get("promptFiles") or []
    if not prompt_files:
        return None
    if workspace is None:
        try:
            import paths
            workspace = paths.ROOT_DIR
        except Exception:  # noqa: BLE001 - no paths module: no injection
            return None
    try:
        limit = int(settings.get("promptFileLimit") or 8000)
    except (TypeError, ValueError):
        limit = 8000
    sections = guidance_sections(workspace, prompt_files, per_file_cap=limit)
    if not sections:
        return None
    parts = ["## Project guidance"]
    hint = str(settings.get("projectGuidanceHint") or "").strip()
    if hint:
        parts.append(hint)
    for header, content in sections:
        parts.append("### %s" % header)
        parts.append(content.strip())
    return "\n\n".join(parts)


def build_chat_messages(history: list[dict], settings: dict = None,
                        chat_context: str = None, compactions=None,
                        strip_compacted: bool = True,
                        workspace=None) -> list[dict]:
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
    3. Tool results not in any compaction stay with their assistant
       message intact.
    4. The compact tool's own result message (carrying the summary) is
       never stripped: its ``tool_call_id`` is never in the compacted
       set (the compact tool never records its own group), so it keeps
       its assistant message intact by construction.
    """
    system = chat_system_prompt(settings)
    # Goal F4: the compact-tool note rides on every system message, even
    # a user-configured prompt, so the model always knows the tool
    # exists (the user-initiated "compact this conversation" path).
    system = system + "\n\n" + COMPACT_TOOL_NOTE
    # Goal 12: the project-guidance section rides on every system
    # message, even a user-configured prompt, and is re-read every turn
    # (same freshness as the compact note). Omitted when empty.
    guidance = build_guidance_section(settings, workspace=workspace)
    if guidance is not None:
        system = system + "\n\n" + guidance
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
