#!/usr/bin/env python3
"""Chat engine tool-callable factories and context-usage helpers.

Holds the factories that build the per-turn tool callables
(:func:`_make_chat_rename_fn`, :func:`_make_workspace_scope_fn`,
:func:`_make_read_skill_fn`), the per-call ``execute_tool`` kwargs
builder (:func:`_make_tool_kwargs`), the context-usage emitter
(:func:`_emit_context_usage`), and the per-turn nudge re-arm cell
(:func:`make_nudge_rearm_cell`). The compact group —
:func:`~ralphman.chat_engine.compact_fn._make_compact_fn` and its
helpers — lives in :mod:`ralphman.chat_engine.compact_fn` (extracted
here mechanically) and is re-exported below so existing
``from ...tools_fn import X`` call sites keep working.
"""

from __future__ import annotations

from ralphman.shared.token_usage import call_usage
from tools.chat_support.compact import compact_spec_for as _compact_spec_for

# Re-exported so ``from ralphman.chat_engine.tools_fn import X`` keeps
# working for the compact group extracted into .compact_fn.
from .compact_fn import (  # noqa: F401
    _compact_nudge_text,
    _compactable_tool_call_ids,
    _load_compactions,
    _make_compact_fn,
    _maybe_nudge_compact,
    _resolve_compact_summary_cap,
)

def _make_chat_rename_fn(store, chat_id: str):
    """Build the ``chat_rename_fn`` callable for one chat turn.

    The rename goes through the shared helper
    (``ralphman/chat_api.rename_chat``) so the store rename and the
    ``chat_updated`` SSE event cannot drift from the other rename paths.
    The helper resolves the store through ``paths.get_chat_store()``;
    when that global is not this turn's store (tests inject one, or the
    helper is unavailable), the rename falls back to the turn's own
    store plus a direct publish on the chat's bus channel — the same
    two steps the helper performs.
    """
    def rename(title: str) -> dict:
        try:
            import ralphman.chat_api as chat_api
            if chat_api.paths.get_chat_store() is store:
                return chat_api.rename_chat(chat_id, title)
        except Exception:  # noqa: BLE001 - fall through to the direct path
            pass
        chat = store.rename_chat(chat_id, title)
        try:
            import ralphman.events as events_module
            events_module.bus.publish(chat_id, "chat_updated", {
                "chatId": chat["id"],
                "title": chat["title"],
            })
        except Exception:  # noqa: BLE001 - the rename itself succeeded
            pass
        return chat

    return rename


def _make_workspace_scope_fn(store, chat_id: str):
    """Build the ``workspace_scope_fn`` callable for one chat turn.

    The callable ``set_scope(scoped_root) -> dict`` writes the chat's
    ``scoped_root`` catalogue column through the store's own connect
    path (migrations included). ``None`` resets the scope to the
    server default. The tool only WRITES the column; the engine
    re-resolves the scope at every turn start
    (``turn._resolve_turn_workspace``), so a swap takes effect on the
    NEXT turn — later tool calls in the SAME turn keep the scope the
    turn began with. The board/goal tools stay server-scoped
    regardless.
    """
    def set_scope(scoped_root):
        return store.set_scoped_root(chat_id, scoped_root)

    return set_scope


def _make_read_skill_fn(workspace, settings: dict):
    """Build the ``read_skill_fn`` callable for one chat turn.

    The callable ``read_skill(name) -> str`` resolves the skill
    against this turn's effective workspace (the chat's scope when
    set — ``turn._resolve_turn_workspace`` already resolved it before
    the batch executor runs) plus the built-in root, through the
    shared resolver (:mod:`shared.skills`), against the ``chat``
    consumer's enable map. The dispatch branch calls it so the
    resolution logic lives in one place; the tool factory seam keeps
    the settings plumbing (the ``skills`` per-consumer enable maps)
    off the dispatch layer. Errors surface as ``error:`` strings (the
    resolver raises ``ValueError``; the dispatcher converts).
    """
    from ralphman.shared.skills import read_skill_header, read_skill_text

    def read_skill(name: str) -> str:
        content, origin, directory = read_skill_text(name, workspace,
                                                     settings=settings)
        return read_skill_header(origin, name, directory) + content

    return read_skill


