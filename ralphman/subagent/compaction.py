"""Run-scoped compaction for the subagent runner.

Decision (documented per the goal): the runner offers the CHAT-style
compact tool — :data:`tools.compact.TOOL_SPEC` (the store-backed
variant, not the loop's in-memory ``LOOP_COMPACT_TOOL_SPEC``) — on top
of the registry list. The loop's collapse mechanism does not fit a
subagent: the run's state IS its persisted transcript, so a compaction
must be a durable record (``record_subagent_compaction``), not an
in-memory collapse of the current message list. The runner builds the
API view through the chat's stripping machinery
(``ralphman.chat_engine.context`` rules) and persists the compaction
through the run-scoped store API, so a restart-resumed run rebuilds the
same stripped view from the transcript alone.

The compact result message (carrying the summary) is persisted like
every other tool result and is never itself stripped: the compaction
records the ids it stripped BEFORE the result exists, so the result's
id can never be in the compacted set (the same construction the chat
engine relies on).
"""

from __future__ import annotations

import logging

from ralphman.chat_engine.context import (
    COMPACT_TOOL_NOTE,
    stripped_tool_call_ids,
)
from ralphman.chat_engine.tools_fn import _compactable_tool_call_ids
from tools.compact import _validate_summary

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

    One eligibility difference from the chat engine: the
    confirmation rows of PREVIOUS compacts are excluded. A compact's
    own result carries its summary — the replacement text for
    everything it stripped — so stripping that row in a later compact
    would delete the summary from context and defeat the compaction.
    A second compact with nothing new is therefore an ``error:``
    result, not a strip of the previous confirmation.
    """
    def compact(summary: str) -> dict:
        invalid = _validate_summary({"summary": summary}, max_chars)
        if invalid is not None:
            raise ValueError(invalid)
        transcript = store.list_subagent_messages(run_id)
        ids = _compactable_tool_call_ids(
            transcript, store.list_subagent_compactions(run_id))
        # Drop the ids of earlier compact calls: their confirmation
        # rows carry summaries that must survive later compactions.
        compact_call_ids = {
            str(call.get("id"))
            for message in transcript
            if message.get("role") == "assistant"
            for call in message.get("tool_calls") or []
            if (call.get("function") or {}).get("name") == "compact"
        }
        ids = [call_id for call_id in ids
               if str(call_id) not in compact_call_ids]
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
                       system_prompt: str) -> list[dict]:
    """The stripped API view of a run's transcript (chat strip rules).

    The subagent analogue of ``build_chat_messages``' history half —
    WITHOUT the chat system-prompt composition (the runner builds its
    own system message) — reusing the chat's ``COMPACT_TOOL_NOTE``:

    1. A stripped tool result's row is omitted.
    2. An assistant message whose ``tool_calls`` all point at stripped
       results loses them; the message is omitted when its content is
       empty, kept as a plain message otherwise.
    3. Everything else rides verbatim.

    The stored transcript is never touched — this is the API view only,
    rebuilt from the persisted rows on every call, so a restart-resumed
    run sees exactly the same view.

    Every ``tool_calls`` list is SNAPSHOT-COPIED into the view: a
    client may keep mutating the message dict it handed back (streaming
    tool-call lists), and aliasing that list would let the view — and
    whatever iterates it next — change under its feet.
    """
    compacted = (stripped_tool_call_ids(compactions)
                 if compactions else set())
    messages = [{"role": "system", "content":
                 system_prompt + "\n\n" + COMPACT_TOOL_NOTE}]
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
