# PROGRESS

## Done: Split ralphman/tests/test_chat_engine.py (goal 04)

`test_chat_engine.py` (1,407 lines, 56 tests) split into per-area modules,
each under ~500 lines. Pure refactor: same tests, same assertions, names
unchanged, nothing skipped or deleted.

### New files

| File | Lines | Tests | Area |
|---|---|---|---|
| `chat_engine_helpers.py` | 85 | — | Shared fixtures: `SETTINGS`, `TEST_POLL_INTERVAL`, `fake_chat_fn`, `ChatEngineTestCase` (setUp/tearDown/`_turn` harness) |
| `test_chat_engine_turn.py` | 271 | 16 | Turn handling: plain replies, usage persistence (goal 47), context_usage events (goal 48), system prompt resolution, history hydration, settings/env plumbing |
| `test_chat_engine_tools.py` | 228 | 7 | Tool dispatch: execution/persistence, settings kwargs into `execute_tool`, board limits, distinct rounds, invalid args, tool registry |
| `test_chat_engine_duplicates.py` | 194 | 6 | Duplicate-call ladder: warn/block/reflect/stop, per-turn reset, tool_call_id pairing |
| `test_chat_engine_system.py` | 134 | 6 | System message / chat context (goal 5): prompt content rules, title/id line, rename reflection, chat_rename tool (goal 3) |
| `test_chat_engine_compaction.py` | 437 | 12 | Compaction: context-pressure nudge (goal F4), compact tool wiring (goals F2/C1), mid-turn compaction (goal F3) |
| `test_chat_engine_builder.py` | 234 | 9 | `build_chat_messages` stripping rules (goals F1/F3/C2) + `stripped_tool_call_ids` helper |

Total: 56 tests (16+7+6+6+12+9), matching the original count.

### Verification

- `python -m unittest` over the six new modules: **Ran 56 tests — OK**
  (repeated runs, all green).
- Original file deleted.
- Full chat-related suite (`test_chats`, `test_chat_rename`,
  `test_chat_resume`, `test_chat_classifier`, `test_chat_endpoints` + the
  six new modules): 160 tests. `test_chat_endpoints` has pre-existing
  flaky failures (`test_get_chat_includes_turn_running_flag`,
  `test_delete_chat_with_running_turn_is_409`,
  `test_double_send_while_turn_running_is_409`) — reproduced on the
  pre-split tree via `git stash`, so unrelated to this refactor.
- Full `ralphman/tests` discovery: 798 tests; only failures were the
  pre-existing flaky ones above (a `test_coordinator` flake also appeared
  once and passes in isolation).

### Notes

- Repo convention (from the earlier `test_board.py` split) is per-module
  self-contained files with `sys.path` inserts and no conftest; the shared
  harness lives in `chat_engine_helpers.py` (not a `test_*.py` file, so
  discovery does not double-collect it).