def _make_policy_chain(settings: dict):
    """Build this turn's tool-policy chain from the turn's settings.

    The chain carries the cross-tool result ceiling member
    (:mod:`tools.core.tool_policy`), resolved from the ``toolPolicy``
    settings block with the flat-key read-side fallbacks (the block
    wins per key; the flat keys are honored until normalized). One
    chain per turn: the ceilings are per-call settings, not per-call
    state.
    """
    from tools.core import build_default_chain
    return build_default_chain("chat", settings)


def _server_board_path():
    """Resolve the server board DB path at call time.

    The board/goal tools must stay server-scoped regardless of the
    chat's file scope: without an explicit ``board_path`` kwarg the
    dispatcher would resolve the default board path against the
    turn's (possibly scoped) workspace instead of the server data
    dir. Read lazily (``import paths`` inside the function) so a
    reconfigured data dir is honored; returns ``None`` if the module
    is unavailable, leaving the dispatcher's default resolution in
    place.
    """
    try:
        import ralphman.paths as paths
        return paths.BOARD_DB_FILE
    except Exception:  # noqa: BLE001 - fall back to dispatcher default
        return None


def _make_tool_kwargs(call_id, *, store, chat_id: str, settings: dict,
                      workspace=None, nudge_cell=None,
                      compact_mode: str = None,
                      compact_summary_max_chars=None, poll_interval=None,
                      kill_grace_timeout=None, taskkill_timeout=None,
                      max_write_size=None, max_hunks=None,
                      read_image_max_size=None, query_limit=None,
                      search_limit=None,
                      search_skip_dirs=None,
                      search_context_lines=None, search_max_matches=None,
                      search_line_max_chars=None) -> dict:
    """Per-call extra kwargs for ``execute_tool`` (one tool call).

    ``call_id`` is the id of the call being executed — the batch
    executor passes it in (the watch tools dispatch against it).
    ``compact_mode`` is this turn's resolved compact mode (the value
    ``build_chat_messages`` runs in): the compact tool's
    ``compaction_recorded`` payload must describe the view the next
    refetch builds, mode included.

    The tool callables built per turn from this turn's store
    (rename, compact, workspace scope) plus the optional execution
    limits — every entry is only forwarded when a value was supplied;
    the tools ignore the kwargs they do not use. ``workspace`` is this
    turn's effective workspace root (the chat's scope when set): the
    ``read_skill`` factory resolves workspace skills against it.
    ``nudge_cell`` is the turn's nudge re-arm cell from
    :func:`make_nudge_rearm_cell` (see :func:`_make_compact_fn`); None
    builds a compact callable that never re-arms anything.
    """
    # ``chat_id`` + ``chat_rename_fn``: rename context — the rename
    # callable is built from this turn's store so it publishes
    # ``chat_updated`` like every other rename path. The watch tools
    # dispatch against ``tool_call_id`` (recorded on the subscription
    # row so delivery replay can find the result). ``compact_fn``:
    # built per turn from this store, it collects every eligible
    # tool-result id and records the compaction. ``workspace_scope_fn``:
    # built per turn from this store, it writes the chat's
    # ``scoped_root`` column (set_workspace_scope). The tools ignore
    # the kwargs they do not use.
    kwargs = {
        "chat_id": chat_id,
        "tool_call_id": call_id,
        # The subagent spawn branch creates the run in THIS turn's
        # store; it is injected here rather than imported because the
        # dispatcher must never reach for a module-global store (the
        # twin-module hazard: an unconfigured twin points at the wrong
        # data dir).
        "chat_store": store,
        "chat_rename_fn": _make_chat_rename_fn(store, chat_id),
        "compact_fn": _make_compact_fn(store, chat_id, nudge_cell,
                                       compact_mode),
        "workspace_scope_fn": _make_workspace_scope_fn(store, chat_id),
        "read_skill_fn": _make_read_skill_fn(workspace, settings),
        "board_path": _server_board_path(),
        # The turn's tool-policy chain (result ceiling + read-side
        # settings mapping); every dispatched outcome runs through it.
        "policy_chain": _make_policy_chain(settings),
    }
    # ``compact_summary_max_chars``: an explicit kwarg wins (the
    # input-validation cap surface, ``_validate_summary``); without one
    # the cap is resolved from this turn's settings through the same
    # block-wins mapping the policy chain reads. The post-render
    # enforcement of the cap is the chain's job (``resultCeiling``'s
    # ``compact`` override), not this kwarg.
    optional = {
        "compact_summary_max_chars": (
            compact_summary_max_chars
            if compact_summary_max_chars is not None
            else _resolve_compact_summary_cap(settings)),
        "poll_interval": poll_interval,
        "kill_grace_timeout": kill_grace_timeout,
        "taskkill_timeout": taskkill_timeout,
        "max_write_size": max_write_size,
        "max_hunks": max_hunks,
        "read_image_max_size": read_image_max_size,
        "query_limit": query_limit,
        "search_limit": search_limit,
        "search_skip_dirs": search_skip_dirs,
        "search_context_lines": search_context_lines,
        "search_max_matches": search_max_matches,
        "search_line_max_chars": search_line_max_chars,
    }
    for key, value in optional.items():
        if value is not None:
            kwargs[key] = value
    return kwargs


