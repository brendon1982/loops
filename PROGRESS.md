# Progress

## Goal: Split the tool registry into chat and loop registries — DONE

- `tools/registry.py` removed. Its contents split into:
  - `tools/core.py` — shared core: `ToolOutcome`, `CORE_TOOL_SPECS`,
    `BOARD_TOOLS` / `BOARD_CARD_TOOLS`, and the factory functions
    `make_execute_tool(tools, *, board_tools=False)` and
    `make_tool_metadata(tools, *, board_tools=False)`. Dispatch is
    gated on the registry's `TOOLS` list, so a tool registered in one
    registry is not visible in the other. `board_path` plumbing carried
    over intact (accepted by both registries' `execute_tool`; board
    names route to the board branch only in the chat registry).
  - `tools/chat_registry.py` — `TOOLS`, `execute_tool`,
    `tool_metadata` for the chat (four core tools; board tools will be
    registered here only, via `board_tools=True`).
  - `tools/loop_registry.py` — same public API for the Ralph loops
    (four core tools; board tools never registered).
- Consumers repointed:
  - `ralphman/chat_engine.py` → `tools.chat_registry`
  - `ralph/api.py`, `ralph/iteration.py`, `ralph/__init__.py` →
    `tools.loop_registry`
  - `ralph2/engine.py` → `tools.loop_registry`
- Stale doc references updated (`tools/__init__.py`, `tools/intent.py`,
  `tools/run_command.py`, `tools/edit_file.py`, `tools/write_file.py`,
  `ralph2/tests/test_engine.py`, `ralphman/tests/test_chat_engine.py`).
- New tests in `tools/test_tools.py` (`RegistrySplitTests`): both
  registries expose the four core tools; board tool names are unknown
  in the loop registry but routable in the chat registry; core tools
  dispatch in both; `board_path` accepted by both.
- Verification: `python run_tests.py --python-only` — all suites PASS
  (tests, feeder, tools, ralphman); `ralph2` suite (21 tests) run
  manually — OK. Grep confirms no remaining `tools.registry` imports.
