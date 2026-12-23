#!/usr/bin/env python3
"""Auto-classifier: rename a chat after its first turn.

Chats are used as a backlog catalogue of work ideas, but every chat
keeps its auto-generated title ("New Chat" / "Chat N"). After a chat's
first turn completes, :func:`maybe_classify_chat` (called from the turn
worker in ``chat_api.send_chat_message``) checks whether the chat still
needs classification and, if so, publishes a ``chat.classify`` job on
the durable queue. The consumer side lives in
:mod:`chat_consumer`, which claims the chat and runs the one-shot model
call with bounded retries.

Design notes
------------

* **Durable job, not a thread**: the dispatch is a cheap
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
  logged to the module logger and the chat is left unnamed (the consumer releases
  the claim after its bounded retries so a later turn can re-enqueue).
* **Stuck-chat recovery**: a consumer that dies between the claim and
  the rename leaves the chat claimed-but-untitled, and the cheap guard
  above never re-enqueues it. :func:`sweep_stuck_chats` (run at server
  start after the watchdog pass, and on the watchdog's timer alongside
  it) releases such claims and re-enqueues the job; see
  :mod:`chat_consumer` for the wiring.
* **Rename path**: on success the rename goes through the shared
  ``chat_api.rename_chat`` helper so the store update and the
  ``chat_updated`` SSE event cannot drift from the manual rename path.
* Stdlib + existing shared modules only; the agent-runner loop is
  deliberately NOT reused.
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
#: resolves it per attempt, so tests can swap the fake between
#: retries.
_test_chat_fn = None


def is_default_title(title: str) -> bool:
    """Return whether ``title`` is an auto-generated default title."""
    title = (title or "").strip()
    if not title or title.lower() == "new chat":
        return True
    return bool(DEFAULT_TITLE_PATTERN.match(title))


#: Declarative recipe metadata for the classifier kind (the future
#: prompt inventory consumes it; nothing in the request path does).
#: The system portion is NOT duplicated here: it is the chat recipe
#: (``ralphman.chat_engine.system_prompt.compose_system_prompt``'s
#: sections — see ``ralphman.tests.test_chat_engine_sections``), which
#: ``build_classify_messages`` reuses on the trimmed history without
#: tool specs. The classifier's only own addition is the trailing
#: one-shot user message below.
CLASSIFY_RECIPE: dict = {
    "system": {
        "recipe": "ralphman.chat_engine.system_prompt.compose_system_prompt",
        "note": "the chat system-prompt recipe, reused verbatim; the "
                "classifier passes no tool specs, so the tool-spec-"
                "gated sections (nudge, board/subagent notes, skills "
                "listing) are absent",
    },
    "trailing_user_messages": [
        {
            "name": "classify_instruction",
            "role": "user",
            "text": CLASSIFY_PROMPT,
            "provenance": "ralphman.chat_classifier.CLASSIFY_PROMPT",
            "condition": "always; appended after the trimmed history",
        },
    ],
}


def build_classify_messages(history: list[dict],
                            settings: dict | None = None) -> list[dict]:
    """Build the one-shot classifier message list from stored history.

    Reuses ``chat_engine.build_chat_messages`` (system prompt first) on a
    trimmed history, with the title instruction appended as the final
    user message.

    Trim rules:

    * Messages with ``role == "tool"`` are dropped. The classifier
      runs with ``tools=[]`` on a small input; raw tool output is not a
      title signal, and a tool message whose matching assistant
      ``tool_calls`` entry is not carried along would be an orphan the
      well-formedness validator (and strict OpenAI-compatible
      endpoints) reject.
    * Assistant messages whose trimmed content is empty are dropped:
      with no ``tool_calls`` carried through, an empty assistant
      message has no title signal and is malformed-adjacent.
    * The remaining messages are capped at :data:`MAX_CLASSIFY_MESSAGES`
      *surviving* messages (a dropped tool or empty assistant message
      does not consume a slot), each content capped at
      :data:`MAX_CLASSIFY_CONTENT_CHARS` characters.
    """
    import chat_engine

    trimmed = []
    for message in history:
        if message.get("role") == "tool":
            continue
        content = message.get("content") or ""
        if len(content) > MAX_CLASSIFY_CONTENT_CHARS:
            content = content[:MAX_CLASSIFY_CONTENT_CHARS]
        if message.get("role") == "assistant" and not content:
            # No title signal and, without tool_calls, no well-formed
            # companion either: drop it.
            continue
        trimmed.append({"role": message["role"], "content": content})
        if len(trimmed) >= MAX_CLASSIFY_MESSAGES:
            break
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


class ChatClassificationGone(Exception):
    """The chat vanished before classification could finish.

    Terminal, not retryable: the chat consumer acks the job as done
    (there is nothing left to classify) instead of burning its retry
    budget. Raised by :func:`classify_chat` when the store reports a
    ``ChatNotFoundError`` mid-classification (the chat was deleted
    between the claim and the read); the raise replaces what would
    otherwise be an ERROR traceback for an expected outcome.
    """

    def __init__(self, chat_id: str):
        super().__init__("Chat no longer exists: %s" % chat_id)
        self.chat_id = chat_id


def is_chat_missing_error(exc: BaseException) -> bool:
    """True when the exception is the store's chat-absence signal.

    Matched by name: the exception class must be recognised across
    the dual-import styles (``chats`` vs ``ralphman.chats`` are
    distinct module objects in one process), so an ``isinstance``
    check would miss one of them.
    """
    return type(exc).__name__ == "ChatNotFoundError"


def classify_chat(store, chat_id: str, settings: dict, chat_fn=None,
                  api_key: str | None = None) -> bool:
    """Run the one-shot classification and rename. Returns True on success.

    ``chat_fn`` defaults to ``shared.api_client.chat``; when it is None
    the test seam :data:`_test_chat_fn` is honoured (if set), otherwise
    the real client is used. On any failure the exception is logged
    (to the module logger, not stderr) and False is returned;
    the caller (the chat consumer) retries and eventually
    releases the claim.

    One exception is terminal, not a failure: a ``ChatNotFoundError``
    (the chat was deleted before it could be classified) is logged at
    debug and False is returned without a traceback — the retry
    decision lives with the caller, which recognises the same signal
    via :func:`is_chat_missing_error` raised through
    :class:`ChatClassificationGone`.
    """
    try:
        import chat_engine
        from functools import partial

        from shared import api_router

        if chat_fn is None:
            # Provider-aware dispatch; the test seam keeps precedence.
            chat_fn = _test_chat_fn or partial(
                api_router.chat, provider=settings.get("provider"))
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
            # Log instead of printing to stderr (the server
            # does not capture stderr). WARNING, not ERROR: the consumer
            # retries, so this is recoverable.
            logger.warning("chat classifier %s: model returned an empty title",
                           chat_id)
            return False
        # Rename through the shared helper: store rename plus
        # the chat_updated SSE event, the same path as a manual rename.
        import chat_api
        chat_api.rename_chat(chat_id, title)
        return True
    except Exception as exc:  # noqa: BLE001 - classification must never break a turn
        if is_chat_missing_error(exc):
            # The chat was deleted before it could be classified:
            # there is nothing to rename and no retry can help.
            # Deliberate skip, debug level (logging discipline);
            # the caller decides how to ack the job.
            logger.debug("chat classifier %s: chat no longer exists; "
                         "nothing to classify", chat_id)
            raise ChatClassificationGone(chat_id) from exc
        # This is the site that was hiding the real cause; the
        # full traceback must reach the log (logging discipline).
        logger.error("chat classifier %s failed", chat_id, exc_info=True)
        return False


def release_claim(store, chat_id: str) -> None:
    """Undo a failed classification so a later turn can retry.

    Called by the chat consumer after its bounded retries are
    exhausted: the claim is dropped so the next turn's
    :func:`maybe_classify_chat` guard passes and re-enqueues the job.
    """
    try:
        with store._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET classified = 0 WHERE id = ?", (chat_id,))
    except Exception:  # noqa: BLE001 - best effort only
        # Deliberate best-effort fallback; debug level per the
        # logging discipline.
        logger.debug("chat classifier %s: could not release claim",
                     chat_id, exc_info=True)


def maybe_classify_chat(store, chat_id: str,
                        settings: dict | None = None) -> bool:
    """Enqueue the classification job after a turn completes. True if enqueued.

    Called from the turn worker (``chat_api.send_chat_message``) after
    ``run_chat_turn`` returns successfully. The guard is cheap: one
    catalogue read plus the default-title check. When the chat still
    needs classification, a ``chat.classify`` job is published on the
    durable queue and the turn worker returns immediately —
    no thread is spawned and no claim is taken here (the consumer
    claims, so a replayed job cannot double-classify).

    Returns False (and does nothing) when the chat is already
    classified, the title is no longer the default (manual rename), or
    the chat has no messages.
    """
    try:
        chat = store.get_chat(chat_id)
    except Exception:  # noqa: BLE001 - a vanished chat is not an error
        # The swallow stays (a vanished chat is expected), but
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
    # The payload shape comes from the contract module.
    events_log.publish(
        events_log.CHAT_CLASSIFY_TOPIC, events_log.CHAT_CLASSIFY_TOPIC,
        contract.make_chat_classify(chat_id))
    return True


def sweep_stuck_chats(store, event_log=None) -> list[str]:
    """One bounded pass: recover chats a dead consumer left stuck.

    Two stuck states exist (both observed in production after the chat
    consumer thread died on a transient store error):

    * ``classified = 1`` with a default title and messages — the chat
      was claimed but never renamed (the consumer died between the
      claim and the rename). The cheap guard in
      :func:`maybe_classify_chat` sees ``is_classified`` and never
      re-enqueues, so the chat stays untitled forever. Recovery:
      release the claim (``release_claim``) and re-enqueue the job.
    * ``classified = 0`` with a default title and messages — the job
      may be queued above the consumer's cursor (the live consumer
      will read it: leave it alone) or the publish may have been lost
      (recovery: re-enqueue).

    A chat with a non-default title is never touched (a manual rename
    is respected). The pass is idempotent and bounded (one pass, no
    polling loop): running it twice enqueues at most one job per chat
    — the second pass sees the released claim re-claimed by the live
    consumer (or the re-enqueued job above the cursor) and skips.
    A concurrent live consumer cannot be fought: the claim guard makes
    a duplicate job harmless (the loser skips).

    Returns the list of recovered chat ids (logged at info each).
    """
    # Same dual-import pattern as ``maybe_classify_chat``: prefer the
    # package-qualified modules so producer and consumer share one
    # ``events_log`` instance (and one default log).
    try:
        from ralphman import events_log as _events_log
        from events_log import contract as _contract
    except ImportError:
        import events_log as _events_log
        from events_log import contract as _contract
    log = event_log or _events_log.get_default_log()
    recovered: list[str] = []
    try:
        chats = store.list_chats()
    except Exception:  # noqa: BLE001 - the sweep must never crash its caller
        logger.error("chat classifier: stuck-chat sweep could not read "
                     "the catalogue", exc_info=True)
        return recovered
    for chat in chats:
        chat_id = chat["id"]
        try:
            if not is_default_title(chat.get("title")):
                continue  # a manual rename is respected: never touched
            if not store.list_messages(chat_id):
                continue  # nothing to classify
            if store.is_classified(chat_id):
                # Claimed but never renamed: the consumer died between
                # the claim and the rename. Release and re-enqueue.
                release_claim(store, chat_id)
                _publish_classify(_events_log, _contract, log, chat_id)
                recovered.append(chat_id)
                logger.info("chat classifier: recovered stuck chat %s "
                            "(claimed but never renamed): claim released, "
                            "job re-enqueued", chat_id)
                continue
            # Unclaimed: the job may already be queued above the
            # consumer's cursor (the live consumer reads it — leave it
            # alone), or the publish may have been lost (re-enqueue).
            if _unread_job_exists(log, chat_id):
                continue
            _publish_classify(_events_log, _contract, log, chat_id)
            recovered.append(chat_id)
            logger.info("chat classifier: recovered stuck chat %s "
                        "(unclaimed, no queued job): job re-enqueued",
                        chat_id)
        except Exception:  # noqa: BLE001 - one bad chat must not wedge the sweep
            logger.error("chat classifier: stuck-chat sweep failed for "
                         "chat %s", chat_id, exc_info=True)
    return recovered


def _unread_job_exists(log, chat_id: str) -> bool:
    """True when a ``chat.classify`` job for ``chat_id`` is queued.

    "Queued" means above the chat consumer's cursor: the live consumer
    will read it, so the sweep must not duplicate it. The read is
    bounded (one page) and read-only — it never advances the cursor.
    """
    try:
        from ralphman import events_log as _events_log
        from events_log import contract as _contract
    except ImportError:
        import events_log as _events_log
        from events_log import contract as _contract
    # The consumer name is the chat consumer's queue identity; import
    # it from the consumer module so the two can never drift.
    try:
        from ralphman import chat_consumer as _chat_consumer
    except ImportError:
        import chat_consumer as _chat_consumer
    rows = log.read_events(
        _chat_consumer.CONSUMER_NAME,
        channel=_events_log.CHAT_CLASSIFY_TOPIC, limit=500)
    for row in rows:
        try:
            if _contract.decode_chat_classify(row) == chat_id:
                return True
        except Exception:  # noqa: BLE001 - a malformed row is not this job
            continue
    return False


def _publish_classify(events_log_module, contract_module, log, chat_id: str) -> None:
    """Publish one ``chat.classify`` job on the durable log."""
    log.publish(
        events_log_module.CHAT_CLASSIFY_TOPIC,
        events_log_module.CHAT_CLASSIFY_TOPIC,
        contract_module.make_chat_classify(chat_id))
