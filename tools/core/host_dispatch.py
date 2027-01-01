"""The host-context tool dispatch branches.

These branches depend on wiring the host engines supply per run
(progress store, board store, chat identity, compact variants) or on
the tool layer's session identity. Each branch returns a
``ToolOutcome`` for its names and ``None`` for every other name, so
``tools/core/dispatch.py`` can keep the file-size discipline while the
branches stay exactly as they were.
"""

from __future__ import annotations

from pathlib import Path

from tools.support.browser_tools import BROWSER_TOOLS, _browser_outcome
from tools.chat_support.chat_rename import chat_rename
from tools.chat_support.chat_scope import TOOL_NAME as SCOPE_TOOL_NAME, set_workspace_scope
from tools.chat_support.compact import compact, loop_compact
from tools.core.outcome import ToolOutcome
from tools.feature_board.progress_update import (DEFAULT_MAX_READ_SIZE,
                                                 progress_update)
from tools.file_tools.read_skill import TOOL_NAME as READ_SKILL_TOOL_NAME, read_skill_tool


def _host_dispatch(
    name: str,
    arguments: dict,
    *,
    workspace: Path,
    board_path: str | None,
    progress_read=None,
    progress_write=None,
    max_write_size=None,
    max_hunks=None,
    max_read_size=None,
    chat_id: str | None = None,
    chat_rename_fn=None,
    workspace_scope_fn=None,
    read_skill_fn=None,
    compact_fn=None,
    loop_compact_fn=None,
    compact_summary_max_chars: int | None = None,
    session_id: str | None = None,
) -> ToolOutcome | None:
    """Dispatch one host-context tool call; ``None`` for other names.

    ``progress_read`` / ``progress_write`` (optional) are the
    ``ProgressStore`` callables the ``progress_update`` tool operates
    on (the v2 loop engine wires them from its ``progress_store``);
    when either is ``None`` the tool reports an error instead of
    writing. The mode-``read`` character ceiling arrives as
    ``max_read_size``: the engine resolves the effective budget
    (``toolPolicy.progressRead.chars``, falling back to the cross-tool
    ceiling — see
    ``tools/core/tool_policy.py::resolve_effective_progress_read``)
    and feeds it here; the chain's ceiling carries the SAME number as
    the tool's override so a within-budget result passes through
    untouched. ``None`` keeps the tool module's default.

    ``chat_id`` / ``chat_rename_fn`` (optional) are the chat context
    the ``chat_rename`` tool operates on; when either is ``None`` the
    tool reports an error instead of renaming. ``workspace_scope_fn``
    (optional) is the wired ``set_scope(scoped_root) -> dict`` callable
    the ``set_workspace_scope`` tool operates on; when it is ``None``
    the tool reports an error instead of writing. ``read_skill_fn``
    (optional) is the engine-wired ``read_skill(name) -> str``
    callable for the ``read_skill`` tool; when it is ``None`` the
    branch falls back to the shared resolver against the turn's
    workspace.

    ``compact_fn`` / ``loop_compact_fn`` (optional) are the wired
    ``compact(summary) -> dict`` variants; the loop variant takes
    precedence over the chat's when set. ``compact_summary_max_chars``
    is the compact tool's INPUT-VALIDATION cap (``_validate_summary``
    rejects an over-long summary): a cap on the argument the model
    supplies, not a post-render ceiling — the policy chain's
    ``resultCeiling`` member truncates the compact tool's RESULT text
    under ``resultCeiling.tools.compact`` (the two surfaces are
    distinct; see docs/tool-policy.md).

    ``session_id`` is the host-mapped browser lease identity (see
    the identity contract in ``docs/browser-automation.md``). When
    both ``session_id`` and ``chat_id`` are ``None`` the browser
    branch reports an error — ownership is structural.
    """
    if name in BROWSER_TOOLS:
        return _browser_outcome(name, arguments, session_id or chat_id)

    if name == "progress_update":
        mode = str(arguments.get("mode") or "append")
        if progress_read is None or progress_write is None:
            result = ("error: progress_update is not available in "
                      "this run (no progress store wired)")
        else:
            try:
                result = progress_update(
                    arguments, progress_read, progress_write,
                    max_write_size=max_write_size, max_hunks=max_hunks,
                    max_read_size=(max_read_size if max_read_size is not None
                                  else DEFAULT_MAX_READ_SIZE),
                )
            except Exception as exc:  # noqa: BLE001 - never escape a tool
                result = f"error: {type(exc).__name__}: {exc}"
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"progress_update (mode={mode})",
            metadata={"tool": name, "mode": mode},
        )

    if name == "chat_rename":
        try:
            result = chat_rename(chat_id, chat_rename_fn, arguments)
        except Exception as exc:  # noqa: BLE001 - never escape a tool
            result = f"error: {type(exc).__name__}: {exc}"
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command="chat_rename",
            metadata={"tool": name},
        )

    if name == SCOPE_TOOL_NAME:
        try:
            result = set_workspace_scope(chat_id, workspace_scope_fn,
                                         arguments)
        except Exception as exc:  # noqa: BLE001 - never escape a tool
            result = f"error: {type(exc).__name__}: {exc}"
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=SCOPE_TOOL_NAME,
            metadata={"tool": name},
        )

    if name == READ_SKILL_TOOL_NAME:
        # Skills resolve server-side: the built-in root ships with the
        # package, workspace skills resolve against the turn's
        # effective workspace root (the chat's scope when set) — the
        # same root the file tools use.
        try:
            if read_skill_fn is not None:
                result = read_skill_fn(str(arguments.get("name") or ""))
            else:
                result = read_skill_tool(arguments, workspace=workspace)
        except Exception as exc:  # noqa: BLE001 - never escape a tool
            result = f"error: {type(exc).__name__}: {exc}"
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=READ_SKILL_TOOL_NAME,
            metadata={"tool": name},
        )

    if name == "compact":
        try:
            if loop_compact_fn is not None:
                result = loop_compact(loop_compact_fn, arguments,
                                      max_chars=compact_summary_max_chars)
            else:
                result = compact(chat_id, compact_fn, arguments,
                                 max_chars=compact_summary_max_chars)
        except Exception as exc:  # noqa: BLE001 - never escape a tool
            result = f"error: {type(exc).__name__}: {exc}"
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command="compact",
            metadata={"tool": name},
        )

    return None