def build_turn_tool_specs(provider_caps, *, shell_label=None,
                          shell=None, shell_kind=None, compact_mode=None,
                          compact_summary_max_chars=None, settings=None):
    """The per-turn offered tool list (provider-gated, mode-swapped).

    Assembles the list the turn loop sends on every model call: the
    registry's provider-gated specs; the ``run_command`` description
    swapped to name the shell this turn actually executes with (only
    when a label is known); the compact spec swapped to describe
    this turn's resolved mode with its effective summary cap in the
    description; and the parameterless ``context_window_stats`` spec
    appended (no interpolation; dispatched read-only by the batch
    executor). Extracted from the turn module to keep it under the
    file-size guardrail.
    """
    from tools.chat_support.chat_registry import tools_for
    from tools.file_tools.shell_aware_tools import shell_aware_specs

    chat_tools = tools_for(provider_caps)
    if shell_label:
        chat_tools = shell_aware_specs(chat_tools, shell, shell_kind,
                                       shell_label)
    # The compact spec swap describes this turn's mode, and its
    # summary parameter description carries the same cap the tool
    # enforces (explicit kwarg wins; else the settings value,
    # falling back to the module default).
    cap = (compact_summary_max_chars
           if compact_summary_max_chars is not None
           else _resolve_compact_summary_cap(settings or {}))
    chat_tools = [_compact_spec_for(compact_mode, cap)
                  if spec.get("function", {}).get("name") == "compact"
                  else spec
                  for spec in chat_tools]
    from ralphman.shared.context_stats import CONTEXT_WINDOW_STATS_TOOL_SPEC
    chat_tools = chat_tools + [CONTEXT_WINDOW_STATS_TOOL_SPEC]
    return chat_tools


def make_nudge_rearm_cell() -> dict:
    """Build the per-turn nudge re-arm cell (``{"nudge": None}``).

    The cell is the seam between the turn loop's context-pressure nudge
    state and the per-turn ``compact_fn`` built from it: the loop owns
    the :class:`shared.context_pressure.NudgeDecision` instance, the
    compact callable must not know about it. The loop creates the cell,
    fills ``cell["nudge"]`` with its decision once constructed, and a
    successful compaction resets that guard in place — mirroring the
    loop engine's re-arm (``ralphman/loop/tool_seams.py``).

    A FAILED compact never touches it: the loop's guard stays exactly
    as it was, so a refused compact (nothing compactable) does not
    re-open the nudge the turn already spent.
    """
    return {"nudge": None}


def _emit_context_usage(emit, chat_id: str, usage, settings: dict) -> None:
    """Publish a ``context_usage`` event for one model call.

    ``usage`` is the raw OpenAI-style usage dict from the model response
    (or None). The event carries the prompt/completion token counts, the
    configured ``contextWindow`` and the rounded ``percent`` of the
    window the prompt fills (parsed by the shared
    :func:`shared.token_usage.call_usage`). When usage is missing or
    carries no prompt token count, nothing is emitted: the UI must never
    see zeros or garbage.
    """
    call = call_usage(usage)
    if call is None:
        return
    prompt_tokens = call["prompt"]
    completion_tokens = call["completion"]
    try:
        context_window = int(settings.get("contextWindow") or 0)
    except (TypeError, ValueError):
        return
    if context_window < 1:
        return
    percent = round(prompt_tokens * 100 / context_window)
    emit("context_usage", {
        "chatId": chat_id,
        "promptTokens": prompt_tokens,
        "completionTokens": completion_tokens,
        "contextWindow": context_window,
        "percent": percent,
    })

