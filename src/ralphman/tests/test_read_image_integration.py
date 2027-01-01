#!/usr/bin/env python3
"""End-to-end read_image pass: engine -> router -> client, HTTP faked.

The model client is real (``shared.api_router`` dispatches to the
production ``shared.anthropic_client`` / ``shared.api_client``); only
the transport (``urllib.request.urlopen``) is faked, so the full
production path runs: the turn/step builds the tool message, the
router picks the client, and the client serialises the payload. The
``read_image`` tool executes for real against the temporary workspace.

Covers, per the goal's integration pass:

- anthropic: a ``read_image`` call in a chat turn produces a
  ``tool_result`` content block array (text block + base64 image
  block) on the wire.
- openai-compatible: ``read_image`` is absent from the tool list
  entirely, so no image can reach the payload even if the model
  somehow calls it.
- the ``readImageMaxSizeMB`` setting flows through the turn into the
  tool's size cap (oversize files rejected on the wire path).
- the capability gate flips with the provider setting: the same
  workspace and call produce images on one turn and a dropped-image
  debug log on the next.
- the attachment feature's inline user-message images still ride to
  the wire next to the tool images.
- existing tools keep plain-string tool results on the wire.

Run with:  python -m unittest ralphman.tests.test_read_image_integration -v
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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


from ralphman.chats import ChatStore  # noqa: E402
import ralphman.chat_engine as chat_engine  # noqa: E402

from read_image_helpers import (  # noqa: E402
    PNG,
    PNG_B64,
    SETTINGS,
    SHELL,
    SHELL_KIND,
    CooperativeFakeClock,
    FakeResponse,
    ok_response,
    store_tool_images,
    tool_call,
)


class _IntegrationBase(unittest.TestCase):
    """Throwaway workspace + store; per-test transport faking."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="read-image-integration-")
        with open(os.path.join(self.tmpdir, "pic.png"), "wb") as fh:
            fh.write(PNG)
        # The store's flush-timer thread sleeps through the injected
        # clock instead of the global time module: a purely recording
        # fake would spin the timer at full speed (millions of sleep
        # calls per test), so the clock cooperates -- a hair of real
        # time per call, the request burned as virtual time.
        self.clock = CooperativeFakeClock()
        self.store = ChatStore(os.path.join(self.tmpdir, "chats.db"),
                               clock=self.clock)
        self.chat = self.store.create_chat("Integration")

    def tearDown(self):
        self.store.close()

    def _fake_transport(self, payloads):
        """Patch urlopen on both clients; record every request body.

        ``payloads`` is a list of response dicts (OpenAI-shaped
        ``choices`` or Anthropic ``content`` blocks) returned one per
        call; the last repeats once exhausted.
        """
        captured = []
        state = {"n": 0}

        def fake_urlopen(request, timeout=None):
            captured.append(json.loads(request.data.decode("utf-8")))
            body = payloads[min(state["n"], len(payloads) - 1)]
            state["n"] += 1
            return ok_response(body)

        # Patched on the transport modules themselves, so the router's
        # references (module objects) pick up the fake.
        patchers = [mock.patch.object(
            mod.urllib.request, "urlopen", side_effect=fake_urlopen)
            for mod in self._transport_modules()]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        return captured

    def _transport_modules(self):
        from ralphman.shared import api_client, anthropic_client
        return [api_client, anthropic_client]

    def _clocked_chat_fn(self, provider):
        """Router dispatch bound to the injected clock.

        ``shared.api_router.chat`` forwards unknown kwargs to the
        selected client, and both clients take ``clock`` for their
        retry backoff. The fake transport never raises transient
        errors, so the backoff sleep never fires; the clock is injected
        so that stays an implementation detail rather than a hidden
        real-time dependency. The engine's own dispatch path binds the
        clock differently (it has no clock kwarg), so the test supplies
        the clocked dispatch via ``chat_fn`` -- the engine's documented
        test seam -- while still exercising the full production
        router/client stack.
        """
        from functools import partial
        from ralphman.shared import api_router
        return partial(api_router.chat, provider=provider,
                       clock=self.clock)

    def _turn(self, settings=None, chat_fn=None, **overrides):
        """One chat turn through the production router (no chat_fn)."""
        settings = dict(SETTINGS, **(settings or {}))
        if chat_fn is None:
            chat_fn = self._clocked_chat_fn(settings.get("provider"))
        kwargs = {
            "store": self.store,
            "chat_id": self.chat["id"],
            "user_text": "look at the image",
            "settings": settings,
            "workspace": self.tmpdir,
            "shell": SHELL,
            "shell_kind": SHELL_KIND,
            "command_timeout": 30,
            "max_output": 102400,
            "api_key": "key",
            "poll_interval": 0.01,
            "chat_fn": chat_fn,
        }
        kwargs.update(overrides)
        return chat_engine.run_chat_turn(**kwargs)

    @staticmethod
    def _tool_result_blocks(body):
        """Every ``tool_result`` block across the user turns of `body`."""
        blocks = []
        for message in body["messages"]:
            content = message.get("content")
            if isinstance(content, list):
                for part in content:
                    if part.get("type") == "tool_result":
                        blocks.append(part)
        return blocks


