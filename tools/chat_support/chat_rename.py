"""The `chat_rename` tool: let the model rename its own chat.

The user can ask the chat to rename itself ("call this 'SQLite WAL
investigation'"); this tool is the model's write path to the chat's
title. It renames the chat the current turn is running in through the
shared rename helper (``ralphman/chat_api.rename_chat``),
which renames the chat in the store AND publishes ``chat_updated`` on
the chat's own SSE channel, so the UI reconciles without an HTTP route.

Pure module: the tool function takes the current ``chat_id`` and a
``rename`` callable (``rename(title) -> dict``) and never imports the
store or the event bus itself. The engine (``ralphman/chat_engine.py``)
wires the callable from its ``store`` plus the shared helper; when the
wiring is missing the dispatch branch in ``tools/core.py`` reports an
error instead of crashing (the ``progress_update`` pattern).

Registry isolation
------------------

The spec is registered in the chat registry
(:mod:`tools.chat_support.chat_registry`) only — the loop registries
(``tools/loop_registry.py``, ``tools/feature_board/loop_registry_v2.py``) must never
see it. The dispatch branch in ``tools/core.py`` is shared, but a tool
whose spec is not in a registry's ``TOOLS`` list is reported as unknown
there, so the loops' view of the tools never changes.
"""

from __future__ import annotations

TOOL_NAME = "chat_rename"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Rename the current chat. Use it when the user asks for a "
            "title for this conversation (e.g. \"call this 'SQLite WAL "
            "investigation'\"). The chat is renamed immediately and the "
            "UI updates via the chat_updated event."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": (
                        "The new title for the chat (non-empty)."
                    ),
                },
            },
            "required": ["title"],
        },
    },
}


def chat_rename(chat_id: str | None, rename, arguments: dict) -> str:
    """Rename the chat the current turn is running in.

    ``chat_id`` is the id of the chat the turn belongs to; ``rename`` is
    the wired callable ``rename(title) -> dict`` (the engine builds it
    from its store plus the shared rename helper). Returns a short
    success result naming the new title, or an ``error:`` string.
    """
    title = str(arguments.get("title") or "").strip()
    if not title:
        return "error: chat_rename requires a non-empty 'title'"
    if chat_id is None or rename is None:
        return ("error: chat_rename is not available in this context "
                "(no chat wired)")
    try:
        chat = rename(title)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return f"error: {type(exc).__name__}: {exc}"
    new_title = str((chat or {}).get("title") or title)
    return f"chat renamed to \"{new_title}\""
