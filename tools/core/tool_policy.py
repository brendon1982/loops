"""The composable tool-policy chain over ``ToolOutcome`` results.

A **chain** is an ordered list of small policy members (chain of
responsibility); the dispatch choke point
(``tools/core/dispatch.py::make_execute_tool``) runs the members in
order over the ``ToolOutcome`` a tool branch produced, before
returning. The chain itself knows no member's internals: members are
addable, removable, and conditionally applicable per tool, per engine,
and per call — that composition is the whole point. Request-side
policy (permissions, argument validation) would need a second seam at
the top of ``execute_tool``; the uniform contract here already allows
decision members (a member may return an error ``ToolOutcome`` instead
of modifying the result), but building them is out of scope.

The contract (docs/tool-policy.md, the settled blueprint):

- :class:`ToolPolicy` — ``name``, ``applies(tool_name, ctx)``,
  ``apply(outcome, ctx) -> ToolOutcome``. A member that does not
  apply returns the outcome untouched.
- Members may only touch ``outcome.result`` (the string); ``images``
  and the ``exit_code``/``timed_out`` metadata are opaque to result
  policies — image-size gates live pre-call, in the tools.
- :class:`ResultCeilingPolicy` is the first member: a cross-tool
  CHAR ceiling over the rendered result, enforced with the shared
  ``tools/support/hedge_truncation`` helper (the one contract; the
  member must not fork it).

Chain construction from settings is a separate factory step
(:func:`build_default_chain`): each engine builds its own chain from
its resolved settings and injects it at ``make_execute_tool`` time.
The read-side resolution (:func:`build_result_ceiling`) reads the
``toolPolicy`` settings block — the ceiling's only source. (The
retired flat keys ``maxOutput`` / ``boardToolMaxChars`` no longer feed
it; settings files carrying them load as ignored orphans.)

Tool-specific behavior comes from the per-tool override map or a
member's ``applies()`` condition — never from tool-name if-chains in
the policy core. Result truncation is purely a policy concern: tools
return their full output and the chain does every cut.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from tools.core.outcome import ToolOutcome
from tools.support.hedge_truncation import (
    DEFAULT_MARKER_SETTING,
    truncate_hedged,
)

logger = logging.getLogger("ralphman.tools.policy")

#: Per-tool marker names for the block-path keys a per-tool override
#: reads; the marker must name the key that actually capped the result.
_TOOL_MARKER_SETTINGS = {
    "run_command": "toolPolicy.resultCeiling.tools.run_command",
    "compact": "toolPolicy.resultCeiling.tools.compact",
}


@dataclass(frozen=True)
class PolicyContext:
    """The per-call context a chain member reads.

    ``engine`` names the registry the call came from (``"chat"``,
    ``"subagent"``, ``"loop"``) so a member can condition on it;
    ``settings`` carries the resolved ``toolPolicy`` block (or
    ``None``) so a member can re-resolve per call; ``extra`` is an
    open map for per-call flags future members may need. The dataclass
    is immutable — a member reads context, never mutates it.
    """

    engine: str = ""
    settings: dict | None = None
    extra: dict = field(default_factory=dict)


class ToolPolicy:
    """The uniform member contract.

    Subclasses implement ``applies`` and ``apply``; the base raises so
    a half-built member fails loudly instead of silently passing
    results through.
    """

    name: str = ""

    def applies(self, tool_name: str, ctx: PolicyContext) -> bool:
        raise NotImplementedError

    def apply(self, outcome: ToolOutcome,
              ctx: PolicyContext) -> ToolOutcome:
        raise NotImplementedError


class ToolPolicyChain:
    """An ordered list of members; adding/removing is list surgery.

    The chain itself never knows a member's internals: ``add``
    appends, ``remove`` drops by member name, and ``run`` walks the
    list in order. Members may only replace the outcome they are
    handed (a member returning ``None`` is a member bug, logged and
    treated as pass-through rather than dropping the result).
    """

    def __init__(self, members: list | None = None):
        self.members: list = list(members or [])

    def add(self, member: ToolPolicy) -> None:
        """Append one member to the end of the chain."""
        self.members.append(member)

    def remove(self, name: str) -> bool:
        """Drop every member named ``name``; True when any matched."""
        before = len(self.members)
        self.members = [m for m in self.members if m.name != name]
        return len(self.members) < before

    def run(self, outcome: ToolOutcome, tool_name: str,
            ctx: PolicyContext | None = None) -> ToolOutcome:
        """Run every applicable member in order over ``outcome``."""
        ctx = ctx or PolicyContext()
        for member in self.members:
            try:
                if not member.applies(tool_name, ctx):
                    continue
                updated = member.apply(outcome, ctx)
            except Exception:  # noqa: BLE001 - a member must never
                # kill a tool call: log and treat the member as
                # pass-through (never swallow silently).
                logger.warning(
                    "tool policy member %r raised on %s; passing the "
                    "outcome through", getattr(member, "name", member),
                    tool_name, exc_info=True)
                continue
            if updated is None:
                logger.warning(
                    "tool policy member %r returned None on %s; keeping "
                    "the previous outcome",
                    getattr(member, "name", member), tool_name)
                continue
            outcome = updated
        return outcome


class ResultCeilingPolicy(ToolPolicy):
    """The first member: a cross-tool char ceiling, hedge-truncated.

    One char ceiling for every tool's rendered result, with a
    per-tool override map (chars, or ``None`` for an explicit
    opt-out). The cut runs through the shared
    :func:`~tools.support.hedge_truncation.truncate_hedged` helper;
    the marker names the ``toolPolicy`` block key the ceiling read
    (a per-tool override names its own key; see
    :data:`_TOOL_MARKER_SETTINGS`).

    ``applies`` is False ONLY for an explicit per-tool opt-out
    (override ``None``). A missing override — and a chain built
    without any ceiling configuration — applies the cross-tool
    default, which may itself be ``None`` (disabled: the member then
    passes results through untouched, so an unconfigured call is
    uncapped exactly as today).
    """

    name = "result_ceiling"

    def __init__(self, default_chars: int | None = None,
                 tools: dict | None = None):
        self.default_chars = default_chars
        self.tool_overrides: dict = dict(tools or {})

    def _ceiling(self, tool_name: str) -> int | None:
        if tool_name in self.tool_overrides:
            return self.tool_overrides[tool_name]
        return self.default_chars

    def applies(self, tool_name: str, ctx: PolicyContext) -> bool:
        return self._ceiling(tool_name) is not None

    def apply(self, outcome: ToolOutcome,
              ctx: PolicyContext) -> ToolOutcome:
        max_chars = self._ceiling(outcome.metadata.get("tool", ""))
        if max_chars is None or outcome.result is None:
            return outcome
        marker = _TOOL_MARKER_SETTINGS.get(
            outcome.metadata.get("tool", ""), DEFAULT_MARKER_SETTING)
        truncated = truncate_hedged(outcome.result, max_chars, marker)
        if truncated == outcome.result:
            return outcome
        return ToolOutcome(
            result=truncated,
            exit_code=outcome.exit_code,
            duration_s=outcome.duration_s,
            timed_out=outcome.timed_out,
            command=outcome.command,
            metadata=outcome.metadata,
            images=outcome.images,
        )


def _as_optional_int(value):
    """Tolerant int coercion: ``None`` passes, bools/malformed -> None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_result_ceiling(settings=None, engine: str = "chat",
                         flat_fallbacks: dict | None = None):
    """Resolve the ``ResultCeilingPolicy`` from a settings mapping.

    The ``toolPolicy`` block is the ceiling's only source: a missing
    member or key disables what it names (no cross-tool default, no
    per-tool override), and the retired flat keys (``maxOutput`` /
    ``boardToolMaxChars``) are ignored wherever they appear. A chain
    built without any configuration stays uncapped. ``engine`` and
    ``flat_fallbacks`` are accepted for call-site compatibility; only
    the still-live ``compactSummaryMaxChars`` flat key is read (from
    ``settings`` / ``flat_fallbacks``) as the compact result ceiling's
    fallback override.
    """
    settings = settings or {}
    block = (settings.get("toolPolicy")
             if isinstance(settings.get("toolPolicy"), dict) else {})
    ceiling = (block.get("resultCeiling")
               if isinstance(block.get("resultCeiling"), dict) else {})

    default_chars = _as_optional_int(ceiling.get("chars"))

    tools_block = (ceiling.get("tools")
                   if isinstance(ceiling.get("tools"), dict) else {})
    tools: dict = {}
    for name, value in (tools_block or {}).items():
        if value is None:
            tools[name] = None  # explicit opt-out
        else:
            tools[name] = _as_optional_int(value)
    if "compact" not in tools:
        flat_compact = None
        if engine != "chat" and flat_fallbacks:
            flat_compact = flat_fallbacks.get("compactSummaryMaxChars")
        if flat_compact is None and flat_fallbacks:
            flat_compact = settings.get("compactSummaryMaxChars")
        tools["compact"] = _as_optional_int(flat_compact)
    return ResultCeilingPolicy(default_chars=default_chars, tools=tools)


def build_default_chain(engine: str, settings=None,
                        flat_fallbacks: dict | None = None):
    """The chain each registry builds from its resolved settings.

    Today the chain carries the result-ceiling member only; future
    members (permission/decision members first in chain order)
    append here, so engine wiring never changes when the chain grows.
    ``settings`` is the engine's settings view (the chat dict, or a
    projection of the ``toolPolicy`` block); ``flat_fallbacks`` is
    the flat-key view when the engine reads its caps from a
    dataclass rather than the settings dict (only
    ``compactSummaryMaxChars`` still has a flat-key fallback).
    """
    chain = ToolPolicyChain()
    chain.add(build_result_ceiling(settings, engine=engine,
                                   flat_fallbacks=flat_fallbacks))
    return chain
