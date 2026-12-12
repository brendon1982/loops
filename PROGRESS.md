# Goal 70 Progress

## Iteration 5 — COMPLETE: all checklist items verified, one gap fixed

### Done this iteration
- **Step 4 confirmed with exact test names** (both pass unchanged):
  - Python: `test_chat_endpoints_catalogue.py::ChatCatalogueEndpointsTest::
    test_get_chat_marks_compacted_tool_messages` (line 123; the goal's
    "~line 223 of test_chat_endpoints.py" predates the module split).
    Ran in isolation: OK.
  - JS: `chat.test.js:907` "renders a compacted marker on a compacted
    tool result bubble" and `chat.test.js:943` "marks compacted tool
    results in place on compaction_recorded". Both green.
- **Step 5 edge cases — found a real gap and fixed it**:
  - (a) Event while the chat is NOT selected: added two tests
    (`chat.test.js:997` no chat selected — guard returns, cache empty,
    no crash; `chat.test.js:1012` other chat selected — cache and DOM
    untouched). Both pass against the existing guard.
  - (b) Event arrives BEFORE the tool bubble renders: the new test
    (`chat.test.js:1038`) FAILED against the goal-69 code —
    `markCompactedToolCalls` only flags messages already in
    `state.allMessages`, so a tool message appended afterwards rendered
    unmarked. **Fix (touches goal-69 code, noted in comments)**:
    `chat-messages.js` now keeps a `pendingCompactedIds` set;
    `markCompactedToolCalls` records ids there, `appendMessage` flags a
    matching tool message before `buildMessageNode` runs, and
    `renderMessages` clears the set (the fetched record's `compacted`
    flag is authoritative from then on). Test now passes.
- **Full suites green after the fix**: `python run_tests.py` →
  python 140 modules / 1829 tests / 0 failures; js 18 files / 0 failed.
  `chat.test.js` alone: 97 passed, 0 failed.

### Checklist status
1. All suites green — done (above).
2. End-to-end trace verified line-by-line (iteration 4 notes, still
   accurate; the pending-ids addition only strengthens the cache path).
3. Second-tab delivery confirmed: shared `events.bus` publish, client
   guard filters by chatId only.
4. Regression tests confirmed by name and run (above).
5. Edge cases: all three covered by tests (two pre-existing assertions
   + three new tests).
6. Fix applied; goal-69 ownership noted in code comments.

### Committed
- Single commit with: pending-compacted-ids fix (goal 69 code, noted),
  three new edge-case tests, guardrail trim of
  `test_chat_engine_compaction.py` (520→500 lines),
  `coordinator_helpers.py` default-log fix, goals/ cleanup,
  GOAL.md/PROGRESS.md.