# Goal 3: chat_rename tool — let the model rename its own chat

Add a `chat_rename` tool to the chat tool registry so the user can
ask the chat to rename itself ("call this 'SQLite WAL investigation'")
and the model can do it directly.

## Context — the problem

- The chat tool registry is `tools/chat_registry.py`: `TOOLS` is the
  list of tool specs the model sees; `execute_tool` / `tool_metadata`
  are built by `tools/core.py::make_execute_tool()` /
  `make_tool_metadata()`. The recipe for adding a tool is documented
  at the top of `tools/core.py`: a tool module with `TOOL_SPEC` +
  dispatch branch, appended to the registry's `TOOLS`.
- Board tools are registered in the chat registry ONLY (the loop
  registry must not include them); `chat_rename` follows the same
  rule — chat-only.
- Two wrinkles specific to this tool:
  1. **chat_id context**: the tool renames the chat the turn is
     running in, so the current `chat_id` must reach the tool.
     `chat_engine.run_chat_turn` already receives `chat_id` and
     `store`; it must pass them through to `execute_tool` as new
     keyword arguments (defaulted to `None` so direct callers and
     existing tests are unaffected — the same pattern as
     `board_path` / `proposal_context`).
  2. **Store access**: the tool needs the `ChatStore` (or a rename
     callable) injected the same way.
- Depends on goal 1: the rename must go through goal 1's shared
  rename helper (store rename + `chat_updated` SSE event) so the UI
  updates smoothly.

## What to build

1. **Tool module** (e.g. `tools/chat_rename.py`): `TOOL_SPEC` with
   name `chat_rename`, a description, and a JSON-schema parameter
   (`title`: string, required). Dispatch branch in the shared
   execute path (or a chat-registry-local dispatch, following whichever
   pattern the existing chat-only tools use) that:
   - resolves the injected chat_id / store (or rename callable);
   - reports a clear error if the wiring is missing (like
     `progress_update` does when its store callables are `None`);
   - renames via goal 1's shared helper and returns a short success
     result naming the new title.

2. **Wiring through `chat_engine`**: `run_chat_turn` passes the
   current `chat_id` and the rename callable (built from its `store`
   plus goal 1's helper) into `execute_tool` per call.

3. **Registry registration**: append the spec to
   `tools/chat_registry.py::TOOLS` (chat registry only — NOT the loop
   registry). Add a label branch to the `tool_metadata` dispatch so
   the duplicate ladder and logs name the call properly
   (e.g. `chat_rename "SQLite WAL investigation"`).

## Constraints

- Chat registry only; the loop registry must not see `chat_rename`.
- The tool must not introduce an HTTP route (goal 1 constraint).
- New `execute_tool` kwargs must default to `None` so existing
  callers/tests are unaffected.
- Follow the existing tool-module style (TOOL_SPEC, dispatch, label).

## Tests

- A test that `chat_rename` with a wired store renames the chat and
  publishes `chat_updated` (via goal 1's helper).
- A test that `chat_rename` without wiring reports a clear error
  instead of crashing.
- A test that the loop registry does NOT include `chat_rename`.
- A test that `tool_metadata` labels the call with the new title.
- The existing test suite must still pass (`run_tests.py`).

## Acceptance criteria

- [ ] Asking the chat to rename itself results in the chat being
      renamed and the UI updating via the `chat_updated` event.
- [ ] The tool is chat-only and its absence in the loop registry is
      tested.
- [ ] All existing tests pass.