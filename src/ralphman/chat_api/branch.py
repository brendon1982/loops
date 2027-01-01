"""Chat branch endpoint: branch a chat at a message cut.

Extracted into a sibling of ``chat_api`` (same pattern as
``chat_api_archive`` and ``chat_api_status``) to keep that module
under the file-size guardrail. The branch creates a new chat whose
transcript is the source chat's message prefix (``seq <= atSeq``);
the prefix copy and per-cut validation live in the store
(:class:`chats.branch.BranchOperations`). ``chat_api`` re-exports
``branch_chat`` so the route handler keeps one import path.

The new catalogue row rides the global ``chats`` bus channel as a
``chat_created`` event (best-effort, via
``chat_api._publish_catalogue_event``) — the same shape
``chat_api.create_chat`` publishes — so every open tab inserts the
row in place. Error mapping (the route's job):
``chats.branch.BranchCutInvalidError`` (a ValueError subclass) ->
400, ``ChatNotFoundError`` -> 404.
"""

from __future__ import annotations

import ralphman.paths as paths


def branch_chat(chat_id: str, at_seq: int) -> dict:
    """Branch a chat at a message cut and publish ``chat_created``.

    Delegates the prefix copy and per-cut validation to the store's
    ``branch_chat`` (BranchCutInvalidError -> 400, ChatNotFoundError
    -> 404 in the route), then announces the new catalogue row on the
    global ``chats`` channel — the same ``{chatId, title, position}``
    shape :func:`chat_api.create_chat` publishes — so open tabs insert
    the row in place. Publishing is best-effort, same discipline as
    ``create_chat``: the branch is committed before the publish.
    """
    chat = paths.get_chat_store().branch_chat(chat_id, at_seq)
    # Lazy: the facade re-exports this module's public names at the
    # bottom of ``chat_api/__init__``, so a module-level import of the
    # package would be circular.
    import ralphman.chat_api as chat_api
    chat_api._publish_catalogue_event("chat_created", {
        "chatId": chat["id"],
        "title": chat["title"],
        "position": chat["position"],
    })
    return chat
