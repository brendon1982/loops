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

from tools.board_support import get_board_store, resolve_board_path
from tools.browser_tools import BROWSER_TOOLS, _browser_outcome
from tools.chat_rename import chat_rename
from tools.compact import compact, loop_compact
from tools.core.outcome import ToolOutcome
from tools.progress_update import progress_update
from tools.propose_goal import propose_goal as _propose_goal


def _host_dispatch(
    name: str,
    arguments: dict,
    *,
    workspace: Path,
    board_path: str | None,
    progress_read=None,
    progress_write=None,
    progress_max_read=None,
    max_write_size=None,
    max_hunks=None,
    proposal_context=None,
    chat_id: str | None = None,
    chat_rename_fn=None,
    compact_fn=None,
    loop_compact_fn=None,
    session_id: str | None = None,
) -> ToolOutcome | None:
    """Dispatch one host-context tool call; ``None`` for other names.

    ``progress_read`` / ``progress_write`` (optional) are the
    ``ProgressStore`` callables the ``progress_update`` tool operates
    on (the v2 loop engine wires them from its ``progress_store``);
    when either is ``None`` the tool reports an error instead of
    writing. ``progress_max_read`` (optional) caps the characters
    ``progress_update`` mode ``read`` returns per call.

    ``proposal_context`` (optional) is the callable the
    ``propose_goal`` tool (consolidation registry only) uses to
    resolve its ``(feature_id, run_id)`` binding; ``None`` reports an
    error instead of writing.

    ``chat_id`` / ``chat_rename_fn`` (optional) are the chat context
    the ``chat_rename`` tool operates on; when either is ``None`` the
    tool reports an error instead of renaming.

    ``compact_fn`` / ``loop_compact_fn`` (optional) are the wired
    ``compact(summary) -> dict`` variants; the loop variant takes
    precedence over the chat's when set.

    ``session_id`` is the host-mapped browser lease identity (see
    the identity contract in ``docs/browser-automation.md``). When
    both ``session_id`` and ``chat_id`` are ``None`` the browser
    branch reports an error — ownership is structural.
    """
    if name in BROWSER_TOOLS:
        return _browser_outcome(name, arguments, session_id or chat_id)

    if name == "propose_goal":
        # The consolidation agent's only write path. The
        # coordinator binds the (feature_id, run_id) context through
        # ``proposal_context``; the agent's model never supplies it.
        if proposal_context is None:
            result = ("error: propose_goal is not bound to a "
                      "feature/run in this context")
        else:
            try:
                feature_id, run_id = proposal_context()
            except Exception as exc:  # noqa: BLE001 - never escape
                feature_id = run_id = None
                result = f"error: {type(exc).__name__}: {exc}"
            else:
                resolved_board_path = resolve_board_path(
                    board_path, workspace)
                store = get_board_store(resolved_board_path, workspace)
                if isinstance(store, str):
                    result = store
                else:
                    result = _propose_goal(
                        store, arguments,
                        feature_id=feature_id, run_id=run_id)
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command="propose_goal",
            metadata={"tool": name},
        )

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
                    **({"max_read_size": progress_max_read}
                       if progress_max_read is not None else {}),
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

    if name == "compact":
        try:
            if loop_compact_fn is not None:
                result = loop_compact(loop_compact_fn, arguments)
            else:
                result = compact(chat_id, compact_fn, arguments)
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
