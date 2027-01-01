"""Chat status endpoints: do-later transitions and the do-later listing.

A sibling of ``chat_api`` / ``chat_api_archive`` (same extraction
pattern as ``chat_api_subagents`` and ``chat_api_watch``). ``archive``
and ``do_later`` are two members of the chat status enum
(:data:`chats.status_ops.CHAT_STATUSES`); this module carries the
do-later half so the archive routes keep their exact contract.
``chat_api`` re-exports the archive names; this module is imported
directly by the route handlers.

A do-later chat vanishes from the live list and is reachable only
through the do-later listing, exactly like an archived one. Every
transition publishes on the global ``chats`` bus channel (best-effort,
via ``chat_api._publish_catalogue_event``) so every tab's catalogue
can reconcile. Non-live listing rows stay lean — no ``queuedCount``:
nothing runs on non-live chats, so the page carries only
id/title/created/updated/position.
"""

from __future__ import annotations

import ralphman.paths as paths

#: Default and maximum page sizes for the do-later listing. The route
#: parses the query string; this module enforces the bounds so the
#: store never receives a runaway limit.
DO_LATER_PAGE_DEFAULT = 50
DO_LATER_PAGE_MAX = 200


def do_later_chat(chat_id: str) -> dict:
    """Move a chat to ``do_later`` and publish ``chat_do_later``.

    The store op is idempotent (re-applying succeeds and rewrites the
    ``updated`` timestamp), so the event fires unconditionally. The
    payload mirrors ``chat_archived`` (just the chat id): the event
    tells every tab to drop the row from its live catalogue.
    """
    chat = paths.get_chat_store().set_status(chat_id, "do_later")
    # Lazy: the facade re-exports this module's public names at the
    # bottom of ``chat_api/__init__``, so a module-level import of the
    # package would be circular.
    import ralphman.chat_api as chat_api
    chat_api._publish_catalogue_event("chat_do_later", {
        "chatId": chat["id"],
    })
    return chat


def undo_later_chat(chat_id: str) -> dict:
    """Restore a chat to ``live`` and publish ``chat_undolater``.

    Idempotent, like the store op. The payload carries the restored
    row's ``chatId`` / ``title`` / ``position`` (the ``chat_created``
    trio) so every tab inserts the chat into its live catalogue in
    place — no refetch. The same event also tells tabs showing a
    do-later listing to drop the row.
    """
    chat = paths.get_chat_store().set_status(chat_id, "live")
    # Lazy: the facade re-exports this module's public names at the
    # bottom of ``chat_api/__init__``, so a module-level import of the
    # package would be circular.
    import ralphman.chat_api as chat_api
    chat_api._publish_catalogue_event("chat_undolater", {
        "chatId": chat["id"],
        "title": chat["title"],
        "position": chat["position"],
    })
    return chat



def list_do_later_chats(limit: int = None, offset: int = None,
                        title_filter: str = None) -> dict:
    """Return one page of do-later chats plus the paging parameters.

    ``limit`` defaults to :data:`DO_LATER_PAGE_DEFAULT` and is capped
    at :data:`DO_LATER_PAGE_MAX`; ``offset`` defaults to 0. Negative
    values raise :class:`ValueError` (the route maps it to 400). The
    response shape carries the echoed parameters so the client can page
    without tracking them itself.
    """
    if limit is None:
        limit = DO_LATER_PAGE_DEFAULT
    if offset is None:
        offset = 0
    if limit < 0 or offset < 0:
        raise ValueError("limit and offset must be non-negative.")
    limit = min(limit, DO_LATER_PAGE_MAX)
    store = paths.get_chat_store()
    return {
        "chats": store.list_chats_by_status(
            "do_later", limit, offset=offset, title_filter=title_filter),
        "limit": limit,
        "offset": offset,
    }
