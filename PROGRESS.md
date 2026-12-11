# Progress — Goal C2: Simplify F3 stripping for all-or-nothing compaction

## Status: COMPLETE (verified, ready to commit)

## What was done

1. **`build_chat_messages` docstring (ralphman/chat_engine.py):** updated
   the group rules from F3's subset-stripping framing to C2's
   all-or-nothing framing. The stripping *code* already implements the
   C2 semantics correctly (omit stripped tool messages; omit assistant
   messages whose tool_calls empty out unless they carry content; keep
   the most recent group intact; edit-down-to-survivors kept only as a
   defensive path for group consistency). No behavioural code change was
   needed — the simplification is in the contract/docs and tests.

2. **Mid-turn refresh (run_chat_turn):** verified unchanged — after a
   successful `compact` tool execution it reloads compactions + history
   and rebuilds the message list via `build_chat_messages(...,
   strip_compacted=True)`. The mid-turn test passes with the simplified
   contract.

3. **UI marker (chat.js / chat_api.py):** unchanged as specified —
   `_mark_compacted_messages` marks every stripped tool bubble; with
   all-or-nothing more bubbles get the marker at once, rendering logic
   is the same.

4. **Tests (ralphman/tests/test_chat_engine.py):**
   - Turn-level compact tests (`test_meter_recovers_after_compaction`,
     `test_compact_tool_records_compaction_and_echoes_summary`,
     `test_mid_turn_compaction_strips_the_next_model_call`) no longer
     pass `tool_call_ids` in the compact arguments — the C1 tool takes
     only `summary` now.
   - New `test_all_or_nothing_compaction_strips_everything_but_recent_group`:
     one compaction with all eligible ids → all those tool messages and
     their empty-content assistant messages are omitted; the most recent
     group survives with its assistant `tool_calls` array intact (no
     orphan entries).
   - Existing coverage kept: content-preserving assistant message when
     all its calls are stripped; accumulated compactions; partial-strip
     defensive path (relabelled as defensive under C2); stored
     transcript unchanged (asserted in the mid-turn test).

## Verification

- `python -m unittest ralphman.tests.test_chat_engine` → 55 tests OK.
- `python run_tests.py` → RESULT: PASS (18/18 test files, js: PASS).

## Notes for the next iteration

- Nothing outstanding. Commit the workspace changes (GOAL.md/PROGRESS.md
  bookkeeping + the C2 code/test changes) with a concise message.