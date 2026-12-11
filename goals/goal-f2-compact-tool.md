# Goal F2: The `compact` tool — model-chosen compaction with summary

Second goal of the compaction series (F1–F4). Depends on F1 (storage
for compaction markers).

The model gets a `compact` tool. It chooses which tool results to drop
from the conversation by their `tool_call_id`s and supplies a summary
as a parameter. The summary is embedded in the tool's own result
message; the chosen tool results are recorded as stripped (F1's
storage) so the API view can drop them (F3 does the dropping).

## The contract (settled design)

Given tool results A, B, C in the conversation, the model calls
`compact(tool_call_ids=["A", "B"], summary="...")`. After the call:

- the compact tool's result message carries the summary (anchored at
  the right point in the conversation chronologically);
- A and B are recorded as compacted; C is untouched;
- the assistant message carrying the compact call stays intact (the
  API requires every `tool_calls` entry to have a matching `tool`
  reply).

## What to build

1. **Tool spec** (`tools/`, new module following the `chat_rename`
   pattern — spec + execute + metadata):
   - parameters: `tool_call_ids` (array of strings, required),
     `summary` (string, required);
   - the tool needs the chat's message history and the compaction
     store. Follow `chat_rename`'s injection pattern: the chat engine
     passes `chat_id` and a callable (built per turn from the turn's
     store) into `execute_tool`; other tools ignore both.

2. **Validation — the tool must never half-apply:**
   - every id must match a stored tool message in this chat; unknown
     ids → an error result listing the valid ids (the model
     self-corrects next step), nothing recorded;
   - the compact call's own id cannot be selected (it does not exist
     yet — trivially true, but validate anyway);
   - ids already compacted → error "already compacted", listing what
     is still available;
   - **keep-recent guard:** selecting the most recent tool-result
     group (the current turn's in-flight results) → refuse with
     feedback explaining the rule, so the model keeps the results it
     may still need;
   - `summary` length cap (a few KB): over the cap → error asking for
     a shorter summary. The summary is the model's own output; an
     unbounded one defeats the purpose.

3. **Success path:** record the compaction via F1's store API
   (`record_compaction`), and return a small confirmation result:
   what was compacted (ids/labels), the summary echoed back, and an
   estimate of tokens saved if cheaply computable (e.g. character
   counts of the stripped results vs the summary). Keep the result
   small — it costs tokens too.

4. **Registry wiring:** add the tool to `tools/chat_registry.py`'s
   TOOLS (chat-only; not the loop or agent registries).

5. **Tests:**
   - happy path: two ids selected, compaction recorded, confirmation
     result carries the summary;
   - each validation failure returns the right error and records
     nothing;
   - summary cap enforced;
   - the tool is in the chat registry's specs and absent from the
     loop/agent registries.

## Constraints

- The tool never deletes or modifies stored messages — it only
  records compactions (F1's API).
- Stdlib only, matching the tools package conventions.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- The model can call `compact` with valid ids and a summary; the
  compaction is recorded; every invalid selection is refused with
  actionable feedback and no side effects.