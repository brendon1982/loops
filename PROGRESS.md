# Goal 18 — Watch parking: progress log

## Iteration 1 — reading + decisions

Read end to end: `chat_engine/turn.py`, `chat_engine/context.py`,
`watch_dispatcher/delivery.py` (+ `_common.py`, `core.py`),
`chat_api.py`, `tools/watch_support.py`, the watch/resume tests, and
the chat store's message API (`chats/messages.py`, `chats/base.py`).

### Decision: turn state — history-shape check suffices, no `parked` state

The turn completes normally (`state = "completed"`). The waiting state
is detectable from the persisted history: the last assistant message
carries a watch `tool_calls` entry with no matching `tool` result.
Rationale: `turns.Turn` state is documented as `running | completed |
cancelled | error` and the manager's `is_running` / shutdown paths key
off `"running"`; a new state would need auditing across `turns.py`,
`chat_api.py`, and the SSE layer for zero behavioural gain. The UI
flag is computed server-side from the same history-shape check.

### Decision: UI flag — server-provided `watchPending` on the chat payload

`chat_api.get_chat` computes `watchPending` (bool) from the chat's
messages via the shared dangling-watch-call helper. The UI never
parses history client-side. (Live SSE wiring is later-iteration work.)

## Iteration 2 — engine parking + dispatcher delivery + user block (code done)

Implemented (all files compile via `py_compile`):

1. **`chat_engine/context.py`**: added `WATCH_TOOL_NAMES`
   (`goal_watch`, `feature_watch`) and `is_watch_tool()`; replaced
   `_dangling_watch_call` with `_dangling_watch_calls` (returns ALL
   dangling watch calls in the last assistant message; empty list =
   not parked) plus a thin `_dangling_watch_call` wrapper. Placeholder
   machinery (`inject_watch_placeholder`, `watch_placeholder_text`,
   `_watch_subscription_for_chat`, `_watch_target_title`) still
   present — deletion is next iteration (scope item 4).
2. **`chat_engine/turn.py`**: watch tool calls are executed (the
   subscription registers) but their results are NOT appended (neither
   to the API view nor the store); after the tool loop, if any watch
   call ran the turn ends with `{"reply": "", "parked": True}` and
   `turn_completed` — no second model call. Removed the
   `inject_watch_placeholder` call from the user path.
3. **`watch_dispatcher/delivery.py`**: `_append_notification` now
   appends ONLY the real tool result against the ORIGINAL dangling
   call_id (found via `_find_dangling_call_id`, which reuses
   `_dangling_watch_calls`; falls back to a standalone result with
   `tool_call_id=None` when no dangling call exists). Deleted the
   synthetic assistant copy / fresh `watch_<uuid>` call_id path
   (`_tool_name`, `_tool_arguments`, `uuid`/`json` imports removed).
   `_remove_notification` deletes only the appended tool result (last
   message). `_delivered` checks the new shape: last message is a tool
   result whose `tool_call_id` matches a watch call in the preceding
   assistant message.
4. **`chat_api.py`**: `send_chat_message` calls new
   `_reject_if_watch_pending(store, chat_id)` which raises
   `ValueError` naming the pending watch (tool, target, condition)
   when `_dangling_watch_calls` finds a dangling call. `get_chat`
   sets `chat["watchPending"]`.
5. **`watch_dispatcher/core.py` / `evaluation.py`**: docstrings
   updated to the new contract.

### Test status (last run)

- `tests.test_watch_dispatcher`: 13 tests, **10 pass, 3 fail** —
  `test_manual_column_move_fires_via_sweep` was fixed (sweep returns
  1: the fire path delivers immediately, replay in the same pass sees
  the result already appended — assertion updated, NOT re-run yet);
  `test_notification_mid_turn_is_queued_and_delivered_in_order` and
  `test_three_goals_of_one_feature_fire_once_each` still fail:
  expected `[assistant, tool, assistant, tool]` but got
  `[assistant, assistant, tool, tool]`-style ordering. **Hypothesis
  (unverified)**: the queued delivery appends result A while call B
  is still the last message, so `_find_dangling_call_id` returns
  call A's id correctly, but the *second* delivery's result may be
  landing against the wrong call, OR the queue drain appends both
  results before... — actually the observed order suggests both
  assistant calls are stored first (they are, at park time) and the
  results append after, so the tail is `[a_call, b_call, resultA,
  resultB]` — the test's positional assumption (pairs) is simply wrong
  for the new contract. **Fix: rewrite the tail assertions to check
  membership/ids, not interleaved positions** (e.g. results are the
  last two messages, each `tool_call_id` in `{call_a, call_b}` in fire
  order). Same for the three-goals test.
