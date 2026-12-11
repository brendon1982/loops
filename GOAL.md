# Goal 41: Register `search_file` in both tool registries

Goal 40 created the `search_file` tool module. This goal makes it
callable by the Ralph loop and the chat, and updates the system prompts
so the model actually reaches for it instead of grep/sed chains.

Depends on Goal 40 (`tools/search_file.py` must exist).

## What to build

### 1. Register in both registries

`tools/core.py` documents the three registration points every tool must
hit. Apply them for `search_file`:

1. **`TOOLS` list** — import `TOOL_SPEC` from `tools/search_file.py`
   and append it to `CORE_TOOL_SPECS` (the list currently holding
   `RUN_COMMAND_SPEC`, `READ_FILE_SPEC`, `WRITE_FILE_SPEC`,
   `EDIT_FILE_SPEC`). Both registries build from `CORE_TOOL_SPECS`, so
   this makes the tool visible to the loop and the chat at once.
2. **`make_execute_tool()` dispatch** — add an `if name ==
   "search_file":` branch that calls `search_file(...)` with the
   arguments (`pattern`, `path`, `context_lines`, `max_matches`,
   `regex`) and the `workspace`, returning a `ToolOutcome` with
   `command=f"search_file {pattern}"` and metadata naming the tool and
   path. Mirror the `read_file` branch's shape.
3. **`make_tool_metadata()` labelling** — add an `elif` branch
   producing a human-readable label naming the pattern and path, so
   console output and stuck notes name what really ran.

### 2. Update the system prompts

- `ralph/prompts.py` `DEFAULT_PROMPT`: add `search_file` to the tool
  list and add a nudge. Suggested wording: *"Prefer `search_file` over
  grep/sed chains for locating code; after 3 searches for the same
  concept, read the region directly with `read_file`."*
- The chat system prompt (`ralphman/chat_engine.py`
  `CHAT_SYSTEM_PROMPT`) mentions the tool set; update it to include
  `search_file` if it enumerates tools.

### 3. Tests

- The registry spec tests (which verify every tool in `TOOLS` is
  routable and well-formed) must pass with `search_file` added.
- A dispatch smoke test: calling `execute_tool("search_file", {...})`
  returns a `ToolOutcome` with the expected result shape.
- A metadata labelling test: `tool_metadata("search_file", {...})`
  produces a label naming the pattern/path.

## Constraints

- Do NOT modify `tools/intent.py` or `tools/test_intent.py` — the
  intent signature is Goal 42.
- Do NOT change `run_command` or remove any existing tool. `run_command`
  stays for `node`, `git`, and test runners.
- Keep the prompt nudge concise; the goal is to steer, not to bloat the
  prompt.

## Acceptance criteria

- Both registries list and route `search_file`; spec tests pass.
- A dispatch smoke test and a metadata test pass.
- The loop and chat system prompts mention `search_file`.