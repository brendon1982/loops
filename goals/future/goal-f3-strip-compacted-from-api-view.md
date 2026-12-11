# Goal F3: Strip compacted tool results from the API message view

Third goal of the compaction series (F1–F4). Depends on F1 (storage)
and F2 (the tool that records compactions).

With compactions recorded, the API view of the conversation must
actually shrink: `build_chat_messages` drops the compacted tool
results (and any assistant `tool_calls` entries that pointed only at
stripped results) and keeps the summary anchored in the compact tool's
result message. The stored transcript is untouched — the UI still
shows everything.

## The hard constraint: group atomicity

OpenAI-compatible endpoints reject conversations where a `tool`
message lacks a matching `tool_calls` entry in the preceding assistant
message, or vice versa. Stripping therefore works in **groups**: an
assistant message's `tool_calls` array and its tool results move
together.

Rules for the builder:

1. A stripped tool result's message is omitted from the API list.
2. If an assistant message's `tool_calls` array contains entries
   whose results were all stripped, those entries are removed from
   the array; if that empties the array and the message's content is
   empty, the whole assistant message is omitted.
3. If *some* entries of an array survive, the array is edited down to
   the survivors (the message itself stays).
4. The compact tool's own message (carrying the summary) is never
   stripped and always keeps its assistant message intact.
5. Multiple compactions accumulate: each recorded compaction applies.

## What to build

1. **`build_chat_messages`** (`ralphman/chat_engine.py`): accept the
   recorded compactions (F1's `list_compactions`) and apply the rules
   above. F1 added the identification ability; this goal flips the
   behaviour on and implements the group editing.

2. **Turn wiring** (`run_chat_turn`): load the chat's compactions at
   turn start and pass them to the builder. Mid-turn compaction (the
   model calls `compact` during a tool round) must take effect on the
   *next* model call in the same turn: after a successful compact tool
   execution, refresh the turn's compaction list and rebuild (or
   surgically update) the in-memory `messages` list accordingly. The
   simplest correct approach: rebuild the API message list from the
   store + compactions after each compact tool result, replacing the
   in-memory list.

3. **UI rendering** (minimal): the chat view should show stripped
   tool results as collapsed/"compacted" rather than vanishing — the
   transcript stays whole for the user. `get_chat` / the message
   events can carry the compaction info (e.g. a `compacted` flag on
   the message or a per-chat compaction list); `chat.js` renders a
   small marker on the bubble. Keep this minimal — a one-line
   indicator, no new interactions.

4. **Tests:**
   - builder: single compaction strips the right messages and edits
     the assistant array correctly (all-stripped, partially-stripped,
     empty-content cases);
   - builder: two accumulated compactions both apply;
   - turn: a fake model that calls `compact` mid-turn sees the
     stripped list on its next call (assert on the messages the fake
     `chat_fn` receives);
   - the stored transcript is unchanged after a turn with
     compaction;
   - UI: a compacted tool bubble renders the marker.

## Constraints

- Never delete or modify stored messages; stripping is API-view only.
- The API message list must always be group-consistent (no orphan
  tool messages or orphan tool_calls entries) — this is the invariant
  the tests must prove hardest.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- After a compaction, subsequent model calls in the same turn and all
  later turns see the stripped conversation with the summary anchored;
  the UI transcript remains complete with compacted markers.