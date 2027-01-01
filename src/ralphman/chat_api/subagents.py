"""HTTP helpers for the per-chat subagent endpoints.

Two read surfaces back the chat view's subagents dialog:

* ``GET /api/chats/<id>/subagent-runs`` — the chat's run records
  (catalogue-only read; the run list never opens a per-chat
  database), oldest start first.
* ``GET /api/chats/<id>/subagent-runs/<run>/events`` — one run's
  transcript as the canonical event-view stream: the message rows are
  projected server-side (:mod:`chats.subagent_projection`) into the
  shape the shared JS renderer consumes, paged ``after_seq`` with the
  same response discipline as the board's ``card_events`` endpoint
  (``afterSeq``/``lastSeq``/``events``, oldest first).

The route branches live in :mod:`chat_api_routes`; this module holds
the store access, validation, and response shaping.
"""

from __future__ import annotations

import ralphman.paths as paths
from ralphman.chats import ChatNotFoundError
from ralphman.chats.subagent_projection import project_subagent_messages

#: Default page cap for the events endpoint (mirrors card_events').
EVENTS_PAGE_LIMIT = 200


def subagent_runs_for_chat(chat_id: str) -> list[dict]:
    """The chat's run records, oldest start first.

    Raises ``ChatNotFoundError`` for an unknown chat (the store's
    convention, mapped to 404 by the route).
    """
    store = paths.get_chat_store()
    store.get_chat(chat_id)  # existence validation
    return store.list_subagent_runs(chat_id)


def subagent_run_events(chat_id: str, run_id: str,
                        after_seq: int = 0,
                        limit: int = EVENTS_PAGE_LIMIT) -> dict:
    """One run's transcript page as canonical event rows.

    Response shape mirrors ``card_events`` (``runId``/``chatId``/
    ``afterSeq``/``lastSeq``/``events``). Validation: an unknown chat
    is a ``ChatNotFoundError``; an unknown run — or one belonging to
    a different chat — is the same 404 (the path scopes runs to the
    chat, so a cross-chat run id must not leak its existence).
    """
    store = paths.get_chat_store()
    store.get_chat(chat_id)  # unknown chat -> ChatNotFoundError
    try:
        run = store.get_subagent_run(run_id)
    except KeyError:
        raise ChatNotFoundError(
            "Subagent run not found: %r" % run_id) from None
    if run["chat_id"] != chat_id:
        raise ChatNotFoundError(
            "Subagent run not found: %r" % run_id)
    messages = store.list_subagent_messages(run_id, after_seq=after_seq,
                                            limit=limit)
    model_seqs = store.list_subagent_model_seqs(run_id)
    events = project_subagent_messages(messages, run_id=run_id,
                                       model_seqs=model_seqs)
    last_seq = events[-1]["seq"] if events else after_seq
    return {"runId": run_id, "chatId": chat_id, "afterSeq": after_seq,
            "lastSeq": last_seq, "events": events}
