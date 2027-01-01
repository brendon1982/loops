"""Loop settings builder and the production card-loop runner.

Extracted from the ``scheduler_service`` module (file-size split): the
loop instruction resolver, the settings builder, the card-loop runner,
and the shell detection helper. Path/store access goes through
``paths``.

Workspace resolution (the dist/source seam)
-------------------------------------------

The loop's workspace directory is resolved per card from the card's
FEATURE, never blindly from ``paths.ROOT_DIR``
(:func:`resolve_workspace_directory`):

1. the feature's ``worktree_path`` when the directory still exists
   (the Phase 5 coordinator creates it when the feature's first goal
   enters ``wip``). A stored path that no longer exists means the
   workspace checkout (or the worktree root) moved — the loop resolves
   the canonical location under the CURRENT worktree root instead of
   silently running in the stale checkout (:func:`_resolve_stale_worktree`);
   the worktree BASE is always the real source checkout
   (:func:`ralphman.source_root.resolve_source_base`), never the dist
   artifact;
2. otherwise the resolved source checkout (``RALPH_SOURCE_ROOT`` ??
   ``paths.ROOT_DIR`` — the rule is documented in
   :mod:`ralphman.source_root`; the feature-less fallback is the
   source checkout the launchers point at, so a dist-run server with
   ``--root`` still loops against the real checkout).
"""

from __future__ import annotations

import logging
import os
import threading
from typing import TYPE_CHECKING

import ralphman.paths as paths

logger = logging.getLogger(__name__)


def resolve_loop_instructions() -> str:
    """Resolve the loop's instruction text: settings -> default.

    1. the global ``loopPrompt`` setting (the single source of truth);
    2. ``shared.prompts.DEFAULT_PROMPT`` (the engine default).

    A failing settings lookup falls through to the default; the
    resolution must never fail the loop.
    """
    from ralphman.shared.prompts import DEFAULT_PROMPT

    try:
        import ralphman.chat_api as chat_api
        prompt = str(chat_api.get_settings().get("loopPrompt") or "").strip()
        if prompt:
            return prompt
    except Exception:  # noqa: BLE001 - the settings layer is optional
        logger.debug("loop settings lookup failed; using the default "
                     "prompt", exc_info=True)
    return DEFAULT_PROMPT


if TYPE_CHECKING:  # pragma: no cover - import for type checkers only
    from ralphman.loop import settings as _loop_settings


def _build_loop_settings() -> _loop_settings.Settings:
    """Build a ralphman.loop Settings from the current settings store.

    The API key follows the same convention as every other surface:
    ``RALPH_API_KEY`` from the environment — the standardized key
    variable on every provider.
    """
    from ralphman.loop.settings import Settings
    from ralphman.shared.reasoning import default_anthropic_budgets, resolve_effort

    import ralphman.chat_api as chat_api
    data = chat_api.get_settings()
    return Settings(
        base_url=data["baseUrl"],
        api_key=os.environ.get("RALPH_API_KEY", ""),
        model=data["model"],
        provider=data.get("provider", "openai-compatible"),
        # The user-configured Anthropic thinking budgets, resolved
        # from the settings keys (per-level fallback to the module
        # defaults inside the resolver).
        anthropic_thinking_budgets=default_anthropic_budgets(data),
        # "auto" (the stored default) converts to None — no reasoning
        # field on the wire; an explicit level passes through.
        thinking_level=resolve_effort(data.get("loopThinkingLevel")),
        max_iterations=data["maxIterations"],
        max_steps=data["maxSteps"],
        progress_steps=data["progressSteps"],
        command_timeout=float(data["commandTimeout"]),
        max_output=int(data["maxOutput"]),
        max_tokens=int(data["maxTokens"]),
        context_window=int(data["contextWindow"]),
        compact_summary_max_chars=int(data["compactSummaryMaxChars"]),
        poll_interval=float(data["pollInterval"]),
        kill_grace_timeout=float(data["killGraceTimeout"]),
        taskkill_timeout=float(data["taskkillTimeout"]),
        max_write_size=int(data["maxWriteSize"]),
        max_edit_hunks=int(data["maxEditHunks"]),
        read_image_max_size=int(data["readImageMaxSizeMB"]) * 1024 * 1024,
        search_skip_dirs=list(data["searchSkipDirs"]),
        search_context_lines=int(data["searchContextLines"]),
        search_max_matches=int(data["searchMaxMatches"]),
        search_line_max_chars=int(data["searchLineMaxChars"]),
        code_tools_max_file_size=int(data["codeToolsMaxFileSize"]),
        code_outline_max_entries=int(data["codeOutlineMaxEntries"]),
        code_search_def_max_results=int(data["codeSearchDefMaxResults"]),
        code_search_def_max_bytes=int(data["codeSearchDefMaxBytes"]),
        code_search_node_max_results=int(data["codeSearchNodeMaxResults"]),
        code_edit_node_max_replacements=int(
            data["codeEditNodeMaxReplacements"]),
        code_workspace_languages=data.get("codeToolsWorkspaceLanguages"),
        progress_limit=int(data["progressPromptLimit"]),
        prompt_files=list(data["promptFiles"]),
        prompt_file_limit=int(data["promptFileLimit"]),
        project_guidance_hint=data["projectGuidanceHint"],
        interval=float(data["interval"]),
        board_path=paths.BOARD_DB_FILE,
        # The composable tool-policy block (tools/core/tool_policy.py):
        # the engine projects it verbatim onto its Settings field; the
        # chain builder does the tolerant resolution.
        tool_policy=data.get("toolPolicy"),
        skills=data.get("skills"),
        skills_dir=data.get("skillsDir"),
    )


