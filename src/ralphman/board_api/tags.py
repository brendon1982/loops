"""Card tags, links, and comments endpoints for :mod:`board_api`.

Extracted from the original ``board_api.py`` monolith: the per-card
tag list/update, directed links (with the other card resolved), and
the append-only comment list/add endpoints.
"""

from __future__ import annotations

import ralphman.paths as paths

from ._common import _publish_board, board_module, validate_card_id


def card_tags(card_id: str) -> list[str]:
    """The card's tag names, alphabetically (empty when none)."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    return store.tags_for_card(card_id)


def card_links(card_id: str) -> list[dict]:
    """The card's links, oldest first, with the other card resolved.

    Each entry is the store's link row (``{id, from_id, to_id, kind,
    created, direction}``) plus a ``card`` field naming the *other*
    card: ``{id, title, column}`` when that card still exists, or the
    bare id string when it has been deleted (the link rows outlive
    cards).
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    links = store.links_for_card(card_id)
    for entry in links:
        other_id = entry["to_id"] if entry["direction"] == "out" \
            else entry["from_id"]
        try:
            other = store.get_card(other_id)
            entry["card"] = {"id": other["id"], "title": other["title"],
                             "column": other["column"]}
        except board_module.CardNotFoundError:
            entry["card"] = other_id
    return links


def card_comments(card_id: str) -> list[dict]:
    """The card's comments, oldest first."""
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    return store.comments_for_card(card_id)


def update_card_tags(card_id: str, add=None, remove=None) -> dict:
    """Add and/or remove tags on a card; return the full tag list.

    ``add`` and ``remove`` are lists of tag names (either or both may
    be given; at least one is required -> 400 otherwise). Names are
    normalised (trimmed, lowercased) by the store, which is kept as the
    single source of tag semantics. The result carries the card id and
    the card's full tag list after the operation.
    """
    validate_card_id(card_id)
    if add is None and remove is None:
        raise ValueError("At least one of 'add' or 'remove' is required.")
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    if add is not None:
        tags = store.add_tags(card_id, add)
    if remove is not None:
        tags = store.remove_tags(card_id, remove)
    _publish_board("card_tags_updated",
                   {"cardId": card_id, "tags": tags})
    return {"cardId": card_id, "tags": tags}


def add_card_comment(card_id: str, text: str, author: str = None) -> dict:
    """Append one comment to a card; return the created comment row.

    ``text`` is required and must be non-empty after trimming (400
    otherwise). ``author`` defaults to ``"user"`` for UI-originated
    comments (the chat-bot tools keep their own default). Comments are
    append-only: there is no update or delete endpoint.
    """
    validate_card_id(card_id)
    text = (text or "").strip()
    if not text:
        raise ValueError("Comment text must not be empty.")
    author = (author or "").strip() or "user"
    store = paths.get_board_store()
    comment = store.add_comment(card_id, author, text)
    _publish_board("card_comment_added",
                   {"cardId": card_id, "comment": comment})
    return comment


def set_card_comment_send_to_loop(card_id: str, comment_id: int,
                                  send: bool) -> dict:
    """Flip a comment's "send to loop" flag; return the updated row.

    The flag decides whether the comment is injected into the goal's
    future loop iterations. This is the one mutable field on an
    otherwise append-only comment table: the comment text is never
    updated or deleted, only the flag flips.
    """
    validate_card_id(card_id)
    store = paths.get_board_store()
    store.get_card(card_id)  # raises CardNotFoundError -> 404
    try:
        comment = store.set_comment_send_to_loop(comment_id, send)
    except KeyError:
        raise ValueError("Comment not found.") from None
    if comment["card_id"] != card_id:
        raise ValueError("Comment not found.")
    _publish_board("card_comment_updated",
                   {"cardId": card_id, "comment": comment})
    return comment
