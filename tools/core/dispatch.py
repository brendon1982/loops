"""The ``execute_tool`` dispatch factory.

``make_execute_tool()`` builds the ``execute_tool`` function one registry
offers to its model. The full design notes (registration points, board
path plumbing) live in the ``tools/core`` package docstring
(``tools/core/__init__.py``).
"""

from __future__ import annotations

import logging
from pathlib import Path

# The chat store is NEVER imported here: this module must not bind
# ``ralphman.paths`` at import time (its unconfigured defaults point at
# the real data dir). The store is injected per call through the
# ``chat_store`` kwarg instead — the chat engine passes the turn's own
# store; a ``subagent`` call without one degrades to an error string.
from ralphman.events_log import get_default_log

from tools.feature_board.board_support import get_board_store, resolve_board_path
from tools.core.host_dispatch import _host_dispatch
from tools.core.board_dispatch import _BOARD_CORE_DISPATCH
from tools.core.code_dispatch import _code_dispatch
from tools.core.board_dispatch import _FEATURE_DISPATCH
from tools.core.board_dispatch import _board_dispatch_with_limits
from tools.core.outcome import ToolOutcome
from tools.core.tool_policy import PolicyContext
from tools.core.registry_names import BOARD_TOOLS
from tools.core.registry_names import FEATURE_TOOLS
from tools.core.registry_names import SUBAGENT_TOOLS
from tools.file_tools.edit_file import DEFAULT_MAX_HUNKS
from tools.file_tools.edit_file import edit_file
from tools.feature_board.feature_watch import feature_watch
from tools.feature_board.goal_watch import goal_watch
from tools.file_tools.read_file import DEFAULT_MAX_BYTES
from tools.file_tools.read_file import read_file
from tools.file_tools.read_image import DEFAULT_MAX_IMAGE_SIZE
from tools.file_tools.read_image import read_image
from tools.file_tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.file_tools.run_command import run_command
from tools.file_tools.search_file import search_file
from tools.subagent.report import subagent_report
from tools.subagent.spawn import spawn_subagent
from tools.subagent.transcript import subagent_transcript
from tools.file_tools.write_file import DEFAULT_MAX_WRITE_SIZE
from tools.file_tools.write_file import write_file

logger = logging.getLogger("ralphman.tools.dispatch")


def _is_chat_registry(tools) -> bool:
    """Whether the spec list carries a chat-registry-only name.

    The spawn tool (``SUBAGENT_TOOLS``) requires a chat context (the
    turn's store, chat id, call id) that no other registry offers, so
    it must be routable in the chat registry alone. The chat registry's
    spec set is the only one carrying the ``subagent`` name.
    """
    names = {spec["function"]["name"] for spec in tools}
    return bool(names & SUBAGENT_TOOLS)


