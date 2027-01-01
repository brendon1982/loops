#!/usr/bin/env python3
"""Mid-turn injection tests for the chat engine (ralphman/chat_engine/turn.py):
the ``drain_queued`` / ``clear_stop_flag`` seams pick up queued user
messages at the engine's two injection boundaries — the loop top (next
to the cancel check) and after a complete tool-call batch — and never
at any other point.

A user message must never land between an assistant message with
pending tool calls and its results (API contract violation), so the
boundary shape is asserted explicitly here: what the model's NEXT call
sees, what is stored, and when the stop flag is cleared.

The queue dispatcher is faked via the injected ``drain_queued``
callable (the engine never imports it); the stop-flag clear is faked
via ``clear_stop_flag``. The model is faked via ``chat_fn``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_injection -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Per-module guards (network + chat-store flush), installed below.
from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()


from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)


def _feature_watch_call(testcase, call_id="watch_evt"):
    """A parked-shape ``feature_watch`` call against a real board store.

    The engine passes the server board path explicitly to every turn
    (``tools_fn._server_board_path`` reads ``paths.BOARD_DB_FILE``,
    sandboxed into the test's tmpdir by the harness), so the watch
    tool reads THAT database — the feature must be created there,
    never in the live data dir.
    """
    import ralphman.paths as paths
    from tools.feature_board.board_support import get_board_store
    board = get_board_store(paths.BOARD_DB_FILE, testcase.tmpdir)
    assert not (isinstance(board, str) and board.startswith("error:")), \
        "board store helper failed: %s" % (board,)
    card = board.create_feature("Ship the widget")
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "feature_watch",
            # ``complete`` — a valid feature condition (``done`` is
            # the goal-watch vocabulary; the tool validates it).
            "arguments": '{"feature_id": "%s", "until": "complete"}'
            % card["id"],
        },
    }


def _write_call(call_id, path=None):
    """One ``write_file`` tool call with content unique per call id."""
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "write_file",
                     "arguments": '{"path": "%s", "content": "%s"}'
                     % (path or "note_%s.txt" % call_id, call_id)},
    }


class _FakeQueue:
    """The injected drain seam: queued batches come out in order.

    ``batches`` is a list of record lists; each drain call pops and
    returns the head batch (empty list forever after). Every drain is
    recorded so the tests can assert WHEN the engine polled.
    """

    def __init__(self, *batches):
        self.batches = [list(b) for b in batches]
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.batches.pop(0) if self.batches else []


class _PopAllQueue:
    """A drain seam backed by the store's REAL queued table.

    The spawn path (``chat_api.turns._run_engine_turn``) wires the
    injection seam to ``store.drain_queued`` — pop-all-rows-in-
    insertion-order — not to a canned batch list. This stand-in calls
    the real method, so the wiring test exercises the same delivery
    helper (pop, persist, return in order) the engine will meet in
    production; an empty queue returns [] and the engine moves on.
    """

    def __init__(self, store, chat_id):
        self.store = store
        self.chat_id = chat_id
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.store.drain_queued(self.chat_id)


def _enqueue_after_first_call(fn, queue, batch):
    """Wrap a chat_fn so ``batch`` joins the queue after call 1 returns.

    From the engine's perspective the message was enqueued while the
    model call was in flight (nothing runs between the call's return
    and the next boundary), which is exactly the race the boundary
    rules must survive.
    """
    state = {"count": 0}

    def wrapped(*args, **kwargs):
        state["count"] += 1
        response = fn(*args, **kwargs)
        if state["count"] == 1:
            queue.batches.append(batch)
        return response

    return wrapped


def _record(text, attachments=None, row_id=None):
    # ``id`` mirrors the queue row's real shape (store records carry
    # one): the injection boundary publishes ``queue_removed`` with it.
    return {"id": row_id, "text": text, "attachments": attachments}


class InjectionBoundaryTest(ChatEngineTestCase):
    """The injection seams and their boundary placement."""

    def test_queued_batch_injects_after_tool_batch_in_order(self):
        # The model batches two tool calls; a queued pair lands after
        # the batch. Both tool results must be persisted BEFORE the
        # injection, both messages must reach the model's next call in
        # insertion order, and the stop flag clears once per batch.
        responses = [
            {"content": "", "tool_calls": [
                _write_call("call1"), _write_call("call2")]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        # The queue is empty at the loop top (before the first model
        # call); the batch "arrives" while the model call is in flight
        # and is picked up at the post-batch boundary.
        queue = _FakeQueue()
        chat_fn = _enqueue_after_first_call(
            chat_fn, queue, [_record("first"), _record("second")])
        cleared = []
        result = self._turn(
            chat_fn,
            drain_queued=queue,
            clear_stop_flag=lambda: cleared.append(True))

        self.assertEqual(result["reply"], "done")
        stored = self.store.list_messages(self.chat["id"])
        roles = [m["role"] for m in stored]
        # user, assistant(batch), tool, tool, user, user, assistant.
        self.assertEqual(
            roles,
            ["user", "assistant", "tool", "tool", "user", "user",
             "assistant"])
        self.assertEqual(
            [m["content"] for m in stored if m["role"] == "user"],
            ["hello", "first", "second"])
        # The model's second call saw both tool results AND both
        # injected messages, in insertion order.
        second_call = [m for m in calls["all_messages"][1]
                       if m["role"] != "system"]
        # The last four API messages: the two tool results, then the
        # two injected user messages, in insertion order (the batch
        # assistant message has empty content — a user message's
        # content is the discriminator, not the assistant's).
        self.assertEqual([m["role"] for m in second_call[-4:]],
                         ["tool", "tool", "user", "user"])
        self.assertEqual([m["content"] for m in second_call[-4:]],
                         ["ok: wrote 5 bytes to note_call1.txt (mode=create)"
                          "\ntotal_size: 5 bytes",
                          "ok: wrote 5 bytes to note_call2.txt (mode=create)"
                          "\ntotal_size: 5 bytes",
                          "first", "second"])
        # One clear for the whole batch — not one per message.
        self.assertEqual(cleared, [True])

    def test_injected_row_publishes_queue_removed_per_id(self):
        # The injection pops the row and persists it as a user
        # message: each injected record publishes ``queue_removed``
        # (its id) on the chat's channel so the strip row the earlier
        # ``queued`` event appended is dropped in place — no stale row
        # survives the turn when the end-of-turn dispatch finds an
        # empty queue.
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "done"},
        ]
        chat_fn, _calls = fake_chat_fn(responses)
        queue = _FakeQueue()
        chat_fn = _enqueue_after_first_call(
            chat_fn, queue,
            [_record("first", row_id="qrow1"),
             _record("second", row_id="qrow2")])
        events = []
        self._turn(chat_fn, drain_queued=queue, emit=lambda t, p: events.append((t, p)),
                   clear_stop_flag=lambda: None)
        removed = [(t, p) for t, p in events if t == "queue_removed"]
        self.assertEqual(
            removed,
            [("queue_removed", {"chatId": self.chat["id"], "id": "qrow1"}),
             ("queue_removed", {"chatId": self.chat["id"], "id": "qrow2"})])
        # One publish per injected row — the strip must drop each row
        # exactly where it was appended.
        self.assertEqual(len(removed), 2)

    def test_injected_attachment_is_persisted(self):
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "done"},
        ]
        chat_fn, _calls = fake_chat_fn(responses)
        attachments = [{"type": "image", "data": "abc"}]
        queue = _FakeQueue()
        chat_fn = _enqueue_after_first_call(
            chat_fn, queue, [_record("see this", attachments)])
        self._turn(chat_fn, drain_queued=queue,
                   clear_stop_flag=lambda: None)
        injected = [m for m in self.store.list_messages(self.chat["id"])
                    if m["role"] == "user" and m["content"] != "hello"]
        self.assertEqual(len(injected), 1)
        self.assertEqual(injected[0]["content"], "see this")
        self.assertEqual(injected[0]["attachments"], attachments)

    def test_default_seam_never_injects(self):
        # With the seam absent (every existing caller), nothing is
        # ever injected: the stored shape is the plain
        # user/assistant/tool/assistant turn.
        responses = [
            {"content": "", "tool_calls": [_write_call("call1")]},
            {"content": "done"},
        ]
        chat_fn, _calls = fake_chat_fn(responses)
        result = self._turn(chat_fn)
        self.assertEqual(result["reply"], "done")
        roles = [m["role"]
                 for m in self.store.list_messages(self.chat["id"])]
        self.assertEqual(roles, ["user", "assistant", "tool", "assistant"])

    def test_message_enqueued_during_model_call_waits_for_next_boundary(self):
        # Boundary proof (mid model call): the "queue" gains a batch
        # while the FIRST model call is in flight. The drain that was
        # already running for the loop top must not see it; it lands
        # at the loop top before the SECOND model call — never between
        # the call and its results. Here there is no tool batch, so
        # the only legal pickup is the next loop top.
        queue_state = {"count": 0, "seen_at_call": []}
        queue = _FakeQueue()

        def spy_chat_fn(base_url, api_key, model, messages, **kwargs):
            queue_state["seen_at_call"].append(
                [m["content"] for m in messages if m["role"] == "user"])
            # "Enqueued" while the model call is in flight.
            queue.batches.append([_record("mid-call")])
            return {"content": "done"}

        result = self._turn(spy_chat_fn, drain_queued=queue,
                            clear_stop_flag=lambda: None)
        # The turn ran to completion from a single model call: the
        # message that appeared DURING the call was never injected —
        # there is no later boundary in a tool-less turn, so it stays
        # queued for the next turn.
        self.assertEqual(result["reply"], "done")
        self.assertEqual(queue.calls, 1)
        self.assertEqual(queue.batches, [[_record("mid-call")]])
        # The loop top saw the empty queue: the model call saw only
        # the user message.
        self.assertEqual(queue_state["seen_at_call"], [["hello"]])
        self.assertEqual(
            [m["content"] for m in self.store.list_messages(self.chat["id"])
             if m["role"] == "user"],
            ["hello"])

    def test_no_injection_mid_batch_between_call_and_result(self):
        # Boundary proof (mid batch): a three-call batch, and the
        # drain gains its batch DURING the second tool call (via the
        # workspace the tool writes into — the call itself appends to
        # the fake queue through a side effect is impossible, so the
        # queue is pre-loaded and the engine must simply not poll
        # mid-batch: with the batch already pending, exactly ONE
        # post-batch injection follows and every tool result precedes
        # it).
        responses = [
            {"content": "", "tool_calls": [
                _write_call("call1"), _write_call("call2"),
                _write_call("call3")]},
            {"content": "done"},
        ]
        chat_fn, calls = fake_chat_fn(responses)
        queue = _FakeQueue()
        chat_fn = _enqueue_after_first_call(chat_fn, queue, [_record("late")])
        self._turn(chat_fn, drain_queued=queue,
                   clear_stop_flag=lambda: None)
        stored = self.store.list_messages(self.chat["id"])
        roles = [m["role"] for m in stored]
        # ALL three tool results land before the injected message.
        self.assertEqual(
            roles,
            ["user", "assistant", "tool", "tool", "tool", "user",
             "assistant"])
        # The injected message comes after the LAST tool result.
        self.assertEqual(stored[5]["content"], "late")
        # The model's second call sees all results before the message.
        second_call = [m for m in calls["all_messages"][1]
                       if m["role"] != "system"]
        self.assertEqual([m["role"] for m in second_call],
                         ["user", "assistant", "tool", "tool", "tool",
                          "user"])

    def test_watch_parked_turn_defers_injection(self):
        # The batch carries a watch call: the turn parks, the
        # dangling watch call blocks the post-batch boundary, and the
        # loop top never runs again. The queue stays intact for the
        # resume turn — nothing injected, no stop-flag clear.
        watch_call = {
            "id": "watch1",
            "type": "function",
            "function": {"name": "feature_watch",
                         "arguments": "{}"},
        }
        # A real feature for the watch call (the tool validates the
        # target exists before registering). The engine passes the
        # server board path (``paths.BOARD_DB_FILE``, sandboxed into
        # the test's tmpdir) explicitly to every turn, so the feature
        # must be created in THAT database — never in the live data
        # dir. The store is built through the same helper the tools
        # use, so the seeding path matches production resolution.
        import ralphman.paths as paths
        from tools.feature_board.board_support import get_board_store
        board = get_board_store(paths.BOARD_DB_FILE, self.tmpdir)
        self.assertFalse(
            isinstance(board, str) and board.startswith("error:"),
            "board store helper failed: %s" % (board,))
        card = board.create_feature("Ship the widget")
        watch_call["function"]["arguments"] = (
            '{"feature_id": "%s"}' % card["id"])
        chat_fn, calls = fake_chat_fn([
            {"content": "watching", "tool_calls": [_write_call("call1"),
                                                   watch_call]}])
        # The queue is empty at the loop top; the record "arrives"
        # while the (parking) model call runs.
        queue = _FakeQueue()
        chat_fn = _enqueue_after_first_call(
            chat_fn, queue, [_record("while parked")])
        cleared = []
        result = self._turn(
            chat_fn,
            drain_queued=queue,
            clear_stop_flag=lambda: cleared.append(True))

        self.assertTrue(result.get("parked"))
        self.assertEqual(calls["count"], 1)
        # One drain ran (the loop top, before the first model call —
        # the queue was empty then); the post-batch boundary was
        # skipped for the parked turn.
        self.assertEqual(queue.calls, 1)
        # Nothing injected; the queued record is still in the fake.
        self.assertEqual(queue.batches, [[_record("while parked")]])
        roles = [m["role"]
                 for m in self.store.list_messages(self.chat["id"])]
        self.assertEqual(roles, ["user", "assistant", "tool"])
        self.assertEqual(cleared, [])

    def test_watch_parked_turn_publishes_watch_parked(self):
        # The park path emits `watch_parked` on the chat's channel
        # alongside turn_completed, carrying the structured fields the
        # client's waiting banner renders: chatId, the watch tool name,
        # the target id, and the condition.
        watch_call = _feature_watch_call(self)
        chat_fn, _calls = fake_chat_fn([
            {"content": "watching", "tool_calls": [watch_call]}])
        events = []
        result = self._turn(chat_fn, emit=lambda t, p: events.append((t, p)))

        self.assertTrue(result.get("parked"))
        types = [t for t, _ in events]
        self.assertIn("watch_parked", types)
        self.assertIn("turn_completed", types)
        # The park notification precedes the terminal event.
        self.assertLess(types.index("watch_parked"),
                        types.index("turn_completed"))
        payload = dict(events[types.index("watch_parked")][1])
        self.assertEqual(payload.pop("chatId"), self.chat["id"])
        self.assertEqual(payload["name"], "feature_watch")
        self.assertEqual(payload["target"],
                         watch_call["function"]["arguments"]
                         .split('"')[3])
        self.assertEqual(payload["until"], "complete")

    def test_watch_parked_failed_emit_does_not_break_the_turn(self):
        # The bus publish can fail (chat_api.turns wires the emit seam
        # straight to the bus with no guard); the park notification is
        # a hint — a raising emit must never break the parked turn.
        watch_call = _feature_watch_call(self)
        chat_fn, _calls = fake_chat_fn([
            {"content": "watching", "tool_calls": [watch_call]}])

        def emit(event_type, payload):
            if event_type == "watch_parked":
                raise RuntimeError("bus exploded")

        result = self._turn(chat_fn, emit=emit)

        self.assertTrue(result.get("parked"))
        self.assertEqual(result["reply"], "")
        # The turn still parked cleanly: exactly one model call and the
        # dangling watch call persisted without a tool result.
        stored = [m["role"]
                  for m in self.store.list_messages(self.chat["id"])]
        self.assertEqual(stored, ["user", "assistant"])