def _resolve_stale_worktree(card: dict, feature: dict,
                            stale_path: str) -> str | None:
    """Re-resolve a feature worktree whose stored path no longer exists.

    A stored ``worktree_path`` that is not an existing directory means
    the workspace checkout (or the worktree root) moved: the feature
    branch survives a move, the worktree directory does not. The
    canonical worktree location is derivable —
    ``<branch-name(feature-id)>`` under the CURRENT worktree root
    (:data:`paths.WORKTREE_ROOT_DIR`) — so the loop runs there when
    present instead of silently pointing at the old checkout.

    Returns the re-resolved directory when it exists, else ``None``
    (the caller falls back to the source checkout). Every re-resolution
    attempt is logged at debug; the resolution never raises.
    """
    import logging

    logger = logging.getLogger(__name__)
    feature_id = feature.get("id") or card.get("feature_id")
    resolved = None
    try:
        from ralphman.worktree import WorktreeError, branch_name_for

        branch = feature.get("branch") or branch_name_for(feature_id or "")
        target = os.path.join(paths.WORKTREE_ROOT_DIR, *branch.split("/"))
        if os.path.isdir(target):
            resolved = target
    except Exception:  # noqa: BLE001 - resolution must never fail the loop
        logger.debug("loop_runner: could not derive the canonical worktree "
                     "location for feature %s (stale path %s)",
                     feature_id, stale_path, exc_info=True)
    if resolved:
        logger.debug("loop_runner: feature %s worktree path %s does not "
                     "exist (checkout moved?); using %s",
                     feature_id, stale_path, resolved)
    else:
        logger.debug("loop_runner: feature %s worktree path %s does not "
                     "exist and no canonical location was found under %s; "
                     "falling back to the source checkout",
                     feature_id, stale_path, paths.WORKTREE_ROOT_DIR)
    return resolved


def resolve_feature_worktree(card: dict) -> str | None:
    """The card's feature's ``worktree_path``, or ``None``.

    ``None`` when the card has no feature, the feature row cannot be
    loaded (logged, never fatal), or the feature has no worktree yet.
    A non-empty value means the loop runs on a feature branch in a
    worktree and the system prompt must carry the worktree clause.

    A stored ``worktree_path`` whose directory no longer exists is
    re-resolved to the canonical location under the current worktree
    root (:func:`_resolve_stale_worktree`) — the loop must never
    silently run against a moved-away checkout.
    """
    feature_id = card.get("feature_id")
    if not feature_id:
        return None
    try:
        feature = paths.get_board_store().get_feature(feature_id)
    except Exception:  # noqa: BLE001 - a vanished feature must not
        # fail the loop; fall back to the source checkout.
        import logging
        logging.getLogger(__name__).warning(
            "loop_runner: could not load feature %s for card %s; "
            "falling back to the source checkout",
            feature_id, card.get("id"), exc_info=True)
        return None
    worktree_path = (feature or {}).get("worktree_path")
    if not worktree_path:
        return None
    if os.path.isdir(worktree_path):
        return worktree_path
    return _resolve_stale_worktree(card, feature or {}, worktree_path)


