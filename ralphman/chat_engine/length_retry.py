#!/usr/bin/env python3
"""Token-cap truncation handling for the chat turn loop.

The shared API clients surface ``finish_reason`` on every returned
message (the cross-dialect key documented in ``shared/api_router``).
A response truncated at the token cap (``finish_reason == "length"``)
is logged with the configured cap and the completion usage, and — when
the turn produced no tool calls — nudged back to the model with a
bounded retry counter so a persistently truncated turn cannot loop
forever. Length turns whose tool calls came through log the warning
but proceed: the calls are valid.
"""

import logging

logger = logging.getLogger("ralphman.chat_engine.length_retry")

#: Retry cap for one turn truncated at the token cap. After the cap the
#: truncated reply ends the turn as-is (the same bound as the loop
#: engine's length-truncation retry).
LENGTH_RETRY_MAX = 2

#: The nudge wording sent back when a response hit the token cap.
LENGTH_RETRY_NUDGE_TEXT = (
    "Your previous response was cut off because it reached the maximum "
    "response length. Re-emit the response more concisely, or split the "
    "remaining work into smaller pieces using tool calls, and complete it."
)


def length_retry_text() -> str:
    """The user-message wording nudging the model past a truncation."""
    return LENGTH_RETRY_NUDGE_TEXT


def warn_length_truncation(message: dict, chat_id: str,
                           max_tokens=None) -> None:
    """Log that ``message`` was truncated at the token cap.

    Names the configured cap and the completion usage (when carried)
    so a max-tokens misconfiguration is visible instead of silent.
    """
    usage = message.get("usage")
    completion_tokens = None
    if isinstance(usage, dict):
        completion_tokens = usage.get("completion_tokens")
    logger.warning(
        "chat %s: response truncated at the token cap "
        "(max_tokens=%s, completion_tokens=%s)",
        chat_id, max_tokens, completion_tokens)


def append_length_nudge(messages: list, persist, content: str,
                        usage) -> str:
    """Append the truncated reply and the retry nudge to the API view.

    ``messages`` is the turn's live API view; ``persist`` is the
    turn's persist-and-emit helper (``turn._add``) so the truncated
    reply and the nudge both become durable messages. Returns the
    nudge text.
    """
    nudge = length_retry_text()
    messages.append({"role": "assistant", "content": content})
    persist("assistant", content, usage=usage)
    messages.append({"role": "user", "content": nudge})
    persist("user", nudge)
    return nudge


def should_retry_truncation(message: dict, retries_used: int) -> bool:
    """True when a truncated text-only response should be retried.

    Only ``finish_reason == "length"`` with no tool calls qualifies
    (tool calls that came through are valid), and the retries are
    bounded by :data:`LENGTH_RETRY_MAX` — past the cap the truncated
    reply ends the turn as-is.
    """
    if message.get("finish_reason") != "length":
        return False
    if message.get("tool_calls"):
        return False
    return retries_used < LENGTH_RETRY_MAX
