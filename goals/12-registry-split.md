# Goal: Split the tool registry into chat and loop registries

Today `tools/registry.py` is a single shared registry: the chat engine
(`ralphman/chat_engine.py`), the Ralph loop (`ralph/`), and the new loop
engine (`ralph2/engine.py`) all import `TOOLS`, `execute_tool`, and
`tool_metadata` from it. Split it into two registries so the chat and
the loops can offer different tool sets, while sharing all tool
implementations.

## What to build

1. **Refactor `tools/registry.py` into a shared core + two registries:**
   - Keep the tool implementations and dispatch logic shared. The
     natural shape: a core module (or the existing registry module
     refactored) holding `ToolOutcome`, the dispatch function, and
     `tool_metadata`, parameterised by a tool set; then two registry
     modules:
     - `tools/chat_registry.py` — `TOOLS`, `execute_tool`,
       `tool_metadata` for the chat. Initially the same four tools as
       today (run_command, read_file, write_file, edit_file).
     - `tools/loop_registry.py` — the same surface for the Ralph loops.
       Initially the same four tools as today.
   - Each registry exposes the identical public API the consumers use
     today (`TOOLS`, `execute_tool(...)`, `tool_metadata(...)`), so
     swapping imports is a one-line change per consumer.

2. **Preserve in-flight plumbing.** The foundation change added a
   `board_path` keyword argument to `execute_tool()` in
   `tools/registry.py` (and the engine flows it from settings). The
   refactor must carry that plumbing over intact into the shared core /
   registries — `board_path` support must still work after this goal.

3. **Repoint consumers:**
   - `ralphman/chat_engine.py` imports from `tools.chat_registry`.
   - `ralph/` (api.py, iteration.py, and anything else importing the
     registry) imports from `tools.loop_registry`.
   - `ralph2/engine.py` imports from `tools.loop_registry`.
   - No behaviour change for any consumer: same tools, same dispatch,
     same metadata.

4. **Board tools go in the chat registry only.**
   - The board tools added by the upcoming changes (`board_list`,
     `board_read`, `board_create`, `board_update`, `board_delete`,
     `board_move`, `board_history`, `board_events`, `board_query`,
     `board_stats`, `board_search`, `board_tag`, `board_link`,
     `board_comment`, `board_watch`) will be registered in
     `tools/chat_registry.py` ONLY. The loop registry must not include
     them.
   - This goal establishes the split; it does not add the board tools
     themselves.

## Constraints

- No behaviour change for existing consumers (this is a refactor).
- Stdlib only.
- Keep `tools/intent.py` shared (duplicate detection is used by both
  sides).

## Definition of done

- `tools/chat_registry.py` and `tools/loop_registry.py` exist with the
  shared public API; `tools/registry.py` is either removed or reduced to
  the shared core with no direct consumer imports left.
- All three consumers import from the correct registry; grep confirms
  no consumer still imports the old shared `TOOLS`/`execute_tool` from
  `tools.registry` (or imports it only as the shared core, if that shape
  was chosen).
- All existing tests pass (root suite and `ralphman` suite), plus new
  tests asserting: the chat registry and loop registry each expose the
  four current tools, and that a tool registered in one registry is not
  visible in the other.