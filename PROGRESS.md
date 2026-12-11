# Progress — Goal 78: chat_reordered on a channel the client listens to

## Done this iteration

**Server**
- `ralphman/chat_api.py`: added `CHATS_CHANNEL = "chats"`; `reorder_chat`
  now publishes `chat_reordered` on the global `chats` bus channel
  INSTEAD of the per-chat channel. Decision documented in the docstring:
  the client listens on the global channel (the chat view attaches to it
  whenever no chat is selected), so the per-chat publish was dead weight
  and was dropped — one delivery path.
- `ralphman/sse.py`: `validate_sse_channel` accepts `chats` (always
  valid, like `board`); error message and docstrings updated. Imports
  `chat_api` for the constant (no circular import; verified).

**Client**
- `ralphman/static/js/events.js`: removed `chat_reordered` from
  `KNOWN_EVENTS` (chat stream); added `CHAT_CHANNEL_EVENTS =
  ["chat_reordered"]`; `connectChannel` registers `CHAT_CHANNEL_EVENTS`
  when the channel is `"chats"`, `BOARD_EVENTS` otherwise.
- `ralphman/static/js/chat.js`: `syncPanels()` now calls
  `stream.attachChannel("chats")` instead of `stream.attach(null)` when
  no chat is selected, so the list stays live for cross-tab reorders.
  `refresh()` still re-attaches to the selected chat when one is
  selected. Updated the goal-77 comment to reflect global-channel
  delivery. Goal 77's optimistic update untouched (idempotent with the
  event handler).

**Tests**
- `test_chat_endpoints.py`: reorder test now subscribes on the `chats`
  channel; new test asserts the per-chat channel receives NOTHING
  (documents the drop decision).
- `test_board_sse.py`: new `test_chats_channel_is_valid` (channel
  accepted, subscribes, unsubscribes cleanly).
- `events.test.js`: new tests — `chat_reordered` dispatches on the
  `chats` channel stream; the `chats` channel does not register board
  listeners.
- `chat.test.js`: stream stub gained `attachChannel`/`attachedChannels`;
  new tests — chats channel attached when no chat selected,
  `chat_reordered` on it re-sorts the list, selecting a chat
  re-attaches the chat stream. Updated two pre-existing tests that
  assumed `attach(null)` (refresh-with-no-selection now expects `[]`
  chat attaches; the real-EventSource context_usage test now expects
  the initial `chats` source then the chat source).

## Verification run

- `node tests/run-all.js`: 16/16 files PASS.
- `python run_tests.py`: JS PASS; Python 1447 tests, 1 failure:
  `test_coordinator.SchedulerIntegrationTest.test_failed_goal_halts_queue_until_flag_clears`
  — UNRELATED to goal 78 (coordinator/scheduler timing; goal 78 touches
  chat_api/sse/chat.js/events.js only). It passed in isolation on a
  stashed (clean) tree, suggesting flakiness under parallel load rather
  than a regression.

## Final verification (this iteration)

- `test_failed_goal_halts_queue_until_flag_clears` run 5x in isolation:
  OK every time — confirmed flaky under parallel load, not a regression.
- `python run_tests.py` full suite: **PASS** — 67 python modules,
  1447 tests, 0 failures; JS 16/16 test files passed.
- Committed as Goal 78.

## Next step

None — goal complete.