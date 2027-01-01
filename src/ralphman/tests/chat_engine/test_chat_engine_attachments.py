#!/usr/bin/env python3
"""Multimodal payload tests for the chat engine: ``build_chat_messages``
converts a stored message's attachments into the API-view content array
(text part + one ``image_url`` data-URL part per attachment), and
``run_chat_turn`` persists the ``user_attachments`` argument on the user
message. The resume path (``user_text=None``) is unaffected.

Shared fixtures live in ``chat_engine_helpers.py``.

Run with:  python -m unittest ralphman.tests.chat_engine.test_chat_engine_attachments -v
"""

import base64
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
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


import ralphman.chat_engine  # noqa: E402
chat_engine = ralphman.chat_engine  # noqa: F811
from chat_engine_helpers import (  # noqa: E402
    ChatEngineTestCase,
    fake_chat_fn,
)


def _attachment(name="a.png", mime="image/png", data=b"aaaa"):
    return {"name": name, "mime": mime,
            "data": base64.b64encode(data).decode("ascii")}


class BuildChatMessagesAttachmentsTest(unittest.TestCase):
    """The builder emits the multimodal content array for attachments."""

    def test_text_plus_image_parts(self):
        history = [{"role": "user", "content": "what is this?",
                    "attachments": [_attachment()]}]
        built = chat_engine.build_chat_messages(history)
        self.assertEqual(built[1]["content"], [
            {"type": "text", "text": "what is this?"},
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,%s"
                                  % _attachment()["data"]}},
        ])

    def test_empty_text_omits_the_text_part(self):
        history = [{"role": "user", "content": "",
                    "attachments": [_attachment()]}]
        built = chat_engine.build_chat_messages(history)
        self.assertEqual(built[1]["content"], [
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64,%s"
                                  % _attachment()["data"]}},
        ])

    def test_multiple_attachments_keep_order(self):
        attachments = [_attachment("a.png", "image/png", b"aaaa"),
                       _attachment("b.jpg", "image/jpeg", b"bbbb")]
        history = [{"role": "user", "content": "two images",
                    "attachments": attachments}]
        built = chat_engine.build_chat_messages(history)
        content = built[1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "two images"})
        self.assertEqual([p["type"] for p in content[1:]],
                         ["image_url", "image_url"])
        self.assertEqual(content[1]["image_url"]["url"],
                         "data:image/png;base64,%s" % attachments[0]["data"])
        self.assertEqual(content[2]["image_url"]["url"],
                         "data:image/jpeg;base64,%s" % attachments[1]["data"])

    def test_no_attachments_keeps_plain_string_content(self):
        history = [{"role": "user", "content": "plain"},
                   {"role": "user", "content": "empty attachments",
                    "attachments": []}]
        built = chat_engine.build_chat_messages(history)
        self.assertEqual(built[1]["content"], "plain")
        self.assertEqual(built[2]["content"], "empty attachments")

    def test_attachments_survive_the_compaction_path(self):
        # The compaction rules operate on tool messages and assistant
        # tool_calls; a user-message array passes through untouched.
        history = [
            {"role": "user", "content": "look",
             "attachments": [_attachment()]},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"role": "tool", "content": "result", "tool_call_id": "call_1"},
            {"role": "assistant", "content": "done"},
        ]
        compactions = [{"id": 1, "tool_call_ids": ["call_1"],
                        "summary": "ran", "created": 1.0}]
        built = chat_engine.build_chat_messages(
            history, compactions=compactions, strip_compacted=True)
        self.assertEqual([m["role"] for m in built],
                         ["system", "user", "assistant"])
        self.assertEqual(built[1]["content"][0],
                         {"type": "text", "text": "look"})
        self.assertEqual(built[1]["content"][1]["type"], "image_url")