def make_execute_tool(tools: list, *, board_tools: bool = False,
                      policy_chain=None):
    """Build an ``execute_tool`` dispatch function for one tool set.

    ``tools`` is the registry's ``TOOLS`` list. A tool whose spec is not
    in ``tools`` is reported as unknown even though the dispatch branch
    exists, so a tool registered in one registry is never visible in the
    other.

    ``policy_chain`` is the optional tool-policy chain
    (:class:`tools.core.tool_policy.ToolPolicyChain`) built from the
    resolved settings: every ``ToolOutcome`` this closure returns is
    run through it before the caller sees it (the cross-tool result
    ceiling lives there). ``None`` keeps the uncapped behavior.

    ``board_tools`` (chat registry only) makes the board tool names
    routable even before their specs are appended to ``TOOLS``; the
    loop registry passes ``False`` so board names are always unknown
    there. Feature tools follow the same chat-only contract. The
    parent-facing spawn tool (``SUBAGENT_TOOLS``) joins the routable
    set only when the spec list carries a chat-registry-only name (see
    :func:`_is_chat_registry`).
    """
    default_chain = policy_chain
    registered = {spec["function"]["name"] for spec in tools}
    routable = registered | (
        (BOARD_TOOLS | FEATURE_TOOLS
         | (SUBAGENT_TOOLS if _is_chat_registry(tools) else frozenset()))
        if board_tools else frozenset())

    def execute_tool(
        name: str,
        arguments: dict,
        *,
        policy_chain=None,
        workspace: Path,
        shell: list[str],
        shell_kind: str,
        timeout: float,
        max_output: int = DEFAULT_MAX_BYTES,
        cancel_check=None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        kill_grace_timeout: float = DEFAULT_KILL_GRACE_TIMEOUT,
        taskkill_timeout: float = DEFAULT_TASKKILL_TIMEOUT,
        run_command_clock=None,
        max_write_size: int = DEFAULT_MAX_WRITE_SIZE,
        max_hunks: int = DEFAULT_MAX_HUNKS,
        max_read_size: int | None = None,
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
        code_workspace_languages: list | None = None,
        query_limit: int = None,
        search_limit: int = None,
        board_path: str | None = None,
        progress_read=None,
        progress_write=None,
        chat_id: str | None = None,
        session_id: str | None = None,
        chat_rename_fn=None,
        workspace_scope_fn=None,
        read_skill_fn=None,
        compact_fn=None,
        loop_compact_fn=None,
        compact_summary_max_chars: int = None,
        tool_call_id: str | None = None,
        chat_store=None,
    ) -> ToolOutcome:
        """Execute one tool call and return a ToolOutcome.

        The remaining keyword arguments carry the configured tool
        settings (see ``ralphman/loop/settings.py`` /
        ``ralphman/settings.py``); each defaults to the value the tool
        module used to hard-code. Per-knob detail lives with the branch
        that consumes it. ``max_output`` is the byte budget behind
        ``read_file``/``search_file``'s ``default_max_bytes``: an
        internal read/search budget, not a result cap (result
        truncation is purely the policy chain's job, never a tool's).
        """
        # The policy chain runs over EVERY outcome this closure
        # returns — one wrapper, not per-branch calls: the result
        # caps are post-render, tool-agnostic properties of the
        # outcome, so a branch must never decide whether its result
        # is policy-relevant. The per-call ``policy_chain`` kwarg wins
        # over the chain baked into the factory.
        active_chain = (policy_chain if policy_chain is not None
                        else default_chain)
        policy_ctx = PolicyContext()

        def _finish(outcome):
            return (active_chain.run(outcome, name, policy_ctx)
                    if active_chain is not None else outcome)

        if name not in routable:
            return _finish(ToolOutcome(
                result=f"error: unknown tool {name!r}",
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command="",
                metadata={"tool": name},
            ))

        if name == "run_command":
            # ``run_command`` returns its FULL output; the truncation is
            # purely a policy concern — the chain's result ceiling cuts
            # the rendered result at this choke point.
            command = str(arguments.get("command", ""))
            result, exit_code, elapsed, timed_out = run_command(
                command, workspace, shell, shell_kind, timeout,
                cancel_check=cancel_check,
                poll_interval=poll_interval,
                kill_grace_timeout=kill_grace_timeout,
                taskkill_timeout=taskkill_timeout,
                clock=run_command_clock,
            )
            return _finish(ToolOutcome(
                result=result,
                exit_code=exit_code,
                duration_s=elapsed,
                timed_out=timed_out,
                command=command,
                metadata={"tool": name, "command": command},
            ))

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
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"read_file {path}",
                metadata={"tool": name, "path": path},
            ))

        if name == "read_image":
            path = str(arguments.get("path", ""))
            result, images = read_image(
                path, workspace, max_image_size=read_image_max_size)
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"read_image {path}",
                metadata={"tool": name, "path": path},
                images=images,
            ))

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
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"search_file {pattern}",
                metadata={"tool": name, "pattern": pattern, "path": path},
            ))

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
            code_workspace_languages=code_workspace_languages,
        )
        if code_outcome is not None:
            return _finish(code_outcome)

        if name == "write_file":
            path = str(arguments.get("path", ""))
            content = str(arguments.get("content", ""))
            mode = str(arguments.get("mode", "create"))
            result = write_file(path, content, workspace, mode=mode,
                                max_write_size=max_write_size)
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"write_file {path} (mode={mode})",
                metadata={"tool": name, "path": path, "mode": mode},
            ))

        if name == "edit_file":
            path = str(arguments.get("path", ""))
            edits = arguments.get("edits") or []
            result = edit_file(path, edits, workspace, max_hunks=max_hunks)
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"edit_file {path} ({len(edits)} hunk(s))",
                metadata={"tool": name, "path": path, "hunks": len(edits)},
            ))


        # The subagent pair is registered in the subagent registry
        # only; a call from any other registry is already reported as
        # unknown by the routable gate above.
        if name == "subagent_report":
            try:
                result = subagent_report(arguments)
            except Exception as exc:  # noqa: BLE001 - never escape a tool
                result = f"error: {type(exc).__name__}: {exc}"
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command="subagent_report",
                metadata={"tool": name, "status": arguments.get("status")},
            ))

        if name == "subagent_transcript":
            run_id = str(arguments.get("run_id", ""))
            try:
                result = subagent_transcript(
                    run_id,
                    role=arguments.get("role"),
                    tool_name=arguments.get("tool_name"),
                    after=arguments.get("after"),
                    limit=arguments.get("limit"),
                    tail=arguments.get("tail"),
                )
            except Exception as exc:  # noqa: BLE001 - never escape a tool
                result = f"error: {type(exc).__name__}: {exc}"
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"subagent_transcript {run_id}",
                metadata={"tool": name, "run_id": run_id},
            ))

        host_outcome = _host_dispatch(
            name, arguments, workspace=workspace,
            board_path=board_path,
            progress_read=progress_read, progress_write=progress_write,
            max_write_size=max_write_size, max_hunks=max_hunks,
            max_read_size=max_read_size,
            chat_id=chat_id, chat_rename_fn=chat_rename_fn,
            workspace_scope_fn=workspace_scope_fn,
            read_skill_fn=read_skill_fn,
            compact_fn=compact_fn, loop_compact_fn=loop_compact_fn,
            compact_summary_max_chars=compact_summary_max_chars,
            session_id=session_id)
        if host_outcome is not None:
            return _finish(host_outcome)

        # Implemented board tools dispatch through the table above; the
        # resolved board path is what each branch forwards to its tool
        # function. A missing/broken store degrades to an error string.
        # ``goal_watch`` / ``feature_watch`` register a watch
        # subscription and return immediately, so their branches
        # forward the caller's ``chat_id`` (the chat the notification
        # will be delivered to). ``goal_create`` / ``feature_create``
        # accept the same ``chat_id`` keyword so the store can stamp it
        # onto the durable creation event.
        if name in ("goal_watch", "feature_watch"):
            resolved_board_path = resolve_board_path(board_path, workspace)
            store = get_board_store(resolved_board_path, workspace)
            if isinstance(store, str):
                return _finish(ToolOutcome(
                    result=store,
                    exit_code=None,
                    duration_s=0.0,
                    timed_out=False,
                    command=f"{name} board={resolved_board_path}",
                    metadata={"tool": name,
                              "board_path": resolved_board_path},
                ))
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
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"{name} board={resolved_board_path}",
                metadata={"tool": name, "board_path": resolved_board_path},
            ))

        if name in _BOARD_CORE_DISPATCH or name in _FEATURE_DISPATCH:
            resolved_board_path = resolve_board_path(board_path, workspace)
            store = get_board_store(resolved_board_path, workspace)
            if isinstance(store, str):
                return _finish(ToolOutcome(
                    result=store,
                    exit_code=None,
                    duration_s=0.0,
                    timed_out=False,
                    command=f"{name} board={resolved_board_path}",
                    metadata={"tool": name,
                              "board_path": resolved_board_path},
                ))
            try:
                if name in ("goal_create", "feature_create"):
                    table = (_FEATURE_DISPATCH if name in _FEATURE_DISPATCH
                             else _BOARD_CORE_DISPATCH)
                    result = table[name](store, arguments, chat_id=chat_id)
                elif name in _FEATURE_DISPATCH:
                    result = _FEATURE_DISPATCH[name](store, arguments)
                else:
                    dispatch = _board_dispatch_with_limits(
                        name, query_limit, search_limit)
                    result = dispatch(store, arguments)
            except Exception as exc:  # noqa: BLE001 — never escape a tool
                result = f"error: {type(exc).__name__}: {exc}"
            # The post-render ceiling on the total rendered result is
            # the policy chain's job now (ResultCeilingPolicy at the
            # single wrap point); this branch renders, nothing else.
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"{name} board={resolved_board_path}",
                metadata={"tool": name, "board_path": resolved_board_path},
            ))

        # The subagent spawn tool (chat registry only): create the run
        # and enqueue the worker job. The call parks like a watch call
        # does (the batch executor's park decision keys on the parkable
        # registry) — the returned string is a placeholder; the real
        # tool result is the delivery digest appended against
        # ``tool_call_id`` when the run settles. The chat store comes
        # in through the ``chat_store`` kwarg (the chat engine injects
        # the turn's own store); a context without one (the loop or
        # subagent registries, where the name is not even routable) or
        # a failed spawn degrades to an ``error: ...`` string, which the
        # batch executor persists instead of parking on.
        if name == "subagent":
            if chat_store is None:
                result = ("error: subagent spawn unavailable "
                          "(no chat store in this context)")
            else:
                try:
                    result = spawn_subagent(
                        chat_store, get_default_log(), arguments,
                        chat_id=chat_id, tool_call_id=tool_call_id)
                except Exception as exc:  # noqa: BLE001 — never escape a tool
                    logger.warning("subagent spawn failed (chat %s)",
                                   chat_id, exc_info=True)
                    result = "error: %s: %s" % (type(exc).__name__, exc)
            return _finish(ToolOutcome(
                result=result,
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command="subagent",
                metadata={"tool": name, "chat_id": chat_id,
                          "tool_call_id": tool_call_id}))

        # Remaining board tools dispatch here once they land.
        if name in BOARD_TOOLS:
            resolved_board_path = resolve_board_path(board_path, workspace)
            return _finish(ToolOutcome(
                result=f"error: board tool {name!r} is not implemented yet",
                exit_code=None,
                duration_s=0.0,
                timed_out=False,
                command=f"{name} board={resolved_board_path}",
                metadata={"tool": name, "board_path": resolved_board_path},
            ))

        return _finish(ToolOutcome(
            result=f"error: unknown tool {name!r}",
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command="",
            metadata={"tool": name},
        ))

    return execute_tool
