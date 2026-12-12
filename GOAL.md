# Goal 70: Verify live compacted markers end-to-end

Depends on goals 68 and 69 (server event + client in-place marking).
Integration verification for the live compacted-marker feature:
confirm the markers appear live, survive re-renders, reach a second
tab, and nothing regressed.

## Budget

Maximum 10 iterations, 50 steps per iteration. This is a verification
goal; most iterations should be spent tracing and testing, not
rewriting.

## Checklist

1. Run the full Python test suite (ralphman/tests/) and the JS test
   suite (ralphman/tests/chat.test.js and any other JS tests). All
   green.
2. Trace the end-to-end flow in code: compact tool call ->
   `record_compaction` -> `compaction_recorded` published -> client
   marks bubbles in place -> local cache updated -> subsequent full
   re-render (reconnect / reconcile / chat open) shows the same
   markers with no duplication or flicker.
3. Confirm the event reaches a second tab: the publish goes through
   the shared bus (not a per-connection emit), and the client guard
   only filters by chatId, not by which tab initiated the turn.
4. Confirm no regression of the existing behaviours:
   - `ralphman/tests/test_chat_endpoints.py` (~line 223): get_chat
     marks compacted messages.
   - `ralphman/tests/chat.test.js` (~line 907): marker rendering on
     full fetch.
   Both still pass unchanged.
5. Edge cases:
   - Compaction recorded while the chat is NOT the selected chat: no
     crash, cache stays consistent.
   - Duplicate `compaction_recorded` delivery: idempotent marking.
   - Event arrives before the tool bubble is rendered: the cache
     update must cover it so the marker appears when the bubble is
     later rendered.
6. Fix anything found. If a fix touches code owned by goal 68 or 69,
   note it in a comment on the relevant card/commit message.

## Definition of done

- All suites green.
- The trace in step 2 verified line-by-line against the code.
- Edge cases in step 5 each have a test or a documented manual
  verification.
- Commit with a concise message describing what was verified/fixed.