class BuildChatMessagesImageStripTest(unittest.TestCase):
    """The compaction-path image strip rule on the API view.

    When compactions exist, image parts are stripped from the API view
    of every user message carrying attachments EXCEPT the newest one.
    A stripped user message keeps its text part; when its text is empty
    the whole message is omitted. The stored rows are never touched -
    only the API view.
    """

    COMPACTIONS = [{"id": 1, "tool_call_ids": ["call_1"],
                    "summary": "ran", "created": 1.0}]

    def _build(self, history, compactions=None):
        return chat_engine.build_chat_messages(
            history, compactions=self.COMPACTIONS if compactions is None
            else compactions, strip_compacted=True)

    def test_older_user_images_stripped_newest_keeps(self):
        history = [
            {"seq": 1, "role": "user", "content": "first look",
             "attachments": [_attachment("a.png")]},
            {"seq": 2, "role": "assistant", "content": "ok"},
            {"seq": 3, "role": "user", "content": "second look",
             "attachments": [_attachment("b.jpg", "image/jpeg", b"bbbb")]},
        ]
        built = self._build(history)
        self.assertEqual([m["role"] for m in built],
                         ["system", "user", "assistant", "user"])
        # The older message keeps only its text part.
        self.assertEqual(built[1]["content"], "first look")
        # The newest user message with attachments keeps its images.
        content = built[3]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "second look"})
        self.assertEqual(content[1]["type"], "image_url")

    def test_stripped_user_message_with_empty_text_is_omitted(self):
        history = [
            {"seq": 1, "role": "user", "content": "",
             "attachments": [_attachment()]},
            {"seq": 2, "role": "assistant", "content": "ok"},
            {"seq": 3, "role": "user", "content": "look again",
             "attachments": [_attachment()]},
        ]
        built = self._build(history)
        # The empty-text stripped message is gone from the API list.
        self.assertEqual([m["role"] for m in built],
                         ["system", "assistant", "user"])
        self.assertEqual(built[2]["content"][0],
                         {"type": "text", "text": "look again"})

    def test_no_compactions_keeps_every_image(self):
        # The plain path is unchanged: no compactions, no stripping.
        history = [
            {"seq": 1, "role": "user", "content": "first look",
             "attachments": [_attachment()]},
            {"seq": 2, "role": "user", "content": "second look",
             "attachments": [_attachment()]},
        ]
        built = self._build(history, compactions=[])
        self.assertEqual([m["role"] for m in built],
                         ["system", "user", "user"])
        for entry in built[1:]:
            self.assertEqual([p["type"] for p in entry["content"]],
                             ["text", "image_url"])

    def test_group_rules_unaffected_by_the_strip(self):
        # The strip rule is independent: the tool-result stripping and
        # the assistant tool_calls editing still apply on the same
        # compaction path.
        history = [
            {"seq": 1, "role": "user", "content": "look",
             "attachments": [_attachment()]},
            {"seq": 2, "role": "assistant", "content": "",
             "tool_calls": [{"id": "call_1", "type": "function",
                             "function": {"name": "run",
                                          "arguments": "{}"}}]},
            {"seq": 3, "role": "tool", "content": "result",
             "tool_call_id": "call_1"},
            {"seq": 4, "role": "assistant", "content": "done"},
            {"seq": 5, "role": "user", "content": "newest look",
             "attachments": [_attachment()]},
        ]
        built = self._build(history)
        # Tool result stripped, assistant tool_calls message omitted.
        self.assertEqual([m["role"] for m in built],
                         ["system", "user", "assistant", "user"])
        self.assertEqual(built[1]["content"], "look")
        self.assertEqual(built[2]["content"], "done")
        self.assertEqual(built[3]["content"][1]["type"], "image_url")

    def test_single_attachment_message_is_the_newest_and_keeps(self):
        # With only one user message carrying attachments it is the
        # newest: nothing is stripped even under compaction.
        history = [
            {"seq": 1, "role": "user", "content": "look",
             "attachments": [_attachment()]},
            {"seq": 2, "role": "assistant", "content": "done"},
        ]
        built = self._build(history)
        content = built[1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "look"})
        self.assertEqual(content[1]["type"], "image_url")

    def test_stored_rows_are_never_touched(self):
        # The strip rule builds a new API view; the input dicts keep
        # their attachments and content.
        history = [
            {"seq": 1, "role": "user", "content": "first look",
             "attachments": [_attachment()]},
            {"seq": 2, "role": "user", "content": "second look",
             "attachments": [_attachment()]},
        ]
        self._build(history)
        self.assertEqual(history[0]["content"], "first look")
        self.assertEqual(len(history[0]["attachments"]), 1)


class RunChatTurnAttachmentsTest(ChatEngineTestCase):
    """The turn persists ``user_attachments`` on the user message."""

    def test_attachments_are_persisted_and_sent_to_the_model(self):
        attachments = [_attachment("a.png", "image/png", b"aaaa"),
                       _attachment("b.jpg", "image/jpeg", b"bbbb")]
        chat_fn, calls = fake_chat_fn([{"content": "nice image"}])
        result = self._turn(chat_fn, text="what is this?",
                            user_attachments=attachments)
        self.assertEqual(result["reply"], "nice image")
        # The stored user message carries the attachments.
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual(stored[0]["role"], "user")
        self.assertEqual(stored[0]["attachments"], attachments)
        # The model saw the multimodal array: text + two image parts.
        content = calls["messages"][1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "what is this?"})
        self.assertEqual([p["type"] for p in content[1:]],
                         ["image_url", "image_url"])
        self.assertEqual(content[1]["image_url"]["url"],
                         "data:image/png;base64,%s" % attachments[0]["data"])
        self.assertEqual(content[2]["image_url"]["url"],
                         "data:image/jpeg;base64,%s" % attachments[1]["data"])

    def test_no_attachments_keeps_plain_content(self):
        chat_fn, calls = fake_chat_fn([{"content": "hi"}])
        self._turn(chat_fn, text="hello")
        stored = self.store.list_messages(self.chat["id"])
        self.assertNotIn("attachments", stored[0])
        self.assertEqual(calls["messages"][1]["content"], "hello")

    def test_resume_path_is_unaffected(self):
        # A resume turn (user_text=None) appends no user message and
        # never touches attachments, even when the history carries one.
        self.store.add_message(self.chat["id"], "user", "look",
                               attachments=[_attachment()])
        call_id = "watch_deadbeef"
        self.store.add_message(self.chat["id"], "assistant", "",
                               tool_calls=[{
                                   "id": call_id, "type": "function",
                                   "function": {"name": "goal_watch",
                                                "arguments": "{}"}}])
        self.store.add_message(self.chat["id"], "tool", "Watch fired.",
                               tool_call_id=call_id)
        chat_fn, calls = fake_chat_fn([{"content": "done"}])
        result = self._turn(chat_fn, text=None)
        self.assertEqual(result["reply"], "done")
        # No new user message was appended.
        stored = self.store.list_messages(self.chat["id"])
        self.assertEqual([m["role"] for m in stored],
                         ["user", "assistant", "tool", "assistant"])
        # The stored attachment message reached the model as an array.
        content = calls["messages"][1]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "look"})
        self.assertEqual(content[1]["type"], "image_url")


if __name__ == "__main__":
    unittest.main()
