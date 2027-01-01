"""A fake model client for engine tests: no network, scripted replies."""

from __future__ import annotations


def tool_call(call_id: str, name: str, arguments: dict) -> dict:
    import json

    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": name,
            "arguments": json.dumps(arguments),
        },
    }


class FakeChat:
    """Scripted chat client.

    ``script`` is a list of message dicts (``content`` and/or
    ``tool_calls``) returned one per call; the last entry repeats once
    the script is exhausted. Every call appends the message list it
    received to ``calls`` so tests can assert on the conversation.
    """

    def __init__(self, script: list[dict]) -> None:
        self.script = list(script)
        self.calls: list[list[dict]] = []
        #: Snapshot of the user-message contents at each call, taken
        #: at call time (``calls`` records the live list, which later
        #: appends would otherwise mutate).
        self.user_snapshots: list[list[str]] = []
        #: Deep-ish snapshot of every message at call time: each
        #: message is copied and its ``content`` captured, so a test
        #: can assert on the conversation as each call saw it even
        #: when later in-place mutations (the compact tool swaps
        #: message contents via ``messages[:] = collapsed``) change
        #: the live list afterwards.
        self.conversation_snapshots: list[list[dict]] = []
        self.index = 0

    def __call__(self, messages: list[dict]) -> dict:
        self.calls.append(messages)
        self.user_snapshots.append(
            [m["content"] for m in messages if m["role"] == "user"])
        self.conversation_snapshots.append(
            [dict(m, content=m.get("content")) for m in messages])
        if self.index < len(self.script):
            reply = self.script[self.index]
            self.index += 1
        else:
            reply = self.script[-1]
        return dict(reply)
