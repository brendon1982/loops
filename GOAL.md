# Goal 78: Deliver chat_reordered on a channel the client actually listens to

Depends on goal 77 (done: the optimistic in-place update on drop).

## Context

Goal 77 fixed the dragging tab (optimistic local update). This goal
fixes **other tabs/windows**: today `chat_api.py::reorder_chat`
publishes `chat_reordered` on the reordered chat's own bus channel
(`bus.publish(chat_id, ...)`), but the client has a single EventSource
(`events.js`) that is attached to a chat channel only when that exact
chat is open — so a reorder in tab 1 never reaches tab 2's list. The
`chat_reordered` subscription in `chat.js` is currently dead weight in
the common case.

## What to build

1. **Server: publish on a global channel** (`ralphman/chat_api.py`):
   in `reorder_chat`, additionally publish `chat_reordered` on a
   global channel that any tab can listen to. Preferred shape: a new
   plain bus channel named `chats` (`bus.publish("chats", "chat_reordered",
   {...})`) alongside — or instead of — the per-chat publish. Decide
   deliberately: keeping the per-chat publish preserves the existing
   contract for the open-chat case; dropping it simplifies, since the
   client will listen on the global channel. Either way, document the
   choice in the docstring.
   - `sse.py`'s channel validation must accept the new channel name
     (check `validate_sse_channel` and extend it; the board channels
     `board`/`card-<id>`/`feature-<id>` are the precedent).
   - `events.js`'s `BOARD_EVENTS`/`KNOWN_EVENTS` lists: add
     `chat_reordered` to the channel event list so the client's
     channel dispatch recognises it (check how unknown channel events
     are handled and follow the existing pattern).

2. **Client: listen on the global channel regardless of selection**
   (`ralphman/static/js/events.js` + `chat.js`): the chat view's
   `chat_reordered` handler must receive the event even when no chat
   is selected and even when the stream is attached to a board
   channel. The single-EventSource constraint means the chat view
   cannot simply open a second stream — pick the smallest approach
   that works, e.g.:
   - when the chat view is active and no chat is selected, attach the
     stream to the `chats` channel (`attachChannel("chats")`), and
     re-attach to the chat channel when a chat is selected; or
   - mirror the board's pattern of wrapping channel events so the
     chat view reconciles from whichever channel is live.
   Whatever is chosen, the existing `chat_reordered` handler in
   `chat.js` (re-sort + renderList) must fire on it, and goal 77's
   optimistic update must remain idempotent with it.

3. **Tests**:
   - `ralphman/tests/test_chat_endpoints.py`: a subscriber on the
     global channel receives `chat_reordered` when a chat is
     reordered (and the per-chat behaviour matches the documented
     decision);
   - `ralphman/tests/chat.test.js`: with the stream attached to the
     global channel (no chat selected), emitting `chat_reordered`
     re-sorts the list;
   - SSE channel validation test for the new channel name if
     `test_sse.py` covers channel acceptance.

## Constraints

- Do not restructure the single-EventSource architecture beyond what
  this goal needs; `attach`/`attachChannel` keep their semantics.
- The event payload shape (`{chatId, position}`) stays the same.
- Goal 77's optimistic update stays; this goal adds delivery, it does
  not replace the local update.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- A reorder in one tab updates the chat list in every other open tab
  without a refresh, the per-chat publish behaviour is documented and
  tested, and the suite is green.