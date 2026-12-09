# Goal: Board tools — watch (block until terminal state)

Add a `board_watch` tool as a first-class tool call: wait for a card to
reach a terminal state and return the outcome. Follow the same
conventions as the existing board tools (TOOL_SPEC + pure function
returning a result string + registration in `TOOLS`, `execute_tool()`,
and `tool_metadata()` in the chat registry, `tools/chat_registry.py` —
board tools are chat-only, never registered for the loops).

## Tool to add

**`board_watch`** — block until a card reaches a terminal state.
- Args:
  - `card_id` (required).
  - `until`: `done`, `failed`, or `any` (default `any`; `any` means the
    card leaves `wip` — i.e. reaches `done` or `failed`).
  - `timeout_s`: maximum seconds to wait (default 300, hard maximum
    1800).
- Behaviour:
  - Poll the card's column every ~2 seconds (cheap single-row read).
  - Respect cancellation: accept an optional `cancel_check` callable
    (the same pattern `run_command` uses); when it returns true, stop
    waiting and return a clear "cancelled" result.
  - On timeout, return the card's current state with an explicit
    `timed_out: true` marker (not an error).
- Output: the final card record (column, exit_status, error,
  started_at, finished_at) plus the card's most recent history rows.

## Constraints

- Read-only: never mutate any database.
- Use the defensive store helper; errors are result strings.
- The tool must be safe to call on a card that is already terminal
  (returns immediately).

## Definition of done

- `board_watch` is registered and dispatchable through `execute_tool()`.
- Unit tests cover: immediate return for an already-terminal card;
  waiting until a simulated move to done/failed; timeout path with the
  marker; cancellation path; unknown card error.
- All existing tests pass, plus the new ones.