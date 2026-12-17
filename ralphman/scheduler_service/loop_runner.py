"""Loop settings builder and the production card-loop runner.

Extracted from the ``scheduler_service`` module (file-size split): the
loop instruction resolver, the settings builder, the card-loop runner,
and the shell detection helper. Path/store access goes through
``paths``.
"""

from __future__ import annotations

import os
import threading
from typing import TYPE_CHECKING

import paths


def resolve_loop_instructions(board_path: str = None) -> str:
    """Resolve the loop's instruction text: workspace DB -> settings -> default.

    The single resolution point for the loop prompt, so a later
    workspace-settings layer can slot in as
    ``workspace value ?? global value ?? default`` without touching the
    engine:

    1. the board database's ``loop_config`` row (the workspace layer);
    2. the global ``loopPrompt`` setting;
    3. ``shared.prompts.DEFAULT_PROMPT`` (the engine default).

    A missing/unreadable database or row simply falls through to the next
    layer; the resolution must never fail the loop.
    """
    from shared.prompts import DEFAULT_PROMPT

    if board_path is None:
        try:
            import paths
            board_path = paths.BOARD_DB_FILE
        except Exception:  # noqa: BLE001 - fall through to the defaults
            board_path = None
    if board_path:
        try:
            from tools import sqlite_conn
            with sqlite_conn.connection(board_path, mode="reader") as conn:
                row = conn.execute(
                    "SELECT prompt FROM loop_config WHERE id = 1"
                ).fetchone()
            if row and str(row[0] or "").strip():
                return str(row[0])
        except Exception:  # noqa: BLE001 - the DB layer is optional
            pass
    try:
        import chat_api
        prompt = str(chat_api.get_settings().get("loopPrompt") or "").strip()
        if prompt:
            return prompt
    except Exception:  # noqa: BLE001 - the settings layer is optional
        pass
    return DEFAULT_PROMPT


if TYPE_CHECKING:  # pragma: no cover - import for type checkers only
    from ralphman.loop import settings as _loop_settings


def _build_loop_settings() -> _loop_settings.Settings:
    """Build a ralphman.loop Settings from the current settings store.

    The API key follows the same convention as ``ralph/main.py``:
    ``RALPH_API_KEY`` or ``OPENAI_API_KEY`` from the environment.
    """
    from ralphman.loop.settings import Settings

    import chat_api
    data = chat_api.get_settings()
    return Settings(
        base_url=data["baseUrl"],
        api_key=(os.environ.get("RALPH_API_KEY")
                 or os.environ.get("OPENAI_API_KEY", "")),
        model=data["model"],
        provider=data.get("provider", "openai-compatible"),
        max_iterations=data["maxIterations"],
        max_steps=data["maxSteps"],
        progress_steps=data["progressSteps"],
        command_timeout=float(data["commandTimeout"]),
        max_output=int(data["maxOutput"]),
        max_tokens=int(data["maxTokens"]),
        context_window=int(data["contextWindow"]),
        compact_at_percent=int(data["compactAtPercent"]),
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
        code_tools_enabled=bool(data["codeToolsEnabled"]),
        code_tools_max_file_size=int(data["codeToolsMaxFileSize"]),
        code_outline_max_entries=int(data["codeOutlineMaxEntries"]),
        code_search_def_max_results=int(data["codeSearchDefMaxResults"]),
        code_search_def_max_bytes=int(data["codeSearchDefMaxBytes"]),
        code_search_node_max_results=int(data["codeSearchNodeMaxResults"]),
        code_tools_dry_run_default=bool(data["codeToolsDryRunDefault"]),
        code_edit_node_max_replacements=int(
            data["codeEditNodeMaxReplacements"]),
        code_workspace_languages=data.get("codeToolsWorkspaceLanguages"),
        progress_limit=int(data["progressPromptLimit"]),
        prompt_files=list(data["promptFiles"]),
        prompt_file_limit=int(data["promptFileLimit"]),
        project_guidance_hint=data["projectGuidanceHint"],
        interval=float(data["interval"]),
        board_path=paths.BOARD_DB_FILE,
    )


def _run_card_loop(card: dict, cancel_event: threading.Event):
    """Production loop runner: run the v2 loop engine for one card.

    Called by the scheduler on its worker thread. The card's goal text
    comes from its goal database; events go to the goal database via
    :class:`ralphman.loop.sinks.SqliteEventSink`. Returns a
    :class:`ralphman.loop.engine.LoopResult`.
    """
    from ralphman.loop.engine import run_loop
    from ralphman.loop.progress_store import ProgressStore
    from ralphman.loop.sinks import SqliteEventSink
    from tools import sqlite_conn

    goal_db = card.get("goal_db")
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
    progress_store = ProgressStore(goal_db)
    comments_provider = _make_comments_provider(card)
    shell, shell_kind, shell_label = _detect_chat_shell()
    return run_loop(
        goal_text=goal_text,
        workspace=paths.ROOT_DIR,
        sink=sink,
        settings=_build_loop_settings(),
        cancel_event=cancel_event,
        shell=shell,
        shell_kind=shell_kind,
        shell_label=shell_label,
        instructions=resolve_loop_instructions(paths.BOARD_DB_FILE),
        progress_store=progress_store,
        comments_provider=comments_provider,
        session_id=None if card.get("id") is None else str(card["id"]),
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
    from tools.run_command import detect_shell
    return detect_shell()