def resolve_workspace_directory(card: dict) -> str:
    """The workspace directory the loop for *card* runs in.

    The card's feature's ``worktree_path`` when the feature has a
    worktree; otherwise the resolved source checkout (see the module
    docstring for the resolution rule). A vanished feature row falls
    back to the source checkout — the loop must never fail on a
    missing feature row.
    """
    worktree_path = resolve_feature_worktree(card)
    if worktree_path:
        return worktree_path
    from ralphman.source_root import resolve_source_base
    return resolve_source_base()


def _run_card_loop(card: dict, cancel_event: threading.Event,
                   force_progress_event: threading.Event | None = None):
    """Production loop runner: run the v2 loop engine for one card.

    Called by the scheduler on its worker thread. The card's goal text
    comes from its goal database; events go to the goal database via
    :class:`ralphman.loop.sinks.SqliteEventSink`, wrapped in
    :class:`ralphman.loop.sink_publish.PublishingSink` so every
    iteration finish also publishes the durable ``goal.iteration``
    topic. The workspace is
    resolved from the card's feature (:func:`resolve_workspace_directory`).
    Returns a :class:`ralphman.loop.engine.LoopResult`.
    """
    from ralphman.board import resolve_goal_db
    from ralphman.loop.engine import run_loop
    from ralphman.loop.progress_store import ProgressStore
    from ralphman.loop.sinks import SqliteEventSink
    from ralphman.loop.sink_publish import PublishingSink
    from tools import sqlite_conn

    goal_db = resolve_goal_db(card.get("goal_db"), card.get("id"))
    if not goal_db or not os.path.isfile(goal_db):
        from ralphman.loop.engine import LoopResult
        return LoopResult("failed", error="goal database not found: %s"
                          % (goal_db or "<none>"))
    conn = sqlite_conn.connect(goal_db, mode="reader")
    try:
        row = conn.execute(
            "SELECT title, body FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    goal_text = ""
    if row:
        goal_text = "\n\n".join(part for part in row if part)
    sink = SqliteEventSink(goal_db)
    # The durable ``goal.iteration`` publish is composed here (scheduler
    # side): the engine stays sink-agnostic, and the wrapper keeps the
    # sink pure — every ``iteration_finish`` forwards to the SQLite
    # sink, then publishes the topic best-effort.
    sink = PublishingSink(sink, card.get("id"))
    progress_store = ProgressStore(goal_db)
    comments_provider = _make_comments_provider(card)
    shell, shell_kind, shell_label = _detect_chat_shell()
    return run_loop(
        goal_text=goal_text,
        workspace=resolve_workspace_directory(card),
        sink=sink,
        settings=_build_loop_settings(),
        cancel_event=cancel_event,
        force_progress_event=force_progress_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        instructions=resolve_loop_instructions(),
        progress_store=progress_store,
        comments_provider=comments_provider,
        session_id=None if card.get("id") is None else str(card["id"]),
        # A feature with a worktree means the loop runs on a feature
        # branch: the system prompt carries the worktree clause
        # (commit locally, never merge or push).
        worktree=resolve_feature_worktree(card) is not None,
    )


def _make_comments_provider(card: dict):
    """Build the loop's comments provider for one card.

    The provider reads the card's comments from the board store and
    keeps only the ones flagged ``send_to_loop`` (the per-comment
    "send to loop" checkbox). The engine calls it at the top of every
    iteration, so comments added mid-run reach the next iteration's
    prompt. The board access lives here (scheduler side) so
    ``ralphman/loop/`` stays board-agnostic — mirroring how the
    progress store is injected.
    """
    card_id = card.get("id")

    def provider() -> list[dict]:
        store = paths.get_board_store()
        return [c for c in store.comments_for_card(card_id)
                if c.get("send_to_loop")]

    return provider


def _detect_chat_shell():
    """Detect the shell the same way the Ralph loop does."""
    from tools.file_tools.run_command import detect_shell
    return detect_shell()
