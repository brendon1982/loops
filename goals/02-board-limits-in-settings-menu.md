# Goal 02: Expose board tool limits in the settings menu

Wire the board tool row limits (added as injected kwargs in goal 01)
through the settings file, the chat turn path, and the settings menu UI,
so users can configure them like `maxWriteSize` / `maxEditHunks`.

Depends on goal 01 (`query_limit` / `search_limit` kwargs on
`make_execute_tool`, `default_limit` on `board_query` / `board_search`).

## Context — the existing pattern to copy

- `ralphman/settings.py`: `DEFAULTS` dict (e.g. `"maxWriteSize":
  1_000_000`), field-type tables (`_INT_FIELDS` / `_FLOAT_FIELDS`),
  validation, and `build_ralph_args` for the CLI channel.
- `ralphman/chat_api.py`: reads `settings["maxWriteSize"]` etc. and
  passes them to `chat_engine.run_chat_turn(...)`.
- `ralphman/chat_engine.py::run_chat_turn`: accepts optional kwargs
  (`max_write_size`, `max_edit_hunks`, ...) and forwards them into
  `execute_tool(...)` via `tool_kwargs`.
- `ralphman/static/partials/view-settings.html`,
  `ralphman/static/js/main.js`, `ralphman/static/js/settings.js`:
  input element, element registry, load/save mapping, and client-side
  validation.
- `ralphman/tests/settings.test.js` and the Python settings tests cover
  the settings screen and validation.

## What to build

1. **Settings keys**: add `boardQueryLimit` (default 100) and
   `boardSearchLimit` (default 20) to `ralphman/settings.py` `DEFAULTS`,
   with integer validation (must be >= 1; values above the tool's hard
   max are clamped by the tool itself, so no upper-bound validation is
   required — but reject non-integers and values < 1).

2. **Chat turn path**: thread the two values through
   `ralphman/chat_api.py` -> `ralphman/chat_engine.py::run_chat_turn`
   (new optional kwargs `query_limit` / `search_limit`, defaulting to
   `None` like the existing knobs) -> `execute_tool(...)` as
   `query_limit=` / `search_limit=`.

3. **Settings menu UI**: add "Board query limit" and "Board search
   limit" number inputs to `view-settings.html`, register them in
   `main.js`, load/save them in `settings.js`, and add client-side
   validation matching the Python rules.

4. **Tests**:
   - Python: settings defaults include the new keys; validation rejects
     bad values; `chat_api`/`chat_engine` pass them through (extend the
     existing settings / chat engine tests).
   - JS: extend `ralphman/tests/settings.test.js` for the new fields.

5. **CLI channel**: check whether `ralph/cli.py` and
   `ralphman/loop/settings.py` need matching entries. The board tools
   are chat-only (never registered for the loops), so if
   `ChannelParityTest` does not require these keys, do NOT add loop
   settings or CLI flags for them — document the decision in
   PROGRESS.md instead. If the parity test does fail without them, add
   the minimal matching entries it requires.

## Acceptance criteria

- [ ] `boardQueryLimit` / `boardSearchLimit` appear in the settings
      defaults, validation, and the settings menu (load, save,
      validate).
- [ ] A chat turn dispatches `board_query` / `board_search` with the
      configured limits.
- [ ] Python and JS settings tests pass, including new coverage.
- [ ] The full Python test suite passes.
