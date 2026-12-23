#!/usr/bin/env python3
"""Chat engine tool-callable factories and compaction helpers.

Holds the factories that build the per-turn tool callables
(:func:`_make_chat_rename_fn`, :func:`_make_workspace_scope_fn`,
:func:`_make_compact_fn`), the per-call ``execute_tool`` kwargs
builder (:func:`_make_tool_kwargs`), and the
compaction/context-usage helpers they and :mod:`ralphman.chat_engine.turn`
rely on (:func:`_compactable_tool_call_ids`, :func:`_compact_nudge_text`,
:func:`_resolve_compact_at_percent`, :func:`_resolve_compact_summary_cap`,
:func:`_load_compactions`, :func:`_emit_context_usage`,
:func:`_maybe_nudge_compact`), plus the per-turn nudge re-arm cell
(:func:`make_nudge_rearm_cell`) that lets a successful compact re-open
the turn's context-pressure nudge.
"""

from __future__ import annotations

from shared.context_pressure import (
    resolve_compact_at_percent as shared_resolve_compact_at_percent,
)
from shared.token_usage import call_usage

from .compact_view import resolve_compact_mode, stripped_tool_call_ids
from .compaction_flags import compaction_recorded_payload
from .context import (
    COMPACT_AT_PERCENT_DEFAULT,
    COMPACT_NUDGE_TEXT,
    newest_attachment_seq,
)

