"""Reasoning-effort parameter: shared enumeration and per-dialect
translation.

This module owns the translation from one internal reasoning-effort
value onto each API dialect's native reasoning parameter. It is
deliberately the single place that knows the wire shapes — the clients
never pass-through an effort string to an endpoint, because effort
spelling is not universally portable: engines advertise different
effort lists (one observed local Responses engine advertised
max/high/low/none and accepted an out-of-list ``medium`` without
error), and an unknown value is a hard error here rather than a guess
on the wire.

Enumeration
-----------
``REASONING_EFFORTS`` is ``"none" | "low" | "medium" | "high"``. This
is parameter-level only. ``None`` means "unset": clients omit every
reasoning field from the wire payload entirely, distinct from
``"none"``, which explicitly asks the dialect for its disable
spelling. The user-facing thinking-level settings keys
(``loopThinkingLevel`` / ``chatThinkingLevel`` /
``subagentThinkingLevel``) store their level as a string (``"auto"``
by default) and are converted at the consumer call sites via
:func:`resolve_effort`.

Wire shapes
-----------
OpenAI-compatible: the flat string field ``reasoning_effort``.
Responses: ``reasoning: {"effort": <effort>}``. The Responses dialect
keeps every enumeration level as-is, including ``"none"`` (the local
engine's disable spelling); no effort-level filtering happens here.
Anthropic: ``thinking: {"type": "enabled", "budget_tokens": N}`` with
a per-effort budget map. The budgets are user-configurable through the
``anthropicThinkingBudgetLow/Medium/High`` settings keys; callers
inject the resolved mapping via the ``budgets`` parameter (see
:func:`default_anthropic_budgets`). ``ANTHROPIC_BUDGETS`` holds the
defaults (low=2048, medium=8192, high=16384) used when no override is
supplied — identical to what the settings defaults carry, so an
unchanged settings file produces the same wire payload.

Constraints resolved here (documented decisions, not client policy)
-------------------------------------------------------------------
- Anthropic requires ``budget_tokens`` strictly less than the request's
  ``max_tokens``; :func:`anthropic_reasoning_fields` raises
  ``ValueError`` when violated.
- Anthropic's extended thinking requires ``temperature: 1``: the
  temperature field is omitted entirely whenever reasoning is
  enabled, whatever the caller supplied (the client follows this
  module's resolution rather than owning the rule).

Response side (current behaviour): the shared clients return response
content as-is; ``thinking``/reasoning output blocks in a response are
not surfaced to callers. Response-side visibility is a separate
concern and is not handled here.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

#: Logger for the best-effort budget-resolution fallback
#: (:func:`default_anthropic_budgets`).
logger = logging.getLogger(__name__)

#: The internal reasoning-effort enumeration. ``None`` (not a member)
#: is the unset sentinel: every reasoning field is omitted from the
#: wire payload.
REASONING_EFFORTS = ("none", "low", "medium", "high")

#: Default Anthropic thinking budgets (``budget_tokens`` per effort
#: level), used when no user-configured mapping is injected. These
#: are the values of the ``anthropicThinkingBudgetLow/Medium/High``
#: settings defaults (``ralphman/settings/defaults.py`` keeps the two
#: mirrored, verified by a settings test).
ANTHROPIC_BUDGETS = {"low": 2048, "medium": 8192, "high": 16384}

#: Anthropic's disable spelling for extended thinking: an explicit
#: ``{"type": "disabled"}`` block. (Omitting the ``thinking`` field
#: entirely is the unset path, not this one.)
ANTHROPIC_DISABLE = {"type": "disabled"}

#: OpenAI-compatible disable spelling for ``reasoning_effort``: the
#: public API accepts ``"none"`` to disable reasoning; the string is
#: passed as-is for the other levels.
OPENAI_DISABLE = "none"


class UnknownReasoningEffortError(ValueError):
    """Raised when an effort value is outside :data:`REASONING_EFFORTS`.

    Effort strings are not universally portable across engines, so
    this module translates and never passes through: an unknown value
    fails here with the valid set named, instead of reaching the wire.
    """

    def __init__(self, effort: object) -> None:
        valid = ", ".join(repr(level) for level in REASONING_EFFORTS)
        super().__init__(
            f"unknown reasoning effort {effort!r}; "
            f"valid levels are: {valid}")


def _check_effort(effort: str) -> str:
    """Validate ``effort`` against the enumeration, returning it.

    Raises :class:`UnknownReasoningEffortError` for anything outside
    :data:`REASONING_EFFORTS`.
    """
    if effort not in REASONING_EFFORTS:
        raise UnknownReasoningEffortError(effort)
    return effort


#: The settings-level spelling that means "no preference": the stored
#: value of the ``loopThinkingLevel`` / ``chatThinkingLevel`` /
#: ``subagentThinkingLevel`` keys when the user has not chosen a level.
AUTO_EFFORT = "auto"


def resolve_effort(setting_value: object) -> str | None:
    """Convert a stored thinking-level setting into a wire effort value.

    ``"auto"``, ``None``, or any missing value returns ``None``
    (unset: every consumer omits the reasoning field from the wire
    payload entirely). Any other value passes through verbatim —
    including ``"none"``, the reasoning module's explicit disable
    spelling (distinct from unset). Unknown levels raise
    :class:`UnknownReasoningEffortError`: the settings validation
    channel rejects them before storage, so an unknown value here is
    a drift bug, not a user input to tolerate.
    """
    if setting_value is None or setting_value == AUTO_EFFORT:
        return None
    return _check_effort(setting_value)


def openai_reasoning_fields(effort: str) -> dict:
    """Translate an effort level into the OpenAI-compatible fields.

    Returns ``{"reasoning_effort": <effort>}`` — the effort string
    reaches the wire verbatim (including ``"none"``, the public API's
    disable spelling).
    """
    effort = _check_effort(effort)
    return {"reasoning_effort": effort}


def responses_reasoning_fields(effort: str) -> dict:
    """Translate an effort level into the Responses ``reasoning`` field.

    Returns ``{"reasoning": {"effort": <effort>}}`` — the effort
    string reaches the wire verbatim (including ``"none"``, the local
    Responses engine's disable spelling). Unknown levels fail via
    :func:`_check_effort` before the wire.
    """
    effort = _check_effort(effort)
    return {"reasoning": {"effort": effort}}


def anthropic_reasoning_fields(effort: str, max_tokens: int, *,
                               budgets: Mapping[str, int] | None = None) -> dict:
    """Translate an effort level into the Anthropic ``thinking`` block.

    Returns ``{"thinking": {"type": "enabled", "budget_tokens": N}}``
    with the per-effort budget from ``budgets`` (the user-configured
    mapping — see :func:`default_anthropic_budgets`), or
    ``{"thinking": ANTHROPIC_DISABLE}`` for ``"none"``. ``budgets``
    ``None`` (the production default when no user override exists)
    falls back to :data:`ANTHROPIC_BUDGETS`.

    Raises ``ValueError`` when the effort's ``budget_tokens`` is not
    strictly less than ``max_tokens`` — Anthropic rejects such
    requests, so the constraint fires here with an actionable message
    instead of as an API error.
    """
    effort = _check_effort(effort)
    if effort == "none":
        return {"thinking": dict(ANTHROPIC_DISABLE)}
    budget = (ANTHROPIC_BUDGETS if budgets is None else budgets)[effort]
    if budget >= max_tokens:
        raise ValueError(
            f"reasoning effort {effort!r} needs budget_tokens={budget} "
            f"below max_tokens (got {max_tokens}); raise max_tokens or "
            "lower the effort level")
    return {"thinking": {"type": "enabled", "budget_tokens": budget}}


def default_anthropic_budgets(settings: Mapping[str, object] | None) -> dict:
    """Resolve the Anthropic budget map from a user settings dict.

    Reads the ``anthropicThinkingBudgetLow/Medium/High`` settings keys
    (validated integers, minimum 1) into the ``{"low", "medium",
    "high"}`` mapping :func:`anthropic_reasoning_fields` expects.

    Defensive by design: a missing or un-coercible value for one level
    falls back to that level's :data:`ANTHROPIC_BUDGETS` default
    (debug-logged — the fallback never breaks the caller's turn). The
    result always covers every enabled effort level.
    """
    budget = {}
    for level, key in (("low", "anthropicThinkingBudgetLow"),
                       ("medium", "anthropicThinkingBudgetMedium"),
                       ("high", "anthropicThinkingBudgetHigh")):
        value = (settings or {}).get(key)
        try:
            budget[level] = int(value)
        except (TypeError, ValueError):
            logger.debug("settings key %r is not a usable thinking budget "
                         "(%r); using the default %d",
                         key, value, ANTHROPIC_BUDGETS[level],
                         exc_info=True)
            budget[level] = ANTHROPIC_BUDGETS[level]
    return budget


def resolve_temperature(temperature: float | None,
                        reasoning_effort: str | None) -> float | None:
    """Resolve the temperature to send given the reasoning setting.

    Decision: when reasoning is enabled (any effort level, including
    ``"none"`` — the request explicitly carries a reasoning field),
    the temperature field is omitted entirely. Anthropic's extended
    thinking requires ``temperature: 1`` and rejects other values,
    so omitting the field (the model's default sampling applies) is
    safe across dialects; forwarding a caller's 0 would break the
    Anthropic path. When reasoning is unset (``None``), the caller's
    temperature passes through unchanged (including a 0 — omission,
    not falsiness, stays the rule).
    """
    if reasoning_effort is not None:
        return None
    return temperature
