#!/usr/bin/env python3
"""The chat engine's compact wiring: the per-turn ``compact_fn`` factory
and the compaction helpers the turn loop relies on.

Extracted from :mod:`ralphman.chat_engine.tools_fn` (mechanical split:
the compact group is cohesive — the per-turn ``compact_fn`` callable,
its eligibility/nudge helpers, the compaction-record loader, and the
compact settings resolvers — while the rename/scope/read-skill
factories, the tool kwargs builder, the nudge re-arm cell, and the
context-usage emitter stay in ``tools_fn``). ``tools_fn`` re-exports
every moved name so existing ``from ...tools_fn import X`` call sites
keep working.
"""

from __future__ import annotations

from .compact_view import (
    COMPACT_MODE_TRUNCATE,
    resolve_compact_mode,
    stripped_tool_call_ids,
    truncate_cutoff_seq,
)
from .compaction_flags import compaction_recorded_payload
from .context import (
    COMPACT_NUDGE_TEXT,
    newest_attachment_seq,
)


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
    ``error:`` results); on success returns the stored record plus the
    confirmation-message fields: ``compact_mode`` (the resolved mode)
    and ``stripped_chars`` (the character count of the stripped tool
    results). In truncate mode the record also carries what the mode
    ACTUALLY drops from the model context — ``dropped_messages``,
    ``dropped_tool_results`` (of the recorded ids, only those before
    the cutoff: a sibling result persisted after the compact call's
    message survives the cutoff), and ``dropped_chars`` — because the
    truncate view drops everything before the compact call, not the
    recorded rows wholesale.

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
            # prompt-token count is dropped (stale after the strip — the
            # next model call re-observes fresh usage). A refused
            # compact never reaches here, so a refusal never re-arms
            # the guard.
            nudge_cell["nudge"].nudged = False
            nudge_cell["nudge"].last_prompt_tokens = None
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
            import ralphman.events as events_module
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
        # The resolved mode rides in the record so the tool function can
        # render the mode-accurate confirmation line (the record itself
        # is mode-blind: what gets RECORDED never changes with the mode).
        record["compact_mode"] = resolved_mode
        if resolved_mode == COMPACT_MODE_TRUNCATE:
            # Truncate drops everything before the compact call's
            # assistant message (the view builder's cutoff), so the
            # confirmation must describe THAT drop, not the recorded
            # ids: a result persisted after the cutoff (e.g. a
            # same-batch sibling of the compact call) survives verbatim
            # and must not be claimed as compacted. The cutoff is the
            # current compact call's message — persisted before dispatch
            # — so it is always identifiable here; a None cutoff (only
            # reachable if the call vanished from the store) drops
            # nothing and reports the empty set.
            cutoff = truncate_cutoff_seq(messages, compactions)
            dropped = [m for m in messages
                       if m.get("seq") is not None and cutoff is not None
                       and m["seq"] < cutoff]
            recorded = set(ids)
            record["dropped_messages"] = len(dropped)
            record["dropped_tool_results"] = len({
                m["tool_call_id"] for m in dropped
                if m.get("role") == "tool"
                and m.get("tool_call_id") in recorded})
            record["dropped_chars"] = sum(
                len(str(m.get("content") or "")) for m in dropped)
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


def _compact_nudge_text(room_tokens: int) -> str:
    """The nudge wording for one remaining-room value."""
    return COMPACT_NUDGE_TEXT.format(room=room_tokens)


def _maybe_nudge_compact(messages, history, compactions, nudge_decision,
                         settings, emit, chat_id, max_tokens=None) -> bool:
    """Inject the advisory compact nudge when one is due. True if so.

    Advisory nudge toward the compact tool once the last known prompt
    exceeded the token budget (``contextWindow`` minus this turn's
    ``max_tokens`` response cap minus the reserve — see
    :func:`shared.context_pressure.budget_threshold`): at most once per
    budget-crossing segment — a successful mid-turn compaction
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
    the guard, budget, and tracking.
    """
    if not (_compactable_tool_call_ids(history, compactions)
            and nudge_decision.should_nudge(
                history,
                context_window=settings.get("contextWindow"),
                max_tokens=max_tokens)):
        return False
    room = nudge_decision.room_left(settings.get("contextWindow"),
                                    max_tokens)
    nudge_text = _compact_nudge_text(room)
    messages.append({"role": "user", "content": nudge_text})
    emit("compact_nudge_fired", {"chatId": chat_id})
    return True


def _resolve_compact_summary_cap(settings: dict) -> int | None:
    """Return the effective compact summary cap, or ``None`` for the default.

    Read-side mapping (docs/tool-policy.md): the ``toolPolicy`` block
    wins per key — ``toolPolicy.resultCeiling.tools.compact`` when
    present — else the flat ``compactSummaryMaxChars`` key, resolved
    tolerant exactly as before (a positive ``int``, bools excluded;
    anything else resolves to ``None`` so the caller keeps the compact
    tool module's default cap). Used by both the spec-description
    surface and the ``compact_summary_max_chars`` enforcement kwarg
    the dispatcher forwards to the tool's input validation; the
    compact tool's post-render result text is additionally subject to
    the policy chain's ceiling (``resultCeiling.tools.compact``). The
    engine must never break a turn over a settings value.
    """
    block = settings.get("toolPolicy")
    if isinstance(block, dict):
        ceiling = block.get("resultCeiling")
        if isinstance(ceiling, dict):
            tools = ceiling.get("tools")
            if isinstance(tools, dict) and "compact" in tools:
                value = tools["compact"]
                if isinstance(value, int) and not isinstance(value, bool) \
                        and value > 0:
                    return value
                return None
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