def _make_chat_rename_fn(store, chat_id: str):
    """Build the ``chat_rename_fn`` callable for one chat turn.

    The rename goes through the shared helper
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


def _make_workspace_scope_fn(store, chat_id: str):
    """Build the ``workspace_scope_fn`` callable for one chat turn.

    The callable ``set_scope(scoped_root) -> dict`` writes the chat's
    ``scoped_root`` catalogue column through the store's own connect
    path (migrations included). ``None`` resets the scope to the
    server default. The tool only WRITES the column; the engine
    re-resolves the scope at every turn start
    (``turn._resolve_turn_workspace``), so a swap takes effect on the
    NEXT turn — later tool calls in the SAME turn keep the scope the
    turn began with. The board/goal tools stay server-scoped
    regardless.
    """
    def set_scope(scoped_root):
        return store.set_scoped_root(chat_id, scoped_root)

    return set_scope


def _make_read_skill_fn(workspace, settings: dict):
    """Build the ``read_skill_fn`` callable for one chat turn.

    The callable ``read_skill(name) -> str`` resolves the skill
    against this turn's effective workspace (the chat's scope when
    set — ``turn._resolve_turn_workspace`` already resolved it before
    the batch executor runs) plus the built-in root, through the
    shared resolver (:mod:`shared.skills`), against the ``chat``
    consumer's enable map. The dispatch branch calls it so the
    resolution logic lives in one place; the tool factory seam keeps
    the settings plumbing (the ``skills`` per-consumer enable maps)
    off the dispatch layer. Errors surface as ``error:`` strings (the
    resolver raises ``ValueError``; the dispatcher converts).
    """
    from shared.skills import read_skill_text

    def read_skill(name: str) -> str:
        content, origin = read_skill_text(name, workspace,
                                          settings=settings)
        return "[%s skill: %s]\n\n%s" % (origin, name, content)

    return read_skill


def _server_board_path():
    """Resolve the server board DB path at call time.

    The board/goal tools must stay server-scoped regardless of the
    chat's file scope: without an explicit ``board_path`` kwarg the
    dispatcher would resolve the default board path against the
    turn's (possibly scoped) workspace instead of the server data
    dir. Read lazily (``import paths`` inside the function) so a
    reconfigured data dir is honored; returns ``None`` if the module
    is unavailable, leaving the dispatcher's default resolution in
    place.
    """
    try:
        import paths
        return paths.BOARD_DB_FILE
    except Exception:  # noqa: BLE001 - fall back to dispatcher default
        return None


def _make_tool_kwargs(call_id, *, store, chat_id: str, settings: dict,
                      workspace=None, nudge_cell=None,
                      compact_mode: str = None,
                      compact_summary_max_chars=None, poll_interval=None,
                      kill_grace_timeout=None, taskkill_timeout=None,
                      max_write_size=None, max_hunks=None,
                      read_image_max_size=None, query_limit=None,
                      search_limit=None, search_skip_dirs=None,
                      search_context_lines=None, search_max_matches=None,
                      search_line_max_chars=None) -> dict:
    """Per-call extra kwargs for ``execute_tool`` (one tool call).

    ``call_id`` is the id of the call being executed — the batch
    executor passes it in (the watch tools dispatch against it).
    ``compact_mode`` is this turn's resolved compact mode (the value
    ``build_chat_messages`` runs in): the compact tool's
    ``compaction_recorded`` payload must describe the view the next
    refetch builds, mode included.

    The tool callables built per turn from this turn's store
    (rename, compact, workspace scope) plus the optional execution
    limits — every entry is only forwarded when a value was supplied;
    the tools ignore the kwargs they do not use. ``workspace`` is this
    turn's effective workspace root (the chat's scope when set): the
    ``read_skill`` factory resolves workspace skills against it.
    ``nudge_cell`` is the turn's nudge re-arm cell from
    :func:`make_nudge_rearm_cell` (see :func:`_make_compact_fn`); None
    builds a compact callable that never re-arms anything.
    """
    # ``chat_id`` + ``chat_rename_fn``: rename context — the rename
    # callable is built from this turn's store so it publishes
    # ``chat_updated`` like every other rename path. The watch tools
    # dispatch against ``tool_call_id`` (recorded on the subscription
    # row so delivery replay can find the result). ``compact_fn``:
    # built per turn from this store, it collects every eligible
    # tool-result id and records the compaction. ``workspace_scope_fn``:
    # built per turn from this store, it writes the chat's
    # ``scoped_root`` column (set_workspace_scope). The tools ignore
    # the kwargs they do not use.
    kwargs = {
        "chat_id": chat_id,
        "tool_call_id": call_id,
        # The subagent spawn branch creates the run in THIS turn's
        # store; it is injected here rather than imported because the
        # dispatcher must never reach for a module-global store (the
        # twin-module hazard: an unconfigured twin points at the wrong
        # data dir).
        "chat_store": store,
        "chat_rename_fn": _make_chat_rename_fn(store, chat_id),
        "compact_fn": _make_compact_fn(store, chat_id, nudge_cell,
                                       compact_mode),
        "workspace_scope_fn": _make_workspace_scope_fn(store, chat_id),
        "read_skill_fn": _make_read_skill_fn(workspace, settings),
        "board_path": _server_board_path(),
    }
    # ``compact_summary_max_chars``: an explicit kwarg wins; without
    # one the cap is resolved from this turn's ``compactSummaryMaxChars``
    # setting (tolerant: missing/invalid resolves to ``None``), which
    # keeps the compact tool module's default cap.
    optional = {
        "compact_summary_max_chars": (
            compact_summary_max_chars
            if compact_summary_max_chars is not None
            else _resolve_compact_summary_cap(settings)),
        "poll_interval": poll_interval,
        "kill_grace_timeout": kill_grace_timeout,
        "taskkill_timeout": taskkill_timeout,
        "max_write_size": max_write_size,
        "max_hunks": max_hunks,
        "read_image_max_size": read_image_max_size,
        "query_limit": query_limit,
        "search_limit": search_limit,
        "search_skip_dirs": search_skip_dirs,
        "search_context_lines": search_context_lines,
        "search_max_matches": search_max_matches,
        "search_line_max_chars": search_line_max_chars,
    }
    for key, value in optional.items():
        if value is not None:
            kwargs[key] = value
    return kwargs


def make_nudge_rearm_cell() -> dict:
    """Build the per-turn nudge re-arm cell (``{"nudge": None}``).

    The cell is the seam between the turn loop's context-pressure nudge
    state and the per-turn ``compact_fn`` built from it: the loop owns
    the :class:`shared.context_pressure.NudgeDecision` instance, the
    compact callable must not know about it. The loop creates the cell,
    fills ``cell["nudge"]`` with its decision once constructed, and a
    successful compaction resets that guard in place — mirroring the
    loop engine's re-arm (``ralphman/loop/tool_seams.py``).

    A FAILED compact never touches it: the loop's guard stays exactly
    as it was, so a refused compact (nothing compactable) does not
    re-open the nudge the turn already spent.
    """
    return {"nudge": None}



def _make_compact_fn(store, chat_id: str, nudge_cell: dict = None,
                     compact_mode: str = None):
    """Build the ``compact_fn`` callable for one chat turn.

    The callable ``compact(summary) -> dict`` is all-or-nothing: it
    collects every eligible tool-result id (every stored tool message
    not already compacted — the old keep-recent guard was removed: a
    compact may run at any point, the only refusal is when
    there are zero tool results to strip) and records the compaction
    through the store API (``ChatStore.record_compaction``). It
    never deletes or modifies stored messages. Raises ``ValueError``
    when nothing is compactable (the tool turns exceptions into
    ``error:`` results); on success returns the stored record plus a
    ``stripped_chars`` estimate (the character count of the stripped
    tool results) for the confirmation message.

    On success it also publishes ``compaction_recorded`` on the chat's
    bus channel so every connected tab can flag the stripped rows in
    place instead of waiting for a full chat refetch: the payload
    carries the recorded tool-result ids plus the full dropped set
    (rows and tool-call entries, mode-aware) built by
    :func:`~ralphman.chat_engine.compaction_flags.
    compaction_recorded_payload` — the same derivation the refetch
    flagging consumes, so live and refetch flag identical rows.

    ``nudge_cell`` is the optional turn-scoped cell from
    :func:`make_nudge_rearm_cell` holding this turn's nudge decision:
    a successful compaction resets that guard in place (the pressure
    relief may nudge again later in the same turn), mirroring the loop
    engine's re-arm. The call never touches the cell on the refusal
    path — recording and publishing stay exactly as they are.
    """
    # ``compact_mode`` may arrive unresolved (a caller not threading
    # the turn's resolution); resolve it at build time so the payload
    # builder always sees a valid mode (None resolves to strip).
    resolved_mode = resolve_compact_mode({"compactMode": compact_mode})

    def compact(summary: str) -> dict:
        messages = store.list_messages(chat_id)
        # Tool results stored in this chat, in chronological order.
        tool_messages = [m for m in messages
                         if m.get("role") == "tool"
                         and m.get("tool_call_id")]
        # Every stored tool result is eligible — a compact may run at
        # any point in time (the old keep-recent guard was removed).
        # Ids already compacted are skipped (re-recording
        # them would be a no-op at best). Distinct ids are collected in
        # chronological order; the same id can legitimately appear in
        # consecutive results (e.g. a watch placeholder) and is then
        # recorded once.
        try:
            compactions = store.list_compactions(chat_id)
        except Exception:  # noqa: BLE001 - a vanished chat is not our error
            compactions = []
        already = stripped_tool_call_ids(compactions)
        ids = []
        for message in tool_messages:
            tool_call_id = message["tool_call_id"]
            if tool_call_id in already or tool_call_id in ids:
                continue
            ids.append(tool_call_id)
        if not ids:
            raise ValueError(
                "nothing to compact: every older tool result is already "
                "compacted.")
        # Success: record via the store API and estimate the characters
        # the stripped results carried (for the confirmation message).
        stripped_chars = sum(
            len(str(m.get("content") or ""))
            for m in tool_messages if m["tool_call_id"] in set(ids))
        # Image strip note: recording this compaction also strips the
        # image parts from the API view of every user message with
        # attachments except the newest one (the engine's strip rule in
        # ``build_chat_messages``). The engine appends a one-line note
        # to the summary so the record mentions it - the model does not
        # write this line.
        keep_seq = newest_attachment_seq(messages)
        stripped_images = sum(
            len(m.get("attachments") or [])
            for m in messages
            if m.get("role") == "user" and m.get("attachments")
            and m.get("seq") != keep_seq)
        if stripped_images:
            summary = (summary + "\n\n" +
                       "Note: %d image attachment(s) from older user "
                       "messages were stripped from the model context "
                       "by this compaction." % stripped_images)
        if nudge_cell is not None and nudge_cell.get("nudge") is not None:
            # The compaction relieved the pressure, so the turn's nudge
            # guard goes back to "not yet nudged" and the remembered
            # percent is dropped (stale after the strip — the next model
            # call re-observes fresh usage). A refused compact never
            # reaches here, so a refusal never re-arms the guard.
            nudge_cell["nudge"].nudged = False
            nudge_cell["nudge"].last_percent = None
        record = store.record_compaction(chat_id, ids, summary)
        # Publish the moment the compaction is recorded so every
        # connected tab can flag the stripped rows in place — the
        # ``compacted`` display flag otherwise only appears on a full chat
        # fetch. Same shared-bus path as ``chat_updated``, so a
        # second tab receives it even though it did not start the turn.
        # A publish failure must never break the turn: the record is
        # already stored and the full-fetch flagging path stays the
        # source of truth on refetch.
        try:
            import events as events_module
            # The history AND the recorded compactions re-read after
            # the record: the dropped set must describe the view the
            # NEXT refetch builds (this compaction included).
            events_module.bus.publish(
                chat_id, "compaction_recorded",
                compaction_recorded_payload(
                    chat_id, ids, store.list_messages(chat_id),
                    store.list_compactions(chat_id), resolved_mode))
        except Exception:  # noqa: BLE001 - the compaction itself succeeded
            pass
        record["stripped_chars"] = stripped_chars
        return record

    return compact
def _compactable_tool_call_ids(history: list[dict], compactions) -> list:
    """Return the tool-call ids the compact tool could strip right now.

    Mirrors the compact tool's eligibility rule: every stored tool
    result is compactable (the old keep-recent guard was removed — a
    compact may run at any point). Ids already compacted (the recorded
    compactions) are excluded. Distinct ids are returned in
    chronological order.
    """
    already = stripped_tool_call_ids(compactions)
    ids = []
    for message in history:
        if message.get("role") != "tool" or not message.get("tool_call_id"):
            continue
        tool_call_id = str(message["tool_call_id"])
        if tool_call_id in already or tool_call_id in ids:
            continue
        ids.append(tool_call_id)
    return ids


def _compact_nudge_text(percent: int) -> str:
    """The nudge wording for one percent value."""
    return COMPACT_NUDGE_TEXT.format(percent=percent)


def _maybe_nudge_compact(messages, history, compactions, nudge_decision,
                         settings, emit, chat_id) -> bool:
    """Inject the advisory compact nudge when one is due. True if so.

    Advisory nudge toward the compact tool once the last known context
    pressure reached ``compactAtPercent``: at most once per
    threshold-crossing segment — a successful mid-turn compaction
    re-arms the guard (see :func:`make_nudge_rearm_cell`), so a later
    crossing over an un-compacted tool result nudges again — and
    skipped when nothing is compactable.

    The nudge is injected as a user-style message into the API list
    (``messages``, mutated in place) and is ephemeral — never
    persisted, never a stored ``message`` event (like the post-compact
    nudge). Debuggability rides on the ``compact_nudge_fired``
    lifecycle event emitted through the turn's ``emit`` when the nudge
    fires. The chat supplies its own wording (the shared helper's
    generic text is not the chat's contract); the shared helper owns
    the guard, threshold, and tracking.
    """
    if not (_compactable_tool_call_ids(history, compactions)
            and nudge_decision.should_nudge(history, settings)):
        return False
    nudge_text = _compact_nudge_text(nudge_decision.last_percent)
    messages.append({"role": "user", "content": nudge_text})
    emit("compact_nudge_fired", {"chatId": chat_id})
    return True


def _resolve_compact_at_percent(settings: dict) -> int:
    """Return the validated ``compactAtPercent`` threshold.

    Delegates to :func:`shared.context_pressure.resolve_compact_at_percent`
    so the fallback semantics (missing, malformed, or below 1 falls back
    to :data:`COMPACT_AT_PERCENT_DEFAULT`; the engine must never break a
    turn over a settings value) live in one place. Re-exported here so
    existing imports keep working.
    """
    return shared_resolve_compact_at_percent(settings)



def _resolve_compact_summary_cap(settings: dict) -> int | None:
    """Return the ``compactSummaryMaxChars`` cap, or ``None`` for the default.

    A positive ``int`` (bools excluded) resolves to itself; anything
    else (missing, non-int, or non-positive) resolves to ``None`` so the
    caller keeps the compact tool module's default cap. The engine must
    never break a turn over a settings value.
    """
    value = settings.get("compactSummaryMaxChars")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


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
    """Publish a ``context_usage`` event for one model call.

    ``usage`` is the raw OpenAI-style usage dict from the model response
    (or None). The event carries the prompt/completion token counts, the
    configured ``contextWindow`` and the rounded ``percent`` of the
    window the prompt fills (parsed by the shared
    :func:`shared.token_usage.call_usage`). When usage is missing or
    carries no prompt token count, nothing is emitted: the UI must never
    see zeros or garbage.
    """
    call = call_usage(usage)
    if call is None:
        return
    prompt_tokens = call["prompt"]
    completion_tokens = call["completion"]
    try:
        context_window = int(settings.get("contextWindow") or 0)
    except (TypeError, ValueError):
        return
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

