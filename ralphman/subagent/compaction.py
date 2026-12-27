"""Run-scoped compaction for the subagent runner.

Decision (documented per the goal): the runner offers the CHAT-style
compact tool — :data:`tools.chat_support.compact.TOOL_SPEC` (the store-backed
variant, not the loop's in-memory ``LOOP_COMPACT_TOOL_SPEC``) — on top
of the registry list. The loop's collapse mechanism does not fit a
subagent: the run's state IS its persisted transcript, so a compaction
must be a durable record (``record_subagent_compaction``), not an
in-memory collapse of the current message list. The runner builds the
API view through the chat's machinery (``ralphman.chat_engine.context``
rules, shared with the chat engine) and persists the compaction
through the run-scoped store API, so a restart-resumed run rebuilds the
same view from the transcript alone. The view MODE is the chat's
``compactMode`` setting (strip, placeholder, or truncate, resolved from
the run's settings): strip omits the compacted rows, placeholder keeps
every row in place with a pointer, truncate drops everything before the
latest compact tool call — the mode changes the VIEW and the offered
spec text only, never the record.

The compact result message (carrying the summary) is persisted like
every other tool result and is never itself stripped: the compaction
records the ids it stripped BEFORE the result exists, so the result's
id can never be in the compacted set (the same construction the chat
engine relies on). Eligibility is IDENTICAL to the chat's: every
stored tool result not already compacted is eligible, including the
confirmation rows of previous compacts — the only protected row is
the current compact's own confirmation, by the record-before-exists
construction above.
"""

from __future__ import annotations

import logging

from ralphman.chat_engine.context import (
    COMPACT_MODE_PLACEHOLDER,
    COMPACT_MODE_STRIP,
    COMPACT_MODE_TRUNCATE,
    COMPACT_TOOL_NOTE,
    COMPACT_TOOL_NOTE_PLACEHOLDER,
    COMPACT_TOOL_NOTE_TRUNCATE,
    PLACEHOLDER_CONTENT,
    stripped_tool_call_ids,
    truncate_cutoff_seq,
)
from ralphman.chat_engine.tools_fn import _compactable_tool_call_ids
from tools.chat_support.compact import _validate_summary

logger = logging.getLogger("ralphman.subagent.compaction")

#: The placeholder result a CANCELLATION path persists for an
#: announced-but-unanswered tool call (restart recovery and the
#: runner's cancel path share it). Deliberately different wording from
#: ``chat_engine.repair.INTERRUPTED_CALL_RESULT``: a cancelled run is
#: over, so the text tells the model never to retry — recovery keeps
#: the run alive and stays neutral.
SUBAGENT_INTERRUPT_RESULT = (
    "cancelled: this call was interrupted by the run's cancellation "
    "and produced no result. Do not retry it; the run is over.")


class SubagentRunCancelled(Exception):
    """Raised mid-run when the cancel event is observed.

    ``interrupted_ids`` names the announced-but-never-answered tool
    calls at the moment of the cancel (the cancel-path pattern from
    ``ralphman.chat_engine.turn``); the runner persists an interruption
    placeholder for each before the run ends as ``cancelled``.
    """

    def __init__(self, interrupted_ids: list | None = None):
        super().__init__("subagent run cancelled")
        self.interrupted_ids = list(interrupted_ids or [])


def dangling_call_ids(transcript: list[dict]) -> list:
    """Every announced tool-call id in ``transcript`` with no result.

    Transcript-shaped: ``list_subagent_messages`` rows carry
    ``tool_calls``/``tool_call_id`` on the stored row itself. A
    well-formed transcript has none; a crash or a cancel between the
    announce and the result writes leaves them behind.
    """
    answered = set()
    for message in transcript:
        if message.get("role") == "tool" and message.get("tool_call_id"):
            answered.add(str(message["tool_call_id"]))
    dangling = []
    for message in transcript:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or []:
            call_id = call.get("id")
            if call_id and str(call_id) not in answered:
                dangling.append(str(call_id))
    return dangling


def make_run_compact_fn(store, run_id: str, max_chars: int | None = None):
    """Build the run-scoped ``compact(summary) -> dict`` callable.

    All-or-nothing (the chat's rule, same eligibility helper —
    ``tools_fn._compactable_tool_call_ids``): collects every eligible
    tool result of the run's transcript and records the compaction
    through ``store.record_subagent_compaction``. Raises ``ValueError``
    when nothing is compactable (the tool turns exceptions into
    ``error:`` results). The record carries ``stripped_chars`` for the
    confirmation message.

    Eligibility is identical to the chat's: a previous compact's
    confirmation row is eligible like any other tool result (a later
    compact may strip it — the summary it carried survives in the
    earlier compact call's ARGUMENTS, which stripping never touches).
    The current compact's own confirmation can never be recorded: the
    compaction records its ids before the runner appends the result
    row (the chat's record-before-exists construction).
    """
    def compact(summary: str) -> dict:
        invalid = _validate_summary({"summary": summary}, max_chars)
        if invalid is not None:
            raise ValueError(invalid)
        transcript = store.list_subagent_messages(run_id)
        ids = _compactable_tool_call_ids(
            transcript, store.list_subagent_compactions(run_id))
        if not ids:
            raise ValueError(
                "nothing to compact: every older tool result is already "
                "compacted.")
        stripped_chars = sum(
            len(str(m.get("content") or ""))
            for m in transcript if str(m.get("tool_call_id") or "") in
            set(ids))
        record = store.record_subagent_compaction(run_id, ids, summary)
        record["stripped_chars"] = stripped_chars
        return record

    return compact