- `tests.test_chat_resume`: NOT yet updated — `PlaceholderInjectionTest`
  (5 tests) asserts the deleted placeholder behaviour; must be
  rewritten to the user-path block contract (send rejected while
  parked; succeeds after the result lands). `EngineResumeTest` /
  `ApiResumeTest` should still pass (matched-pair resume unchanged).

## Iteration 3 — root-cause analysis of the two ordering failures (no code changed)

Re-ran `tests.test_watch_dispatcher`: same 2 failures (mid-turn queue,
three-goals), both asserting interleaved `[assistant, tool, ...]` pairs.

**Root cause found (verified by reading the code, not yet by a fix):**
the tests seed parked calls with `park_watch_call`, which calls
`chat_store.add_message` — but `add_message` does NOT commit the chat
connection (durability relies on the count-based `_COMMIT_EVERY = 10`
or the 1s flush timer, `chats/messages.py`). The dispatcher's delivery
path reads history through a **different connection** on the same file
(`_find_dangling_call_id` → `list_messages`), so it does not see the
uncommitted parked call: `_find_dangling_call_id` returns `None` and
`_append_notification` appends a **standalone result**
(`tool_call_id=None`). The stored tail is therefore
`[assistant_a, assistant_b, tool(None), tool(None)]` — exactly the
observed `'assistant' != 'tool'` failures. The production engine path
is unaffected (the engine parks via the same store, but the resume
reads through the same connection; and in production the parked call
is committed by the turn's own writes before the dispatcher fires).

Also verified this iteration (all read, no changes):
- `delivery.py` end-to-end: `_append_notification` / `_find_dangling_call_id`
  / `_remove_notification` / `_delivered` implement the new contract as
  PROGRESS iteration 2 recorded; `_delivered` checks the new pair shape
  (last message = tool result whose `tool_call_id` matches a watch call
  in the preceding assistant message).
- `turn.py` parking path: watch calls execute, no result appended
  (API view or store), turn ends `{"reply": "", "parked": True}` with
  `turn_completed` — matches the design.
- `turns.py` `on_complete`/`_fire_completions` and the drain/wait-drain
  machinery in `delivery.py` are consistent with the queue tests.
- `chats/store.py` `delete_chat` closes chat connections and removes the
  file; `_flush_commits` commits cached chat connections — the
  uncommitted-write hazard is specific to cross-connection reads within
  the flush window.

## Iteration 4 — dispatcher tests green; resume tests rewritten (one failure left)

1. **`test_watch_dispatcher.py` — 13/13 pass.** Two fixes:
   - Rewrote the tail assertions of `test_notification_mid_turn_is_queued_and_delivered_in_order`
     and `test_three_goals_of_one_feature_fire_once_each` to the new
     contract shape: parked calls stored first, results append after
     them in fire order; asserted by `tool_call_id` membership, not
     interleaved positions.
   - **Root cause of the ordering failures was NOT the uncommitted
     write** (iteration 3's hypothesis was wrong — `add_message`
     commits per message via `with conn:` in `chats/messages.py`).
     The real bug: `_dangling_watch_calls` in `chat_engine/context.py`
     only inspected the *last* assistant message, so with two parked
     calls the second delivery found no dangling call and appended a
     standalone result (`tool_call_id=None`). **Fixed in
     `context.py`**: `_dangling_watch_calls` now scans ALL assistant
     messages for unanswered watch calls (matches the design: park
     until *all* dangling watch calls have results). All 13 tests pass.
2. **`test_chat_resume.py` — `PlaceholderInjectionTest` rewritten as
   `WatchParkingTest`** (5 tests, per the new contract; placeholder
   scenarios deleted, covered by named surviving tests):
   - `test_watch_call_parks_the_turn` — engine parks: assistant message
     with the call persisted, no tool result, one model call,
     `parked=True`, subscription registered. **Currently FAILING**
     (0 subscription rows).
   - `test_send_message_rejected_while_watch_pending` — passes.
   - `test_send_message_succeeds_after_result_lands` — passes.
   - `test_get_chat_reports_watch_pending_flag` — passes.
   - `test_matched_pair_is_not_parked` — passes.
   - `EngineResumeTest` / `ApiResumeTest` (2 tests) still pass.

### Diagnosis of the remaining failure (in progress)

`test_watch_call_parks_the_turn` expects a `watch_subscriptions` row
after the engine executes `goal_watch`. The engine's dispatch path
(`tools/core/dispatch.py`) resolves the board store from
`<workspace>/ralphman/data/board.db` via `get_board_store`, NOT from
`paths.board_store` — so the real registration lands in a different
database than the test's template-backed `self.store`. Attempted fix
(already in the test's `setUp`): copy the template db to
`<tmpdir>/ralphman/data/board.db` before the turn. Still failing —
next step is to debug why (candidates: the copy happens but the
template copy's `journal_mode`/path handling differs; `execute_tool`
may not receive `chat_id` through `turn.py`'s call — check whether
`turn.py` passes `chat_id` into `execute_tool` at all, since
`dispatch.py`'s watch branch needs it; or the tool result is an
`error:` string that the parking path silently swallows — print
`outcome.result` in a quick standalone repro to see the actual tool
result). A standalone repro script was started but hit a mixin
`setUpClass` issue (`_template_tmpdir` missing — must call
`T.setUpClass()` before instantiating); rerun it that way.

## Iteration 5 — parking test fixed; placeholder machinery deleted

1. **`test_watch_call_parks_the_turn` now passes** — all 7
   `test_chat_resume` tests green. Root cause (found via standalone
   repro `repro_park.py`, still in the workspace — delete before
   committing): the test's `tmpdir` was a *second* mkdtemp, separate
   from the mixin's per-test dir, so the template copy landed in the
   wrong tree and `execute_tool` opened a fresh empty database at
   `<workspace>/ralphman/data/board.db` (`BoardStore` creates the file
   if missing) → `CardNotFoundError`. Fix: `WatchParkingTest.setUp`
   now builds the board store directly at
   `<tmpdir>/ralphman/data/board.db` (the same convention as
   `test_chat_engine_tools.py`) and the engine turn runs with
   `workspace=self.tmpdir`, so the real `goal_watch` registration
   lands in the store the test asserts against. Verified `turn.py`
   already passes `chat_id` into `execute_tool` (no production bug).
2. **Placeholder machinery deleted** (scope item 4): removed
   `inject_watch_placeholder`, `watch_placeholder_text`,
   `_watch_subscription_for_chat`, `_watch_target_title` from
   `chat_engine/context.py` and their exports from
   `chat_engine/__init__.py`. Also removed the now-unused singular
   `_dangling_watch_call` wrapper (its only caller was the deleted
   `inject_watch_placeholder`); `_dangling_watch_calls` is kept and
   used by `chat_api.py` and `watch_dispatcher/delivery.py`.
   Verified: no remaining references anywhere (grep clean).
3. Test runs: `test_chat_resume` (7) + `test_watch_dispatcher` (13) +
   `test_chat_engine_tools` + `test_chat_engine_turn` — 44 tests, all
   pass.

## Iteration 6 — UI waiting state done; full suite run; failures triaged

1. **UI (scope item 6) implemented**:
   - `static/partials/view-chat.html`: added
     `<p id="chat-watch-pending" class="chat-watch-pending" hidden>`
     between the message thread and the composer.
   - `static/css/chat.css`: `.chat-watch-pending` style (warn colour).
   - `static/js/chat.js`: `el.chatWatchPending`; `state.watchPending`;
     `updateComposerEnabled()` (Send disabled + textarea disabled +
     indicator visibility, driven by `turnRunning || watchPending`);
     `setWatchPending(pending)`; called from `open()` with
     `chat.watchPending`, cleared in `syncPanels()` when no chat is
     selected; `send()` is a no-op while pending; `setWatchPending`
     passed to the stream module's callbacks.
   - `static/js/events.js`: the reconnect payload now carries
     `watchPending: Boolean(chat.watchPending)`.
   - `static/js/chat-stream.js`: the reconnect handler calls
     `callbacks.setWatchPending(payload.watchPending)` (guarded).
   - `tests/chat.test.js`: 5 new tests (waiting indicator + disabled
     composer on open with `watchPending`; `send()` no-op while
     pending; normal chat hides indicator/enables composer; flag
     cleared on chat switch; reconciled on reconnect both ways).
2. **JS suite: 19/19 files pass** (`node ralphman/tests/run-all.js`).
3. **`repro_park.py` deleted** (scratch file).
4. **Full Python suite run** (`python run_tests.py`): 161 modules,
   2044 tests, **3 failing modules**:
   - `ralphman/tests/test_chat_engine_compaction` — 3 failures/errors
     (`test_compact_tool_records_compaction_without_echoing_summary`,
     `test_compact_tool_compacts_the_current_turns_results`,
     `test_mid_turn_compaction_strips_the_next_model_call`). All three
     expect a stored `tool` message for the `compact` call itself
     (`tool_call_id == "callc1"`). **Root cause (verified by reading
     the diff, not yet fixed)**: iteration 2's `turn.py` change moved
     `_add("tool", result, tool_call_id=call_id)` inside the `else`
     branch, so the `compact` branch (which previously fell through to
     `_add`) no longer persists its own tool result. Fix: in the
     `name == "compact"` branch of `turn.py`, also persist the tool
     result to the store (`_add("tool", result, tool_call_id=call_id)`)
     — the compact result is a normal tool result; only the API-view
     rebuild differs. The tests assert the STORE has the result, so
     the `_add` placement relative to the `messages` rebuild only
     matters for the API view (check `test_mid_turn_compaction...`,
     which asserts on the next model call's messages).
   - `tests/test_comment_reference_guardrail` and
     `tests/test_file_size_guardrail` — root causes NOT yet
     investigated (run them directly; determine whether goal 18's
     edits caused them).
   - `ralphman/tests/test_sse.py::test_chat_connection_receives_no_board_events`
     failed in one sequential run (`subscriber_count("board")` 1 != 0)
     but did NOT appear in the parallel run's failure list — likely a
     cross-test leak/flake; re-run in isolation to confirm.

## Iteration 7 — compaction fix + guardrail fixes (comment guardrail green; file-size split in progress)

1. **`turn.py` compact-result regression FIXED.** Iteration 2 had moved
   `_add("tool", result, tool_call_id=call_id)` inside the `else`
   branch, so the `compact` branch stopped persisting its own tool
   result. Fix: the `_add` now runs for every tool EXCEPT watch tools
   (`if not is_watch_tool(name): _add(...)`), placed after the
   compact-branch rebuild — restoring the exact pre-goal-18 ordering
   (the API-view rebuild reads the store BEFORE the compact result
   lands, which `test_mid_turn_compaction_strips_the_next_model_call`
   asserts). Verified: `test_chat_engine_compaction` +
   `test_chat_resume` + `test_watch_dispatcher` + `test_chat_engine_turn`
   + `test_chat_engine_tools` — 56 tests, all pass.
2. **Comment-reference guardrail FIXED** (`tests.test_comment_reference_guardrail` passes):
   rewrote every "Goal 18"/"goal 18"/"goal 19" reference in comments and
   docstrings across `chat_api.py`, `chat_engine/context.py`,
   `chat_engine/turn.py`, `static/js/{chat,chat-stream,events}.js`,
   `static/css/chat.css`, `tests/chat.test.js`,
   `tests/test_chat_resume.py`, `tests/test_watch_dispatcher.py`,
   `watch_dispatcher/{core,delivery}.py` (kept intent, dropped the
   numbers; "(goal 19)" → "(cancel-watch)").
3. **File-size guardrail (`tests.test_file_size_guardrail`) STILL FAILING**:
   `chat_api.py` 534 lines and `test_watch_dispatcher.py` 559/560 lines
   exceed the 500-line limit (both were under it at HEAD: 488 / 494).
   New allowlist entries are not allowed; tests may not be deleted.
   **Plan (analysis done, not yet executed):**
   - `chat_api.py`: move the three HTTP route bodies
     (`handle_chats_get` / `handle_chats_post` / `handle_chats_delete`,
     ~lines 448-534) into a new `ralphman/chat_api_routes.py` (or
     similar cohesive module); update `server.py`'s three call sites
     (lines ~142, ~231, ~271) and `test_module_split.py` (add the new
     module to the smoke test; `test_chat_api`'s name list does NOT
     include the handlers, so it stays valid). NOTE: `handle_chats_post`
     contains a duplicated dead `/stop` block (lines ~497-505, shadowed
     by the later real `/stop` block at ~506) — deleting the dead block
     saves ~9 lines and is behaviour-neutral.
   - `test_watch_dispatcher.py`: extract the shared fixture helpers
     (`make_chat`, `make_card`, `make_feature`, `subscribe`,
     `park_watch_call`, `subscription`, `wait_for`, `wait_for_turn_end`,
     `consume`, `start_blocking_turn`, `setUp`/`tearDown`) into a
     `watch_dispatcher_helpers.py` mixin next to `db_template.py`,
     following the existing `chat_endpoints_helpers.py` split pattern.
     No test deletion, no assertion merging.
   - Caution: many test modules reach through `chat_api.turn_manager_module`,
     `chat_api.chat_engine`, `chat_api.event_bus_module`,
     `chat_api.CHATS_CHANNEL` — those stay in `chat_api.py`; only the
     route handlers move.

## Iteration 8 — file-size splits done; full suite green; committed

1. **`chat_api.py` split (534 → 446 lines)**: the three HTTP route
   bodies (`handle_chats_get` / `handle_chats_post` /
   `handle_chats_delete`) moved to a new `ralphman/chat_api_routes.py`
   (calls back through `chat_api.<helper>`; `TurnBusyError` via
   `chat_api.TurnBusyError`). `server.py` imports `chat_api_routes` and
   its three call sites updated. The duplicated dead `/stop` block in
   `handle_chats_post` was dropped in the move (behaviour-neutral: the
   later real `/stop` block is the one that ever ran). `test_module_split`
   gained a `test_chat_api_routes` smoke test; `test_chat_api`'s name
   list unchanged (handlers were never in it).
2. **`test_watch_dispatcher.py` split (560 → 434 lines)**: the fixture
   lifecycle (`setUp`/`tearDown`) and all shared helpers
   (`make_chat`, `make_card`, `make_feature`, `subscribe`,
   `park_watch_call`, `subscription`, `wait_for`, `wait_for_turn_end`,
   `consume`, `start_blocking_turn`) moved to a new
   `ralphman/tests/watch_dispatcher_helpers.py`
   (`WatchDispatcherFixtureMixin`), following the existing
   `chat_endpoints_helpers.py` pattern. No test deleted, no assertion
   merged.
3. **Verification**: `tests.test_file_size_guardrail` passes; 13/13
   `test_watch_dispatcher`; 25/25 `test_chat_endpoints_*`; 16/16
   `test_module_split`; `test_sse` in isolation passes (the earlier
   board-subscriber failure was a cross-test flake, confirmed).
4. **Full suite green**: `python run_tests.py` — 161 modules, 2045
   tests, 0 failures; JS 19/19 files. Committed.

Goal 18 is complete: engine parks the turn on watch calls, dispatcher
delivers the real result against the original call_id, the user path is
blocked while a watch is pending, the placeholder machinery is deleted,
the replay marker matches the new pair shape, and the UI shows the
server-provided `watchPending` waiting state.