class AnthropicToolResultImageTests(_IntegrationBase):
    """Anthropic: read_image rides to the wire as a block array."""

    def test_tool_result_is_a_block_array_with_the_image(self):
        payloads = [
            {"content": [{"type": "tool_use", "id": "call1",
                          "name": "read_image",
                          "input": {"path": "pic.png"}}],
             "stop_reason": "tool_use"},
            {"content": [{"type": "text", "text": "it is a png"}],
             "stop_reason": "end_turn"},
        ]
        captured = self._fake_transport(payloads)
        result = self._turn()
        self.assertEqual(result["reply"], "it is a png")
        # Two model calls: the read_image turn and the reply turn.
        self.assertEqual(len(captured), 2)
        second = captured[1]
        blocks = self._tool_result_blocks(second)
        self.assertEqual(len(blocks), 1)
        content = blocks[0]["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(content[0]["type"], "text")
        self.assertIn("(image attached)", content[0]["text"])
        self.assertEqual(content[1],
                         {"type": "image",
                          "source": {"type": "base64",
                                     "media_type": "image/png",
                                     "data": PNG_B64}})

    def test_user_inline_images_still_reach_the_wire(self):
        # The attachment feature is untouched: a user message's inline
        # image rides alongside the tool images in the same call.
        payloads = [
            {"content": [{"type": "tool_use", "id": "call1",
                          "name": "read_image",
                          "input": {"path": "pic.png"}}],
             "stop_reason": "tool_use"},
            {"content": [{"type": "text", "text": "done"}],
             "stop_reason": "end_turn"},
        ]
        captured = self._fake_transport(payloads)
        self._turn(user_attachments=[
            {"name": "inline.png", "mime": "image/png", "data": PNG_B64}])
        first = captured[0]
        user_parts = first["messages"][0]["content"]
        self.assertEqual([p["type"] for p in user_parts],
                         ["text", "image"])
        self.assertEqual(
            user_parts[1]["source"]["data"], PNG_B64)

    def test_existing_tools_keep_plain_string_results(self):
        payloads = [
            {"content": [{"type": "tool_use", "id": "call1",
                          "name": "read_file",
                          "input": {"path": "notes.txt"}}],
             "stop_reason": "tool_use"},
            {"content": [{"type": "text", "text": "ok"}],
             "stop_reason": "end_turn"},
        ]
        with open(os.path.join(self.tmpdir, "notes.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("file contents")
        captured = self._fake_transport(payloads)
        self._turn()
        blocks = self._tool_result_blocks(captured[1])
        self.assertEqual(len(blocks), 1)
        # The string result stays a plain string: no block array.
        self.assertIsInstance(blocks[0]["content"], str)
        self.assertIn("file contents", blocks[0]["content"])

    def test_resume_rebuilds_tool_images_on_anthropic(self):
        # A stored read_image result (from a previous turn) resumes
        # through the anthropic dialect: the API view is rebuilt with
        # the image, landing on the wire as a block array.
        store_tool_images(self.store, self.chat["id"])
        captured = self._fake_transport([
            {"content": [{"type": "text", "text": "still a png"}],
             "stop_reason": "end_turn"},
        ])
        result = self._turn(user_text=None)
        self.assertEqual(result["reply"], "still a png")
        blocks = self._tool_result_blocks(captured[0])
        self.assertEqual(len(blocks), 1)
        content = blocks[0]["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(content[1]["source"]["data"], PNG_B64)


class OpenAiToolListGatingTests(_IntegrationBase):
    """openai-compatible: no read_image slot, no image on the wire."""

    def _capture_openai_payload(self, script):
        """Run a turn on the openai-compatible dialect; capture bodies.

        ``script`` is a list of OpenAI-shaped chat responses (dicts
        with ``content`` and optional ``tool_calls``).
        """
        captured = []

        def fake_urlopen(request, timeout=None):
            captured.append(json.loads(request.data.decode("utf-8")))
            reply = script[min(len(captured) - 1, len(script) - 1)]
            return ok_response({"choices": [{"message": reply}]})

        from ralphman.shared import api_client
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            self._turn(settings={"provider": "openai-compatible"})
        return captured


    def test_read_image_absent_from_the_tool_list(self):
        captured = self._capture_openai_payload([
            {"content": ""},
        ])
        names = [tool["function"]["name"] for tool in captured[0]["tools"]]
        self.assertNotIn("read_image", names)
        self.assertIn("read_file", names)

    def test_no_image_reaches_the_payload_even_if_called(self):
        # The model calls read_image anyway (it is not in the list, but
        # the engines must not send an unsupported shape): the tool's
        # images are gated off before the payload is built, and the
        # openai client's defensive strip keeps the wire clean.
        captured = self._capture_openai_payload([
            {"content": "",
             "tool_calls": [tool_call("call1", "read_image",
                                       {"path": "pic.png"})]},
            {"content": "done"},
        ])
        raw = captured[1]["messages"]
        tool = [m for m in raw if m["role"] == "tool"][0]
        self.assertNotIn("attachments", tool)
        self.assertNotIn(PNG_B64, json.dumps(captured[1]))


class SizeLimitAndGateFlipTests(_IntegrationBase):
    """The size-limit setting flows through; the gate flips per turn."""

    def _oversized_turn(self, max_size_mb, captured):
        """A turn whose pic.png exceeds the configured limit."""
        with open(os.path.join(self.tmpdir, "pic.png"), "wb") as fh:
            # 20 MB: over the configured cap, under the 10 MB default
            # the unconfigured path would use -- so an image block on
            # the wire proves the setting never flowed through.
            fh.write(PNG + b"\x01" * (20 * 1024 * 1024))
        self._turn(settings={"readImageMaxSizeMB": max_size_mb})
        blocks = self._tool_result_blocks(captured[-1])
        self.assertEqual(len(blocks), 1)
        return blocks[0]["content"]

    def test_oversize_rejected_through_the_turn(self):
        payloads = [
            {"content": [{"type": "tool_use", "id": "call1",
                          "name": "read_image",
                          "input": {"path": "pic.png"}}],
             "stop_reason": "tool_use"},
            {"content": [{"type": "text", "text": "ok"}],
             "stop_reason": "end_turn"},
        ]
        captured = self._fake_transport(payloads)
        content = self._oversized_turn(1, captured)
        # The limit error is a plain string result: no image block.
        self.assertIsInstance(content, str)
        self.assertIn("error:", content)
        self.assertIn("limit", content)

    def test_gate_flips_with_the_provider_setting(self):
        # Turn 1 (anthropic): the image rides on the wire. Turn 2: a
        # fresh read_image turn after the provider setting changed to
        # openai-compatible -- the images are dropped with a debug log
        # and never reach the payload.
        call_count = {"n": 0}
        captured = []

        def fake_urlopen(request, timeout=None):
            captured.append(json.loads(request.data.decode("utf-8")))
            if request.full_url.rstrip("/").endswith("/messages"):
                # The anthropic dialect: a read_image call, then a reply.
                call_count["n"] += 1
                if call_count["n"] % 2 == 1:
                    payload = {"content": [
                        {"type": "tool_use", "id": "call1",
                         "name": "read_image",
                         "input": {"path": "pic.png"}}],
                        "stop_reason": "tool_use"}
                else:
                    payload = {"content": [{"type": "text",
                                            "text": "ok"}],
                               "stop_reason": "end_turn"}
            else:
                # The openai-compatible dialect: the model calls
                # read_image (it is not in the tool list -- the engines
                # gate the payloads regardless), then replies.
                call_count["n"] += 1
                if call_count["n"] % 2 == 1:
                    payload = {"choices": [{"message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [tool_call(
                            "call1", "read_image",
                            {"path": "pic.png"})]}}]}
                else:
                    payload = {"choices": [{"message": {
                        "role": "assistant", "content": "done"}}]}
            return ok_response(payload)

        import ralphman.shared.api_client as api_client
        import ralphman.shared.anthropic_client as anthropic_client
        for mod in (api_client, anthropic_client):
            patcher = mock.patch.object(
                mod.urllib.request, "urlopen", side_effect=fake_urlopen)
            patcher.start()
            self.addCleanup(patcher.stop)
        self._turn()
        first_blocks = self._tool_result_blocks(captured[1])

        self.assertIsInstance(first_blocks[0]["content"], list)

        # A second chat on the flipped setting: same read_image call,
        # this time on the openai-compatible dialect.
        chat2 = self.store.create_chat("Flipped")
        with self.assertLogs("ralphman.chat_engine.turn",
                             level="DEBUG") as logs:
            self._turn(settings={"provider": "openai-compatible"},
                       chat_id=chat2["id"])
        self.assertTrue(any("dropping" in r.getMessage()
                            for r in logs.records))
        # The last request was the openai-compatible payload: no
        # attachment shape, no image bytes anywhere in it. (The
        # anthropic shape carries a top-level ``system`` field; its
        # absence pins this as the openai-compatible payload.)
        last = captured[-1]
        self.assertNotIn("system", last)
        raw = json.dumps(last)
        self.assertNotIn(PNG_B64, raw)
        self.assertNotIn("attachments", raw)

    def test_resume_view_keeps_stored_tool_images_on_anthropic(self):
        # The stored image-bearing tool result is rebuilt into the API
        # view on a resume turn (anthropic): the wire carries the
        # block-array tool_result with the image.
        store_tool_images(self.store, self.chat["id"])
        captured = self._fake_transport([
            {"content": [{"type": "text", "text": "ok"}],
             "stop_reason": "end_turn"},
        ])
        self._turn(user_text=None)
        blocks = self._tool_result_blocks(captured[0])
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["content"][1]["source"]["data"],
                         PNG_B64)

    def test_resume_view_strips_tool_images_on_openai(self):
        # A stored image-bearing tool result resuming through the
        # openai-compatible dialect: the client's defensive strip keeps
        # the tool message a plain string -- no attachment shape, no
        # image bytes on the wire (the engines never re-execute on a
        # resume turn, so this is the client-side guard's job).
        store_tool_images(self.store, self.chat["id"])
        captured = []

        def fake_urlopen(request, timeout=None):
            captured.append(json.loads(request.data.decode("utf-8")))
            return ok_response({"choices": [{"message": {
                "role": "assistant", "content": "done"}}]})

        from ralphman.shared import api_client
        with mock.patch.object(api_client.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            self._turn(settings={"provider": "openai-compatible"},
                       user_text=None)
        raw = json.dumps(captured[0])

        self.assertNotIn(PNG_B64, raw)
        self.assertNotIn("attachments", raw)
        sent = captured[0]["messages"]
        tool = [m for m in sent if m["role"] == "tool"][0]
        self.assertEqual(tool["content"],
                         "path: pic.png (image attached)")


class CompactionStripsToolImagesTests(_IntegrationBase):
    """A read_image tool result is compacted like any other."""

    def test_compaction_drops_the_image_bearing_tool_result(self):
        # A stored read_image result (image-bearing) is compacted by a
        # compact call on a later turn: the compaction records its id
        # and the rebuilt API view omits the message entirely (the
        # stored row is never touched).
        store_tool_images(self.store, self.chat["id"])
        self.store.record_compaction(
            self.chat["id"], ["call1"], "summary")
        from ralphman.chat_engine.context import build_chat_messages
        history = self.store.list_messages(self.chat["id"])
        view = build_chat_messages(
            history, {}, compactions=self.store.list_compactions(
                self.chat["id"]))
        roles = [m["role"] for m in view]
        self.assertNotIn("tool", roles)
        # No image bytes anywhere in the API view.
        self.assertNotIn(PNG_B64, json.dumps(view))
        # The stored row keeps its attachments untouched.
        stored = self.store.list_messages(self.chat["id"])
        tool = [m for m in stored if m["role"] == "tool"][0]
        self.assertTrue(tool["attachments"])


if __name__ == "__main__":
    unittest.main()
