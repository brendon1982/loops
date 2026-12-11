#!/usr/bin/env python3
"""Auto-classifier: rename a chat after its first turn (goal 2).

Chats are used as a backlog catalogue of work ideas, but every chat
keeps its auto-generated title ("New Chat" / "Chat N"). After a chat's
first turn completes, :func:`maybe_classify_chat` (called from the turn
worker in ``chat_api.send_chat_message``) checks whether the chat still
needs classification and, if so, dispatches a one-shot model call on a
daemon thread that renames the chat.

Design notes
------------

* **Once per chat**: the guard is a DB column (``chats.classified``,
  migration 0002) plus "the title is still the auto-generated default".
  A chat the user renamed manually is never reclassified. The claim is
  an atomic conditional UPDATE (:meth:`chats.ChatStore.claim_classification`)
  so concurrent workers cannot double-classify, and the column survives
  restarts.
* **Never breaks or delays a turn**: the dispatch is a cheap guard plus
  a thread spawn; the model call itself runs on a one-shot daemon
  thread. Any failure is logged to stderr and the chat is left unnamed
  (the claim is released so a later turn can retry).
* **Rename path**: on success the rename goes through the shared
  ``chat_api.rename_chat`` helper (goal 1) so the store update and the
  ``chat_updated`` SSE event cannot drift from the manual rename path.
* Stdlib + existing shared modules only; the review pipeline's
  ``run_agent`` loop is deliberately NOT reused.
"""

from __future__ import annotations

import re
import sys
import threading

#: How many leading messages the classifier feeds the model. The first
#: user message plus the first assistant reply is usually enough to
#: title a conversation; the cap keeps the one-shot call small.
MAX_CLASSIFY_MESSAGES = 4

#: Per-message content cap (characters) for the classifier input.
MAX_CLASSIFY_CONTENT_CHARS = 2000

#: Response token cap for the one-shot title call. A title is a few
#: tokens; the cap only bounds a misbehaving model.
CLASSIFY_MAX_TOKENS = 64

CLASSIFY_PROMPT = (
    "Give this conversation a short title (max ~6 words, no quotes). "
    "Reply with the title only."
)

#: Titles the UI/store assign to brand-new chats. A chat whose title is
#: one of these (or matches the store's "Chat N" pattern) has never been
#: renamed by the user and is still a classification candidate.
DEFAULT_TITLE_PATTERN = re.compile(r"^Chat \d+$")

#: In-flight classifier threads, keyed by chat id. The set (not just the
#: thread) is what the guard checks: a thread can finish before the
#: worker's next turn, but the claim column covers that case.
_inflight_lock = threading.Lock()
_inflight: set[str] = set()

#: Test-only seam (mirrors ``chat_fn`` injection elsewhere): when set, a
#: callable, :func:`maybe_classify_chat` passes it to the classifier
#: thread instead of ``shared.api_client.chat``. Production never sets
#: it; tests use it to fake the model call without touching the network.
_test_chat_fn = None


def is_default_title(title: str) -> bool:
    """Return whether ``title`` is an auto-generated default title."""
    title = (title or "").strip()
    if not title or title.lower() == "new chat":
        return True
    return bool(DEFAULT_TITLE_PATTERN.match(title))


def build_classify_messages(history: list[dict], settings: dict = None) -> list[dict]:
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
                  api_key: str = None) -> bool:
    """Run the one-shot classification and rename. Returns True on success.

    ``chat_fn`` defaults to ``shared.api_client.chat`` and can be
    replaced in tests. On any failure the exception is logged to stderr
    and False is returned; the caller releases the claim so a later turn
    can retry.
    """
    try:
        import chat_engine
        from shared.api_client import chat as default_chat_fn

        if chat_fn is None:
            chat_fn = default_chat_fn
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
            print("chat classifier %s: model returned an empty title"
                  % chat_id, file=sys.stderr, flush=True)
            return False
        # Rename through the shared helper (goal 1): store rename plus
        # the chat_updated SSE event, the same path as a manual rename.
        import chat_api
        chat_api.rename_chat(chat_id, title)
        return True
    except Exception as exc:  # noqa: BLE001 - classification must never break a turn
        print("chat classifier %s failed: %s" % (chat_id, exc),
              file=sys.stderr, flush=True)
        return False


def _release_claim(store, chat_id: str) -> None:
    """Undo a failed classification so a later turn can retry."""
    try:
        with store._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET classified = 0 WHERE id = ?", (chat_id,))
    except Exception as exc:  # noqa: BLE001 - best effort only
        print("chat classifier %s: could not release claim: %s"
              % (chat_id, exc), file=sys.stderr, flush=True)


def _run(store, chat_id: str, settings: dict, chat_fn) -> None:
    """Classifier thread body: classify, rename, release on failure."""
    try:
        if not classify_chat(store, chat_id, settings, chat_fn=chat_fn):
            _release_claim(store, chat_id)
    finally:
        with _inflight_lock:
            _inflight.discard(chat_id)


def maybe_classify_chat(store, chat_id: str, settings: dict,
                        chat_fn=None) -> bool:
    """Dispatch the classifier after a turn completes. True if dispatched.

    Called from the turn worker (``chat_api.send_chat_message``) after
    ``run_chat_turn`` returns successfully. The guard is cheap: one
    catalogue read plus the default-title check. When the chat still
    needs classification, the claim is taken atomically and the model
    call runs on a one-shot daemon thread, so the turn worker returns
    immediately.

    Returns False (and does nothing) when the chat is already
    classified, the title is no longer the default (manual rename), a
    classifier is already in flight, or the chat has no messages.
    """
    try:
        chat = store.get_chat(chat_id)
    except Exception:  # noqa: BLE001 - a vanished chat is not an error
        return False
    if store.is_classified(chat_id) or not is_default_title(chat.get("title")):
        return False
    if not store.list_messages(chat_id):
        return False
    with _inflight_lock:
        if chat_id in _inflight:
            return False
        _inflight.add(chat_id)
    if not store.claim_classification(chat_id):
        # Lost the race (another worker classified first): not an error.
        with _inflight_lock:
            _inflight.discard(chat_id)
        return False
    if _test_chat_fn is not None:
        chat_fn = _test_chat_fn
    thread = threading.Thread(
        target=_run, args=(store, chat_id, settings, chat_fn),
        name="chat-classify-%s" % chat_id, daemon=True)
    thread.start()
    return True