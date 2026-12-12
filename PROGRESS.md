# Progress — Goal 68: compaction_recorded event

## Done

- `ralphman/chat_engine/tools_fn.py::_make_compact_fn`: after a successful
  `store.record_compaction`, publishes `compaction_recorded` on the chat's
  bus channel via `events.bus.publish` (same shared-bus path as
  `chat_updated`), payload `{"chatId": <id>, "toolCallIds": [<ids>]}`.
  Publish is wrapped in try/except so a bus failure never breaks the turn;
  it fires immediately after the record, before any downstream validation.
- `ralphman/static/js/events.js`: added `compaction_recorded` to
  `KNOWN_EVENTS` (the server-declared chat-stream event registry the SSE
  client wires listeners from).
- `ralphman/tests/events.test.js`: extended the "registers a listener for
  every known chat event type" regression test with `compaction_recorded`.
- `ralphman/tests/test_chat_engine_compaction.py`: two new tests —
  - `test_compaction_recorded_event_published_on_success`: runs a turn
    with a compact tool call over two seeded tool results; subscribes to
    the chat's bus channel before the turn and asserts exactly one
    `compaction_recorded` event with the correct `chatId` and
    `toolCallIds == ["call1", "call2"]` (chronological order).
  - `test_compaction_recorded_event_not_published_on_refusal`: a refused
    compact (nothing compactable) publishes no event.

## Verification

- `python run_tests.py --python-only ralphman`: PASS (897 tests, 85
  modules; test_chat_engine_compaction now 14 tests).
- `node ralphman/tests/run-all.js`: 18/18 JS test files passed.

No behavior change to the stored transcript or the full-fetch flagging
path (`chat_api._mark_compacted_messages` untouched).