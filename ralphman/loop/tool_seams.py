"""Per-turn tool-dispatch seam builders for the loop engine.

The tool-call executor (:func:`ralphman.loop.steps.execute_calls`)
needs two callables wired per assistant turn: the in-memory ``compact``
callable (:func:`_make_loop_compact_fn`) and the ``read_skill``
resolution callable (:func:`make_read_skill_fn`). Both are built here
so the executor itself stays focused on call bookkeeping — duplicated
call detection, blocking, event emission.

Run with:  python -m unittest ralphman.loop.tests.test_tool_seams -v
"""

from __future__ import annotations

from shared.context_pressure import DEFAULT_KEEP_RECENT, collapse_tool_results
from shared.skills import read_skill_text

from .state import _RunState


def make_loop_compact_fn(state: _RunState, iteration: int, step: int,
                         messages: list[dict], nudge):
    """Build the compact callable for one assistant turn.

    The callable ``compact(summary) -> dict`` the ``compact`` tool runs
    against this iteration's in-memory message list: it collapses older
    tool results (keep-recent) via
    :func:`shared.context_pressure.collapse_tool_results` and records
    the compaction as an iteration event (the message log is the
    diagnosability surface). ``nudge`` is reset afterwards: the
    compaction is the pressure relief, so a later crossing may nudge
    again. The input list is never mutated in place — the new list is
    swapped into the caller's list so every later reference (including
    the live ``messages`` in ``execute_calls``) sees the collapse.
    """
    def loop_compact_fn(summary: str) -> dict:
        before = list(messages)
        total = sum(1 for m in before
                    if isinstance(m, dict) and m.get("role") == "tool")
        if total <= DEFAULT_KEEP_RECENT:
            return {"collapsed": 0, "stripped_chars": 0}
        collapsed = collapse_tool_results(
            before, summary, keep_recent=DEFAULT_KEEP_RECENT)
        stripped_chars = sum(
            len(m.get("content") or "") for m in before
            if isinstance(m, dict) and m.get("role") == "tool"
        ) - sum(
            len(m.get("content") or "") for m in collapsed
            if isinstance(m, dict) and m.get("role") == "tool"
        )
        count = total - DEFAULT_KEEP_RECENT
        messages[:] = collapsed
        nudge.nudged = False
        nudge.last_prompt_tokens = None
        state.emit(iteration, "compact", step, {
            "collapsed": count,
            "stripped_chars": stripped_chars,
            "summary_chars": len(summary or ""),
            "keep_recent": DEFAULT_KEEP_RECENT,
        })
        return {"collapsed": count, "stripped_chars": stripped_chars}

    return loop_compact_fn


def make_read_skill_fn(state: _RunState):
    """Build the loop's ``read_skill(name) -> str`` dispatch callable.

    The callable resolves a skill name against the run's workspace
    (the feature worktree when present, else the resolved source root
    — whatever the scheduler passed as the run's working directory)
    through the shared resolver (:mod:`shared.skills`) with the
    ``loop`` consumer's enable map, so the loop defaults apply.
    Resolution errors (``ValueError``) are converted to the
    dispatcher's ``error:`` string convention here. Mirrors the chat
    side's ``ralphman.chat_engine.tools_fn._make_read_skill_fn``.
    """
    workspace = state.workspace
    resolver_settings = state.skills_resolver_settings()

    def read_skill_fn(name: str) -> str:
        try:
            content, origin = read_skill_text(name, workspace,
                                              settings=resolver_settings,
                                              consumer="loop")
        except ValueError as exc:
            return "error: %s" % exc
        return "[%s skill: %s]\n\n%s" % (origin, name, content)

    return read_skill_fn
