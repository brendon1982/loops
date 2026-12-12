#!/usr/bin/env python3
"""Auto-classifier: rename a chat after its first turn (goal 2, goal 34).

Chats are used as a backlog catalogue of work ideas, but every chat
keeps its auto-generated title ("New Chat" / "Chat N"). After a chat's
first turn completes, :func:`maybe_classify_chat` (called from the turn
worker in ``chat_api.send_chat_message``) checks whether the chat still
needs classification and, if so, publishes a ``chat.classify`` job on
the durable queue (goal 27). The consumer side lives in
:mod:`chat_consumer`, which claims the chat and runs the one-shot model
call with bounded retries.

Design notes
------------

* **Durable job, not a thread** (goal 34): the dispatch is a cheap
  guard plus one durable-queue publish. The model call runs on the
  chat consumer's thread; a restart mid-classification re-reads the
  job from the durable log instead of leaving the chat unclassified
  forever.
* **Once per chat**: the guard is a DB column (``chats.classified``,
  migration 0002) plus "the title is still the auto-generated default".
  A chat the user renamed manually is never reclassified. The claim is
  an atomic conditional UPDATE (:meth:`chats.ChatStore.claim_classification`)
  taken by the *consumer* (not the producer), so concurrent consumers
  and log replays cannot double-classify, and the column survives
  restarts.
* **Never breaks or delays a turn**: the dispatch is a cheap guard plus
  a durable publish; the turn worker spawns nothing. Any failure is
  logged to the module logger (goal 84) and the chat is left unnamed (the consumer releases
  the claim after its bounded retries so a later turn can re-enqueue).
* **Rename path**: on success the rename goes through the shared
  ``chat_api.rename_chat`` helper (goal 1) so the store update and the
  ``chat_updated`` SSE event cannot drift from the manual rename path.
* Stdlib + existing shared modules only; the review pipeline's
  ``run_agent`` loop is deliberately NOT reused.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

#: How many leading messages the classifier feeds the model. The first
#: user message plus the first assistant reply is usually enough to
#: title a conversation; the cap keeps the one-shot call small.
MAX_CLASSIFY_MESSAGES = 4

#: Per-message content cap (characters) for the classifier input.
MAX_CLASSIFY_CONTENT_CHARS = 2000

#: Response token cap for the one-shot title call. A title is a few
#: tokens; the cap only bounds a misbehaving model.
CLASSIFY_MAX_TOKENS = 64

logger = logging.getLogger("ralphman.chat-classifier")

CLASSIFY_PROMPT = (
    "Give this conversation a short title (max ~6 words, no quotes). "
    "Reply with the title only."
)

#: Titles the UI/store assign to brand-new chats. A chat whose title is
#: one of these (or matches the store's "Chat N" pattern) has never been
#: renamed by the user and is still a classification candidate.
DEFAULT_TITLE_PATTERN = re.compile(r"^Chat \d+$")

#: Test-only seam (mirrors ``chat_fn`` injection elsewhere): when set, a
#: callable, :func:`chat_classifier.classify_chat` uses it instead of
#: ``shared.api_client.chat``. Production never sets it; tests use it to
#: fake the model call without touching the network. The chat consumer
#: (goal 34) resolves it per attempt, so tests can swap the fake between
#: retries.
_test_chat_fn = None


def is_default_title(title: str) -> bool:
    """Return whether ``title`` is an auto-generated default title."""
    title = (title or "").strip()
    if not title or title.lower() == "new chat":
        return True
    return bool(DEFAULT_TITLE_PATTERN.match(title))


def build_classify_messages(history: list[dict],
                            settings: Optional[dict] = None) -> list[dict]:
    """Build the one-shot classifier message list from stored history.

    Reuses ``chat_engine.build_chat_messages`` (system prompt first) on a
    trimmed history: at most :data:`MAX_CLASSIFY_MESSAGES` messages, each
    content capped, with the title instruction appended as the final user
    message.
    """
    import chat_engine

    trimmed = []
    for message in history[:MAX_CLASSIFY_MESSAGES]:
        content = message.get("content") or ""
        if len(content) > MAX_CLASSIFY_CONTENT_CHARS:
            content = content[:MAX_CLASSIFY_CONTENT_CHARS]
        trimmed.append({"role": message["role"], "content": content})
    messages = chat_engine.build_chat_messages(trimmed, settings)
    messages.append({"role": "user", "content": CLASSIFY_PROMPT})
    return messages


def clean_title(raw: str) -> str:
    """Normalise a model reply into a usable chat title.

    Strips surrounding whitespace, quotes and trailing punctuation;
    collapses whitespace; caps the length. Returns "" when nothing
    usable remains (the caller treats that as a failure).
    """
    title = (raw or "").strip()
    # The model sometimes wraps the title in quotes or markdown.
    title = title.strip("\"'`“”‘’")
    title = re.sub(r"\s+", " ", title).strip()
    title = title.rstrip(".!?").strip()
    # A title is short: hard-cap at 80 characters so a chatty model
    # cannot write a paragraph into the catalogue.
    if len(title) > 80:
        title = title[:80].rstrip()
    return title


def classify_chat(store, chat_id: str, settings: dict, chat_fn=None,
                  api_key: Optional[str] = None) -> bool:
    """Run the one-shot classification and rename. Returns True on success.

    ``chat_fn`` defaults to ``shared.api_client.chat``; when it is None
    the test seam :data:`_test_chat_fn` is honoured (if set), otherwise
    the real client is used. On any failure the exception is logged
    (goal 84: to the module logger, not stderr) and False is returned;
    the caller (the chat consumer, goal 34) retries and eventually
    releases the claim.
    """
    try:
        import chat_engine
        from shared.api_client import chat as default_chat_fn

        if chat_fn is None:
            chat_fn = _test_chat_fn or default_chat_fn
        if api_key is None:
            api_key = chat_engine.api_key_from_env()
        base_url = str(settings.get("baseUrl", "")).rstrip("/")
        model = str(settings.get("model") or "")

        history = store.list_messages(chat_id)
        if not history:
            return False
        messages = build_classify_messages(history, settings)
        message = chat_fn(base_url, api_key, model, messages, tools=[],
                          max_tokens=CLASSIFY_MAX_TOKENS)
        title = clean_title(message.get("content") or "")
        if not title:
            # Goal 84: log instead of printing to stderr (the server
            # does not capture stderr). WARNING, not ERROR: the consumer
            # retries, so this is recoverable.
            logger.warning("chat classifier %s: model returned an empty title",
                           chat_id)
            return False
        # Rename through the shared helper (goal 1): store rename plus
        # the chat_updated SSE event, the same path as a manual rename.
        import chat_api
        chat_api.rename_chat(chat_id, title)
        return True
    except Exception:  # noqa: BLE001 - classification must never break a turn
        # Goal 84: this is the site that was hiding the real cause; the
        # full traceback must reach the log (goal 77 discipline).
        logger.error("chat classifier %s failed", chat_id, exc_info=True)
        return False


def release_claim(store, chat_id: str) -> None:
    """Undo a failed classification so a later turn can retry.

    Called by the chat consumer (goal 34) after its bounded retries are
    exhausted: the claim is dropped so the next turn's
    :func:`maybe_classify_chat` guard passes and re-enqueues the job.
    """
    try:
        with store._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET classified = 0 WHERE id = ?", (chat_id,))
    except Exception:  # noqa: BLE001 - best effort only
        # Goal 84: deliberate best-effort fallback; debug level per the
        # goal 77 discipline.
        logger.debug("chat classifier %s: could not release claim",
                     chat_id, exc_info=True)


def maybe_classify_chat(store, chat_id: str,
                        settings: Optional[dict] = None) -> bool:
    """Enqueue the classification job after a turn completes. True if enqueued.

    Called from the turn worker (``chat_api.send_chat_message``) after
    ``run_chat_turn`` returns successfully. The guard is cheap: one
    catalogue read plus the default-title check. When the chat still
    needs classification, a ``chat.classify`` job is published on the
    durable queue (goal 27/34) and the turn worker returns immediately —
    no thread is spawned and no claim is taken here (the consumer
    claims, so a replayed job cannot double-classify).

    Returns False (and does nothing) when the chat is already
    classified, the title is no longer the default (manual rename), or
    the chat has no messages.
    """
    try:
        chat = store.get_chat(chat_id)
    except Exception:  # noqa: BLE001 - a vanished chat is not an error
        # Goal 77: the swallow stays (a vanished chat is expected), but
        # log at debug so an unexpected store failure is findable.
        logger.debug("classifier: chat %s not loadable; skipping",
                     chat_id, exc_info=True)
        return False
    if store.is_classified(chat_id) or not is_default_title(chat.get("title")):
        return False
    if not store.list_messages(chat_id):
        return False
    # Same dual-import pattern as ``chat_consumer``: prefer the
    # package-qualified module so the producer and the consumer always
    # share one ``events_log`` instance (and one default log) in tests;
    # the server (ralphman/ itself on sys.path) falls back to the plain
    # import.
    try:
        from ralphman import events_log
        from events_log import contract
    except ImportError:
        import events_log
        from events_log import contract
    # Goal 91: the payload shape comes from the contract module.
    events_log.publish(
        events_log.CHAT_CLASSIFY_TOPIC, events_log.CHAT_CLASSIFY_TOPIC,
        contract.make_chat_classify(chat_id))
    return True