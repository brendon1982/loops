"""The ``execute_tool`` dispatch factory.

``make_execute_tool()`` builds the ``execute_tool`` function one registry
offers to its model. The full design notes (registration points, board
path plumbing) live in the ``tools/core`` package docstring
(``tools/core/__init__.py``).
"""

from __future__ import annotations

from pathlib import Path

from tools.board_support import get_board_store, resolve_board_path
from tools.chat_rename import chat_rename
from tools.compact import compact, loop_compact
from tools.core.board_dispatch import _BOARD_CORE_DISPATCH
from tools.core.code_dispatch import _code_dispatch
from tools.core.board_dispatch import _FEATURE_DISPATCH
from tools.core.board_dispatch import _board_dispatch_with_limits
from tools.core.outcome import ToolOutcome
from tools.core.registry_names import BOARD_TOOLS
from tools.core.registry_names import FEATURE_TOOLS
from tools.edit_file import DEFAULT_MAX_HUNKS
from tools.edit_file import edit_file
from tools.feature_watch import feature_watch
from tools.goal_watch import goal_watch
from tools.progress_update import progress_update
from tools.propose_goal import propose_goal as _propose_goal
from tools.read_file import read_file
from tools.read_image import DEFAULT_MAX_IMAGE_SIZE
from tools.read_image import read_image
from tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.run_command import run_command
from tools.search_file import search_file
from tools.write_file import DEFAULT_MAX_WRITE_SIZE
from tools.write_file import write_file


