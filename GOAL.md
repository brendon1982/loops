# Goal 77: Optimistic in-place reorder on drop (fix the stale chat list)

Depends on goals 69–71 (done: position storage, reorder API, drag-and-drop
UI). Goal 78 (the global-channel publish) builds on this goal's client
changes.

## The bug this goal fixes

After dropping a chat in a new slot, the list does not update until a
manual refresh. The wiring looks complete — the server publishes
`chat_reordered` (`chat_api.py::reorder_chat`) and `chat.js` subscribes
and re-sorts — but the event is published on the **reordered chat's own
bus channel**, while the client has a **single EventSource**
(`events.js`: `attach(chatId)` and `attachChannel(channel)` are mutually
exclusive). In the common cases the browser is not subscribed to that
channel at all:

- no chat selected (`state.selected === null`): `refresh()` never
  attaches a chat stream, so no EventSource is open;
- the board view was visited recently: the stream is attached to
  `board`/`card-<id>`/`feature-<id>`, not the chat channel.

The event is published into the void; only a refetch (view switch or
reload) reconciles the list. The tests miss it because
`test_chat_endpoints.py` subscribes to the bus directly in-process and
`chat.test.js` emits on a stream stub — neither proves the browser is
listening.

## What to build

1. **Optimistic local update on drop** (`ralphman/static/js/chat.js`,
   the `reorderChat()` function): on API success, apply the new
   position to the chat in `state.chats`, then `sortChats()` and
   `renderList()` — the same in-place discipline as the existing
   `chat_updated` rename handling. The dragging tab updates
   immediately without depending on event delivery. The existing
   `chat_reordered` subscription stays (goal 78 makes it actually
   deliver cross-tab); the local update must be idempotent with it —
   applying the same position twice must not corrupt the order.

2. **Failure path unchanged**: on API error, keep the existing
   behaviour (refresh + error message) so a rejected reorder snaps
   back to the server's order.

3. **Tests** (`ralphman/tests/chat.test.js`):
   - drop on a new slot: the list re-renders in the new order
     immediately after the API call resolves, with no refetch and no
     stream event (assert `listChats` was not called again);
   - the local update is idempotent: emitting `chat_reordered` with
     the same position after the optimistic update leaves the order
     unchanged;
   - API failure: the list snaps back to the server order via the
     existing refresh path.

## Constraints

- Client-side only: no changes to the server, the event contract, or
  the API.
- Do not restructure the single-EventSource architecture in
  `events.js` — that is goal 78's territory.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Dropping a chat reorders the list instantly in the dragging tab,
  with no refresh needed; failures snap back; the suite is green.