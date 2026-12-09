# Goal 01: Rewire the chat onto the shared API client; fix the board-tools bug

The RalphMan chat never sees its board tools. Root cause: `chat_engine.py`
calls `ralph.chat` (the v1 loop's API function), which hardcodes
`"tools": TOOLS` from `tools/loop_registry.py` — the core-only loop
registry. The chat's own registry (`tools/chat_registry.py`, 19 tools)
is used for dispatching results but never for the tool list sent to the
model. This goal rewires the chat onto the shared API client (goal 00)
and cuts every remaining `import ralph` from `ralphman/`.

Depends on goal 00 (`00-shared-layer.md`).

## What to build

1. **`ralphman/chat_engine.py` rewiring:**
   - `chat_fn` default becomes `shared.api_client.chat`, called with
     `tools=TOOLS` from `tools.chat_registry` (import TOOLS alongside
     the existing `execute_tool`/`tool_metadata` imports).
   - `_resolve_default_model` uses `shared.api_client.resolve_model`
     instead of `ralph.resolve_model`.
   - `duplicates`, `normalization`, and `prompts` imports come from
     `shared/` instead of `ralph/`.
   - Update `CHAT_SYSTEM_PROMPT` to describe the full chat tool set
     (the four core tools plus the board tools) instead of "the same
     tools as the Ralph loop".
   - Remove every `import ralph` from the module.

2. **`ralphman/log_exporter.py`:** the `ralph.constants` import
   (DUPLICATE_WARN_AT / BLOCK_AT / STOP_AT) switches to
   `shared.constants`. The adjacent `ralph2.settings` import stays
   (the scheduler owns loop settings; that rewiring is a later goal).

3. **Regression test for the original bug:** a test that runs a chat
   turn with a fake `chat_fn` capturing the call, asserting the tool
   list passed to the API layer is exactly `tools.chat_registry.TOOLS`
   (19 tools, board tools included). Also assert the system prompt
   mentions the board tools.

## Acceptance criteria

- [ ] `grep -rn "import ralph\b\|from ralph\." ralphman/` (excluding
      `ralph2` matches) returns nothing.
- [ ] The new regression test passes: the chat's API call carries all
      19 chat-registry tools.
- [ ] Existing chat tests pass (update any that asserted the old
      `ralph.chat` default or the old system prompt text).
- [ ] `ralph/` is untouched: `git status ralph/` is clean; v1 tests
      pass.
- [ ] Full test suite passes.

## Additional information

- The registries are NOT touched by this goal. `tools/chat_registry.py`
  already assembles the correct tool set; only the call path changes.
- `chat_engine.run_turn` keeps its `chat_fn` parameter so tests can
  inject fakes; the default is what changes.
- After this goal the running server still needs a restart to pick the
  change up — note it in PROGRESS.md, do not attempt to restart the
  server from inside the loop.
- The `ralph2` imports in `log_exporter.py` and `scheduler_service.py`
  are legitimate loop-driver usage and stay until goal 03 moves the
  loop under `ralphman/`.