def make_execute_tool(tools: list, *, board_tools: bool = False):
    """Build an ``execute_tool`` dispatch function for one tool set.

    ``tools`` is the registry's ``TOOLS`` list. A tool whose spec is not
    in ``tools`` is reported as unknown even though the dispatch branch
    exists, so a tool registered in one registry is never visible in the
    other.

    ``board_tools`` (chat registry only) makes the board tool names
    routable even before their specs are appended to ``TOOLS`` (the specs
    land with the tools themselves); the loop registry passes ``False``
    so board names are always unknown there. Feature tools
    follow the same chat-only contract.
    """
    registered = {spec["function"]["name"] for spec in tools}
    routable = registered | (
        (BOARD_TOOLS | FEATURE_TOOLS) if board_tools else frozenset())

    def execute_tool(
        name: str,
        arguments: dict,
        *,
        workspace: Path,
        shell: list[str],
        shell_kind: str,
        timeout: float,
        max_output: int,
        cancel_check=None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        kill_grace_timeout: float = DEFAULT_KILL_GRACE_TIMEOUT,
        taskkill_timeout: float = DEFAULT_TASKKILL_TIMEOUT,
        run_command_clock=None,
        max_write_size: int = DEFAULT_MAX_WRITE_SIZE,
        max_hunks: int = DEFAULT_MAX_HUNKS,
        read_image_max_size: int = DEFAULT_MAX_IMAGE_SIZE,
        search_skip_dirs: list[str] | None = None,
        search_context_lines: int = None,
        search_max_matches: int = None,
        search_line_max_chars: int = None,
        code_outline_max_entries: int | None = None,
        code_outline_max_file_size: int | None = None,
        code_search_def_max_results: int | None = None,
        code_search_def_max_bytes: int | None = None,
        code_search_node_max_results: int | None = None,
        code_edit_node_max_replacement_lines: int | None = None,
        code_dry_run_default: bool | None = None,
        code_tools_enabled: bool = True,
        code_workspace_languages: list | None = None,
        query_limit: int = None,
        search_limit: int = None,
        board_path: str | None = None,
        progress_read=None,
        progress_write=None,
        progress_max_read=None,
        proposal_context=None,
        chat_id: str | None = None,
        chat_rename_fn=None,
        compact_fn=None,
        loop_compact_fn=None,
        tool_call_id: str | None = None,
    ) -> ToolOutcome:
        """Execute one tool call and return a ToolOutcome.

        ``cancel_check`` (optional) is a zero-argument callable; while a
        ``run_command`` subprocess is in flight it is polled so the caller
        can cancel the turn and kill the process tree.

        The remaining keyword arguments carry the configured tool settings
        (see ``ralphman/loop/settings.py`` / ``ralphman/settings.py``); each
        defaults to the value the tool module used to hard-code, so direct
        callers and tests are unaffected.

        ``run_command_clock`` (optional) is the timing seam forwarded to
        ``run_command`` (default ``None`` keeps ``RealClock``): tests can
        inject a virtual clock so the deadline/elapsed measurement runs
        without real time.

        ``search_skip_dirs`` / ``search_context_lines`` /
        ``search_max_matches`` / ``search_line_max_chars`` (optional) are
        the ``search_file`` settings: the skip-dir list for
        directory recursion, the default context-lines / max-matches
        (the model's per-call arguments still win), and the per-line
        truncation threshold. ``None`` keeps the values the tool module
        hard-codes, so direct callers and tests are unaffected.

        The ``code_*`` keyword arguments carry the code-tool
        settings (``codeOutlineMaxEntries``, ``codeSearchDefMaxResults``,
        ``codeEditNodeMaxReplacements``, ``codeToolsDryRunDefault``, ...)
        into the ``code_*`` tool branches; each defaults to ``None``,
        which keeps the tool module's hard-coded default, so direct
        callers and tests are unaffected. ``None`` is never forwarded as
        a ``default_*`` value (that would override the module default
        with ``None``); the branches substitute the module constant.

        ``board_path`` (optional) is the Kanban board database the board
        tools operate on. It is forwarded to the board tool dispatch
        branches (which arrive with the board tools themselves); ``None``
        means the board tools resolve their default under the workspace.

        ``progress_read`` / ``progress_write`` (optional) are the
        ``ProgressStore`` callables the ``progress_update`` tool
        operates on (the v2 loop engine wires them from its
        ``progress_store``); when either is ``None`` the tool reports an
        error instead of writing. ``progress_max_read`` (optional) caps
        the characters ``progress_update`` mode ``read`` returns per
        call (``max_output``-style); ``None`` keeps the tool module's
        default.

        ``proposal_context`` (optional) is the callable the
        ``propose_goal`` tool (consolidation registry only) uses to
        resolve its ``(feature_id, run_id)`` binding: a zero-argument
        callable returning a ``(feature_id, run_id)`` tuple, wired by
        the coordinator. When ``None`` the tool reports an
        error instead of writing.

        ``chat_id`` / ``chat_rename_fn`` (optional) are the chat context
        the ``chat_rename`` tool (chat registry only) operates on:
        ``chat_id`` is the chat the current turn is running in and
        ``chat_rename_fn`` is the wired callable ``rename(title) ->
        dict`` (built from the engine's store plus the shared rename
        helper). When either is ``None`` the tool reports an
        error instead of renaming.

        ``compact_fn`` (optional) is the wired callable ``compact(summary)
        -> dict`` the ``compact`` tool (goal C1, chat registry only)
        operates on: built per turn from the engine's store, it collects
        every eligible tool-result id (all not yet compacted) and
        records the compaction through goal F1's API. When ``None`` the
        tool reports an error instead of compacting.

        ``loop_compact_fn`` (optional) is the v2 loop's variant of the
        ``compact`` wiring: a callable ``compact(summary) -> dict``
        built per iteration over the iteration's in-memory message list
        (keep-recent collapse). When it is set it takes precedence over
        the chat's ``chat_id``/``compact_fn`` path; the loop engine only
        ever sees the in-memory variant, the chat only the store one.
        """
        if name not in routable:
            return ToolOutcome(
                result=f"error: unknown tool {name!r}",
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command="",
                metadata={"tool": name},
            )

        if name == "run_command":
            command = str(arguments.get("command", ""))
            result, exit_code, elapsed, timed_out = run_command(
                command, workspace, shell, shell_kind, timeout, max_output,
                cancel_check=cancel_check,
                poll_interval=poll_interval,
                kill_grace_timeout=kill_grace_timeout,
                taskkill_timeout=taskkill_timeout,
                clock=run_command_clock,
            )
            return ToolOutcome(
                result=result,
                exit_code=exit_code,
                duration_s=elapsed,
                timed_out=timed_out,
                command=command,
                metadata={"tool": name, "command": command},
            )

        if name == "read_file":
            path = str(arguments.get("path", ""))
            result = read_file(
                path,
                workspace,
                start_line=arguments.get("start_line"),
                end_line=arguments.get("end_line"),
                max_bytes=arguments.get("max_bytes"),
                default_max_bytes=max_output,
            )
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"read_file {path}",
                metadata={"tool": name, "path": path},
            )

        if name == "read_image":
            path = str(arguments.get("path", ""))
            result, images = read_image(
                path, workspace, max_image_size=read_image_max_size)
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"read_image {path}",
                metadata={"tool": name, "path": path},
                images=images,
            )

        if name == "search_file":
            pattern = str(arguments.get("pattern", ""))
            path = str(arguments.get("path") or "")
            result = search_file(
                pattern,
                workspace,
                path=path or None,
                context_lines=arguments.get("context_lines"),
                max_matches=arguments.get("max_matches"),
                regex=bool(arguments.get("regex", False)),
                default_max_bytes=max_output,
                default_context_lines=search_context_lines,
                default_max_matches=search_max_matches,
                skip_dirs=search_skip_dirs,
                line_max_chars=search_line_max_chars,
            )
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"search_file {pattern}",
                metadata={"tool": name, "pattern": pattern, "path": path},
            )

        code_outcome = _code_dispatch(
            name,
            arguments,
            workspace=workspace,
            code_outline_max_entries=code_outline_max_entries,
            code_outline_max_file_size=code_outline_max_file_size,
            code_search_def_max_results=code_search_def_max_results,
            code_search_def_max_bytes=code_search_def_max_bytes,
            code_search_node_max_results=code_search_node_max_results,
            code_edit_node_max_replacement_lines=(
                code_edit_node_max_replacement_lines),
            code_dry_run_default=code_dry_run_default,
            code_tools_enabled=code_tools_enabled,
            code_workspace_languages=code_workspace_languages,
        )
        if code_outcome is not None:
            return code_outcome

        if name == "write_file":
            path = str(arguments.get("path", ""))
            content = str(arguments.get("content", ""))
            mode = str(arguments.get("mode", "create"))
            result = write_file(path, content, workspace, mode=mode,
                                max_write_size=max_write_size)
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"write_file {path} (mode={mode})",
                metadata={"tool": name, "path": path, "mode": mode},
            )

        if name == "edit_file":
            path = str(arguments.get("path", ""))
            edits = arguments.get("edits") or []
            result = edit_file(path, edits, workspace, max_hunks=max_hunks)
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"edit_file {path} ({len(edits)} hunk(s))",
                metadata={"tool": name, "path": path, "hunks": len(edits)},
            )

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

        # Implemented board tools dispatch through the table above; the
        # resolved board path is what each branch forwards to its tool
        # function. A missing/broken store degrades to an error string.
        # ``goal_watch`` / ``feature_watch`` register a watch
        # subscription and return immediately (goals 28/31), so their
        # branches forward the caller's ``chat_id`` (the chat the
        # notification will be delivered to).
        if name in ("goal_watch", "feature_watch"):
            resolved_board_path = resolve_board_path(board_path, workspace)
            store = get_board_store(resolved_board_path, workspace)
            if isinstance(store, str):
                return ToolOutcome(
                    result=store,
                    exit_code=None,
                    duration_s=0.0,
                    timed_out=False,
                    command=f"{name} board={resolved_board_path}",
                    metadata={"tool": name,
                              "board_path": resolved_board_path},
                )
            try:
                if name == "goal_watch":
                    result = goal_watch(
                        store, goal_id=arguments.get("goal_id", ""),
                        until=arguments.get("until"),
                        chat_id=chat_id,
                        tool_call_id=tool_call_id,
                    )
                else:
                    result = feature_watch(
                        store, feature_id=arguments.get("feature_id", ""),
                        until=arguments.get("until"),
                        chat_id=chat_id,
                        tool_call_id=tool_call_id,
                    )
            except Exception as exc:  # noqa: BLE001 — never escape a tool
                result = f"error: {type(exc).__name__}: {exc}"
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"{name} board={resolved_board_path}",
                metadata={"tool": name, "board_path": resolved_board_path},
            )

        if name in _BOARD_CORE_DISPATCH or name in _FEATURE_DISPATCH:
            resolved_board_path = resolve_board_path(board_path, workspace)
            store = get_board_store(resolved_board_path, workspace)
            if isinstance(store, str):
                return ToolOutcome(
                    result=store,
                    exit_code=None,
                    duration_s=0.0,
                    timed_out=False,
                    command=f"{name} board={resolved_board_path}",
                    metadata={"tool": name,
                              "board_path": resolved_board_path},
                )
            try:
                if name in _FEATURE_DISPATCH:
                    result = _FEATURE_DISPATCH[name](store, arguments)
                else:
                    dispatch = _board_dispatch_with_limits(
                        name, query_limit, search_limit)
                    result = dispatch(store, arguments)
            except Exception as exc:  # noqa: BLE001 — never escape a tool
                result = f"error: {type(exc).__name__}: {exc}"
            return ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"{name} board={resolved_board_path}",
                metadata={"tool": name, "board_path": resolved_board_path},
            )

        # Remaining board tools dispatch here once they land.
        if name in BOARD_TOOLS:
            resolved_board_path = resolve_board_path(board_path, workspace)
            return ToolOutcome(
                result=f"error: board tool {name!r} is not implemented yet",
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"{name} board={resolved_board_path}",
                metadata={"tool": name, "board_path": resolved_board_path},
            )

        return ToolOutcome(
            result=f"error: unknown tool {name!r}",
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command="",
            metadata={"tool": name},
        )

    return execute_tool