def build_run_api_view(transcript: list[dict], compactions: list[dict],
                       system_prompt: str,
                       compact_mode: str | None = None) -> list[dict]:
    """The API view of a run's transcript in the selected compact mode.

    The subagent analogue of ``build_chat_messages``' history half —
    WITHOUT the chat system-prompt composition (the runner builds its
    own system message). ``compact_mode`` selects the view for the
    compacted ids through the chat's shared resolver semantics
    (:func:`ralphman.chat_engine.context.resolve_compact_mode`):

    * ``COMPACT_MODE_STRIP`` (the default, resolved from the
      ``compactMode`` setting when the parameter is ``None``) applies
      the strip rules: a stripped tool result's row is omitted; an
      assistant message whose ``tool_calls`` all point at stripped
      results loses them, omitted when its content is empty and kept
      as a plain message otherwise; everything else rides verbatim.
    * ``COMPACT_MODE_PLACEHOLDER`` keeps EVERY message in place: each
      stripped tool result's content is swapped for the pointer
      placeholder (``PLACEHOLDER_CONTENT`` — never the summary text,
      which survives once in the compact tool call's own arguments and
      result) and assistant ``tool_calls`` stay intact, so pairing is
      preserved by construction and no group rule runs.
    * ``COMPACT_MODE_TRUNCATE`` drops every message before the latest
      compact tool call's assistant message (``truncate_cutoff_seq`` —
      the chat engine's cutoff helper, shape-agnostic and reused here
      on the transcript rows, which carry the same ``seq`` marker):
      the call, its summary result, and everything after them survive
      verbatim (images before the cutoff drop with their message);
      with no compact call identifiable, the plain rows survive —
      nothing is dropped on a guess.

    The stored transcript is never touched — this is the API view only,
    rebuilt from the persisted rows on every call, so a restart-resumed
    run sees exactly the same view in any mode (the truncate cutoff is
derivable from the transcript + compaction rows alone).

    Every ``tool_calls`` list is SNAPSHOT-COPIED into the view: a
    client may keep mutating the message dict it handed back (streaming
    tool-call lists), and aliasing that list would let the view — and
    whatever iterates it next — change under its feet.
    """
    if compact_mode is None:
        compact_mode = COMPACT_MODE_STRIP
    compacted = (stripped_tool_call_ids(compactions)
                 if compactions else set())
    if compact_mode == COMPACT_MODE_PLACEHOLDER:
        note = COMPACT_TOOL_NOTE_PLACEHOLDER
    elif compact_mode == COMPACT_MODE_TRUNCATE:
        note = COMPACT_TOOL_NOTE_TRUNCATE
    else:
        note = COMPACT_TOOL_NOTE
    messages = [{"role": "system", "content":
                 system_prompt + "\n\n" + note}]
    if (compact_mode == COMPACT_MODE_TRUNCATE
            and compactions and compacted):
        # Truncate mode: one cutoff, everything before it is gone.
        # Pairing is preserved by construction: the kept region starts
        # AT the compact call's assistant message, so every kept tool
        # call keeps its result (the compact call's own result is never
        # in the compacted set — record-before-exists). Messages
        # without a ``seq`` cannot be ordered against the cutoff and
        # are kept (defensive: stored rows always carry one). No
        # compact call identifiable (``None``) keeps the plain rows —
        # nothing is dropped on a guess.
        cutoff = truncate_cutoff_seq(transcript, compactions)
        for message in transcript:
            seq = message.get("seq")
            if cutoff is not None and seq is not None and seq < cutoff:
                continue
            entry = {"role": message["role"],
                     "content": message.get("content") or ""}
            if message.get("tool_calls"):
                entry["tool_calls"] = list(message["tool_calls"])
            if message.get("tool_call_id"):
                entry["tool_call_id"] = message["tool_call_id"]
            messages.append(entry)
        return messages
    if compact_mode == COMPACT_MODE_PLACEHOLDER and compacted:
        # Placeholder mode: every message keeps its place — the
        # stripped rows carry the pointer (never the summary), the
        # assistant tool_calls stay intact, and the group rules never
        # run.
        for message in transcript:
            entry = {"role": message["role"],
                     "content": message.get("content") or ""}
            if (message.get("role") == "tool"
                    and message.get("tool_call_id") is not None
                    and str(message["tool_call_id"]) in compacted):
                entry["content"] = PLACEHOLDER_CONTENT
            if message.get("tool_calls"):
                entry["tool_calls"] = list(message["tool_calls"])
            if message.get("tool_call_id"):
                entry["tool_call_id"] = message["tool_call_id"]
            messages.append(entry)
        return messages
    for message in transcript:
        if (message.get("role") == "tool"
                and message.get("tool_call_id") is not None
                and str(message["tool_call_id"]) in compacted):
            continue
        if message.get("role") == "assistant" and message.get("tool_calls"):
            survivors = [call for call in message["tool_calls"]
                         if str(call.get("id")) not in compacted]
            if not survivors:
                if not (message.get("content") or "").strip():
                    continue
                messages.append({"role": "assistant",
                                 "content": message.get("content") or ""})
                continue
            entry = {"role": "assistant",
                     "content": message.get("content") or ""}
            if len(survivors) == len(message["tool_calls"]):
                entry["tool_calls"] = list(message["tool_calls"])
            else:
                entry["tool_calls"] = survivors
            messages.append(entry)
            continue
        entry = {"role": message["role"],
                 "content": message.get("content") or ""}
        if message.get("tool_calls"):
            entry["tool_calls"] = list(message["tool_calls"])
        if message.get("tool_call_id"):
            entry["tool_call_id"] = message["tool_call_id"]
        messages.append(entry)
    return messages
