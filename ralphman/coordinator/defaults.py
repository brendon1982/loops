#!/usr/bin/env python3
"""Default providers for the coordinator's injectable seams.

The production defaults the :class:`~ralphman.coordinator.core.Coordinator`
falls back to when the wiring layer (or a test) does not inject its own:
the agent runner, the workspace root, the settings provider, the review
pipeline resolution, the round cap, the loop ``Settings`` builder, and
the tool registries.
"""

from __future__ import annotations

import os

try:
    from ralphman.agent.runner import run_agent
except ImportError:  # running with ralphman/ itself on sys.path (server)
    from agent.runner import run_agent


def _default_agent_runner(goal_text, instructions, sink, settings,
                          cancel_event, *, model=None, max_iterations=None,
                          max_steps=None, progress_steps=None, registry=None,
                          proposal_context=None, workspace=None,
                          progress_store=None, progress_round=None,
                          session_id=None):
    """The production agent runner: :func:`ralphman.agent.runner.run_agent`."""
    return run_agent(
        goal_text, instructions, sink, settings, cancel_event,
        workspace=workspace if workspace is not None else _default_workspace(),
        model=model, max_iterations=max_iterations, max_steps=max_steps,
        progress_steps=progress_steps,
        registry=registry, proposal_context=proposal_context,
        progress_store=progress_store, progress_round=progress_round,
        session_id=session_id)


def _default_workspace():
    try:
        import paths
        return paths.ROOT_DIR
    except Exception:  # noqa: BLE001 - the cwd is the fallback
        return os.getcwd()


def _default_data_dir():
    """The server's data directory (where the review-progress DBs live)."""
    try:
        import paths
        return paths.DATA_DIR
    except Exception:  # noqa: BLE001 - the cwd is the fallback
        return os.getcwd()


def _default_settings() -> dict:
    """The production settings provider: the server's settings store."""
    try:
        import chat_api
        return chat_api.get_settings()
    except Exception:  # noqa: BLE001 - defaults keep the run alive
        return {}


def _resolve_pipeline(settings: dict, feature) -> list:
    """Resolve the review pipeline through the settings layer."""
    try:
        from ralphman.settings import resolve_review_pipeline
        return resolve_review_pipeline(settings, feature=feature)
    except Exception:  # noqa: BLE001 - an empty pipeline is legal
        return []


def _max_pipeline_rounds(settings: dict) -> int:
    try:
        return max(1, int(settings.get("maxPipelineRounds", 5)))
    except (TypeError, ValueError):
        return 5


def _build_loop_settings(settings: dict):
    """Build a loop ``Settings`` for agent runs from the settings dict.

    Mirrors ``scheduler_service._build_loop_settings`` (the same knobs,
    the same API-key convention) so pipeline runs share the server's
    configured caps and timeouts.
    """
    from ralphman.loop.settings import Settings

    try:
        import paths
        board_path = paths.BOARD_DB_FILE
        root = paths.ROOT_DIR
    except Exception:  # noqa: BLE001 - the defaults are fine
        board_path = None
        root = None
    return Settings(
        base_url=settings.get("baseUrl", "http://localhost:8080/v1"),
        api_key=(os.environ.get("RALPH_API_KEY")
                 or os.environ.get("OPENAI_API_KEY", "")),
        model=settings.get("model", ""),
        provider=settings.get("provider", "openai-compatible"),
        max_iterations=int(settings.get("maxIterations", 10)),
        max_steps=int(settings.get("maxSteps", 25)),
        command_timeout=float(settings.get("commandTimeout", 120.0)),
        max_output=int(settings.get("maxOutput", 8000)),
        max_tokens=int(settings.get("maxTokens", 16384)),
        context_window=int(settings.get("contextWindow", 128000)),
        compact_at_percent=int(settings.get("compactAtPercent", 80)),
        poll_interval=float(settings.get("pollInterval", 0.25)),
        kill_grace_timeout=float(settings.get("killGraceTimeout", 5.0)),
        taskkill_timeout=float(settings.get("taskkillTimeout", 10.0)),
        max_write_size=int(settings.get("maxWriteSize", 1_000_000)),
        max_edit_hunks=int(settings.get("maxEditHunks", 50)),
        read_image_max_size=int(
            settings.get("readImageMaxSizeMB", 10)) * 1024 * 1024,
        search_skip_dirs=list(settings.get(
            "searchSkipDirs", [".git", "__pycache__", "node_modules", ".ralph"])),
        search_context_lines=int(settings.get("searchContextLines", 5)),
        search_max_matches=int(settings.get("searchMaxMatches", 20)),
        search_line_max_chars=int(settings.get("searchLineMaxChars", 500)),
        code_tools_enabled=bool(settings.get("codeToolsEnabled", True)),
        code_tools_max_file_size=int(
            settings.get("codeToolsMaxFileSize", 1_000_000)),
        code_outline_max_entries=int(
            settings.get("codeOutlineMaxEntries", 50)),
        code_search_def_max_results=int(
            settings.get("codeSearchDefMaxResults", 20)),
        code_search_def_max_bytes=int(
            settings.get("codeSearchDefMaxBytes", 102_400)),
        code_search_node_max_results=int(
            settings.get("codeSearchNodeMaxResults", 20)),
        code_tools_dry_run_default=bool(
            settings.get("codeToolsDryRunDefault", False)),
        code_edit_node_max_replacements=int(
            settings.get("codeEditNodeMaxReplacements", 50)),
        code_workspace_languages=settings.get(
            "codeToolsWorkspaceLanguages"),
        progress_limit=int(settings.get("progressPromptLimit", 20000)),
        prompt_files=list(settings.get("promptFiles", ["AGENTS.md"])),
        prompt_file_limit=int(settings.get("promptFileLimit", 8000)),
        project_guidance_hint=settings.get(
            "projectGuidanceHint",
            "The following files contain project conventions. Follow them "
            "when writing or editing code."),
        interval=float(settings.get("interval", 1)),
        board_path=board_path,
    )


def _review_registry():
    from tools import review_registry
    return review_registry


def _consolidation_registry():
    from tools import consolidation_registry
    return consolidation_registry