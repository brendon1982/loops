"""Chat archive endpoints: archive/unarchive and the archived listing.

Extracted into a sibling of ``chat_api`` to keep that module under the
file-size guardrail (same pattern as ``chat_api_subagents`` and
``chat_api_watch``). Archiving moves the catalogue row to the
``archived`` status: an archived chat vanishes from the live list and
is reachable only through the archived listing. ``chat_api`` re-exports
the public names so the route handlers and tests keep one import path.
The sibling ``do_later`` status lives in ``chat_api_status``.

Archive/unarchive state changes publish on the global ``chats`` bus
channel (best-effort, via ``chat_api._publish_catalogue_event``) so
every tab's catalogue can reconcile. The archived rows stay lean —
no ``queuedCount``: archived chats cannot queue (nothing runs on
them), so the page carries only id/title/created/updated/position.
"""

from __future__ import annotations

import ralphman.paths as paths

#: Default and maximum page sizes for the archived listing. The route
#: parses the query string; this module enforces the bounds so the
#: store never receives a runaway limit.
ARCHIVED_PAGE_DEFAULT = 50
ARCHIVED_PAGE_MAX = 200


def archive_chat(chat_id: str) -> dict:
    """Archive a chat and publish ``chat_archived`` on ``chats``.

    The store op is idempotent (re-archiving succeeds and rewrites the
    ``updated`` timestamp), so the event fires unconditionally. The
    payload mirrors ``chat_deleted`` (just the chat id): the event
    tells every tab to drop the row from its live catalogue.
    """
    chat = paths.get_chat_store().archive_chat(chat_id)
    # Lazy: the facade re-exports this module's public names at the
    # bottom of ``chat_api/__init__``, so a module-level import of the
    # package would be circular.
    import ralphman.chat_api as chat_api
    chat_api._publish_catalogue_event("chat_archived", {
        "chatId": chat["id"],
    })
    return chat


def unarchive_chat(chat_id: str) -> dict:
    """Unarchive a chat and publish ``chat_unarchived`` on ``chats``.

    Idempotent, like the store op. The payload carries the restored
    row's ``chatId`` / ``title`` / ``position`` (the ``chat_created``
    trio) so every tab inserts the chat into its live catalogue in
    place — no refetch. The same event also tells tabs showing an
    archived listing to drop the row.
    """
    chat = paths.get_chat_store().unarchive_chat(chat_id)
    # Lazy: the facade re-exports this module's public names at the
    # bottom of ``chat_api/__init__``, so a module-level import of the
    # package would be circular.
    import ralphman.chat_api as chat_api
    chat_api._publish_catalogue_event("chat_unarchived", {
        "chatId": chat["id"],
        "title": chat["title"],
        "position": chat["position"],
    })
    return chat



def list_archived_chats(limit: int = None, offset: int = None,
                        title_filter: str = None) -> dict:
    """Return one page of archived chats plus the paging parameters.

    ``limit`` defaults to :data:`ARCHIVED_PAGE_DEFAULT` and is capped
    at :data:`ARCHIVED_PAGE_MAX`; ``offset`` defaults to 0. Negative
    values raise :class:`ValueError` (the route maps it to 400). The
    response shape carries the echoed parameters so the client can page
    without tracking them itself.
    """
    if limit is None:
        limit = ARCHIVED_PAGE_DEFAULT
    if offset is None:
        offset = 0
    if limit < 0 or offset < 0:
        raise ValueError("limit and offset must be non-negative.")
    limit = min(limit, ARCHIVED_PAGE_MAX)
    store = paths.get_chat_store()
    return {
        "chats": store.list_archived_chats(limit, offset=offset,
                                           title_filter=title_filter),
        "limit": limit,
        "offset": offset,
    }
