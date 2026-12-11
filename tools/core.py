"""Shared tool core: outcome type, dispatch, and metadata labelling.

This module is the shared core behind the two registries:

- ``tools/chat_registry.py`` — the tool set offered to the chat engine
  (``ralphman/chat_engine.py``).
- ``tools/loop_registry.py`` — the tool set offered to the Ralph loops
  (``ralph/`` and ``ralphman/loop/engine.py``).

Both registries build their public API (``TOOLS``, ``execute_tool``,
``tool_metadata``) from the factories in this module, so the tool
implementations and dispatch logic stay shared while each registry can
offer a different tool set.

Registration points
-------------------

Every tool — including the board tools (`goal_list`, `goal_read`,
`goal_create`, `goal_update`, `goal_delete`, `goal_move`,
`board_history`, `goal_events`, `board_query`, `board_stats`,
`board_search`, `goal_tag`, `goal_link`, `goal_comment`,
`goal_watch`) — must hit three registration points:

1. **The registry's ``TOOLS`` list** — append the tool's ``TOOL_SPEC``
   (name, description, JSON-schema parameters) so the model sees it and
   the spec tests pass. Board tools are registered in the chat registry
   only.
2. **``make_execute_tool()`` dispatch** — add an ``if name == "<tool>":``
   branch that calls the tool function and returns a ``ToolOutcome``.
   Board tools receive the resolved ``board_path`` keyword argument (see
   below).
3. **``make_tool_metadata()`` labelling** — add an ``elif`` branch
   producing a human-readable ``label`` naming the actual target of the
   call, so console output, logs, and stuck notes name what really ran.

Board path plumbing
-------------------

``execute_tool()`` accepts an optional ``board_path`` keyword argument:
the board database the board tools operate on. Callers (the v2 loop
engine, ``ralph/iteration.py``) pass the configured value from
``ralphman/loop/settings.py``; when it is ``None`` the board tools resolve
their own default (``<workspace>/ralphman/data/board.db``, see
``tools/board_support.py``). Tool functions must never hard-code a data
directory.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tools.board_support import get_board_store, resolve_board_path
from tools.propose_goal import TOOL_SPEC as PROPOSE_GOAL_SPEC
from tools.propose_goal import propose_goal as _propose_goal
from tools.goal_tools import GOAL_CORE_TOOL_SPECS
from tools.goal_tools import goal_create
from tools.goal_tools import goal_delete
from tools.goal_tools import goal_list
from tools.goal_tools import goal_move
from tools.goal_tools import goal_read
from tools.goal_tools import goal_update
from tools.board_insight import BOARD_INSIGHT_TOOL_SPECS
from tools.board_insight import board_history
from tools.board_insight import board_stats
from tools.board_insight import goal_events
from tools.goal_link import GOAL_LINK_TOOL_SPECS
from tools.goal_link import goal_link
from tools.goal_comment import GOAL_COMMENT_TOOL_SPECS
from tools.goal_comment import goal_comment
from tools.board_query import BOARD_QUERY_TOOL_SPECS
from tools.board_query import MAX_QUERY_LIMIT, board_query
from tools.board_search import BOARD_SEARCH_TOOL_SPECS
from tools.board_search import MAX_SEARCH_LIMIT, board_search
from tools.goal_tag import GOAL_TAG_TOOL_SPECS
from tools.goal_tag import goal_tag
from tools.goal_watch import GOAL_WATCH_TOOL_SPECS
from tools.goal_watch import goal_watch
from tools.feature_tools import FEATURE_TOOL_SPECS
from tools.feature_tools import feature_create
from tools.feature_tools import feature_delete
from tools.feature_tools import feature_list
from tools.feature_tools import feature_read
from tools.feature_tools import feature_update
from tools.feature_pipeline_tools import FEATURE_PIPELINE_TOOL_SPECS
from tools.feature_pipeline_tools import feature_pipeline
from tools.feature_pipeline_tools import pipeline_events
from tools.feature_watch import FEATURE_WATCH_TOOL_SPECS
from tools.feature_watch import feature_watch
from tools.edit_file import DEFAULT_MAX_HUNKS
from tools.edit_file import TOOL_SPEC as EDIT_FILE_SPEC
from tools.edit_file import edit_file
from tools.chat_rename import TOOL_SPEC as CHAT_RENAME_SPEC
from tools.chat_rename import chat_rename
from tools.compact import TOOL_SPEC as COMPACT_SPEC
from tools.compact import compact
from tools.progress_update import TOOL_SPEC as PROGRESS_UPDATE_SPEC
from tools.progress_update import progress_update
from tools.read_file import TOOL_SPEC as READ_FILE_SPEC
from tools.read_file import read_file
from tools.search_file import TOOL_SPEC as SEARCH_FILE_SPEC
from tools.search_file import search_file
from tools.run_command import (
    DEFAULT_KILL_GRACE_TIMEOUT,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_TASKKILL_TIMEOUT,
)
from tools.run_command import TOOL_SPEC as RUN_COMMAND_SPEC
from tools.run_command import run_command
from tools.write_file import DEFAULT_MAX_WRITE_SIZE
from tools.write_file import TOOL_SPEC as WRITE_FILE_SPEC
from tools.write_file import write_file

#: The core tools every registry starts from (goal 41 added
#: ``search_file``).
CORE_TOOL_SPECS = [RUN_COMMAND_SPEC, READ_FILE_SPEC, WRITE_FILE_SPEC,
                   EDIT_FILE_SPEC, SEARCH_FILE_SPEC]

#: The v2 loop's extra tool: the progress record lives in the goal
#: database and is updated through this tool (goal C). Registered in
#: ``tools/loop_registry_v2.py`` only — the v1 loop registry
#: (``tools/loop_registry.py``) must never see it.
PROGRESS_UPDATE_TOOL_SPEC = PROGRESS_UPDATE_SPEC

#: The chat's extra tool: renames the chat the current turn is running
#: in (goal 3). Registered in ``tools/chat_registry.py`` only — the loop
#: registries must never see it.
CHAT_RENAME_TOOL_SPEC = CHAT_RENAME_SPEC

#: The board-registry tool names the registry is wired for: the
#: card-scoped goal tools (`goal_*`) plus the board-wide tools
#: (`board_history`, `board_stats`, `board_query`, `board_search`).
#: The names are listed here so `execute_tool()` and `tool_metadata()`
#: can route them (and so the intent signatures in `tools/intent.py`
#: stay in sync). Board tools are registered in the chat registry only.
BOARD_TOOLS = frozenset({
    "goal_list",
    "goal_read",
    "goal_create",
    "goal_update",
    "goal_delete",
    "goal_move",
    "board_history",
    "goal_events",
    "board_query",
    "board_stats",
    "board_search",
    "goal_tag",
    "goal_link",
    "goal_comment",
    "goal_watch",
})

#: Goal tools whose intent signature is per-goal (`goal:<goal_id>`);
#: everything else in `BOARD_TOOLS` is a listing operation
#: (`board:list:<column-or-filter>`).
GOAL_CARD_TOOLS = frozenset({
    "goal_read",
    "goal_update",
    "goal_delete",
    "goal_move",
    "board_history",
    "goal_tag",
    "goal_link",
    "goal_comment",
    "goal_watch",
})

#: The feature tool names (goal 11). Registered in the chat registry
#: only, like the board tools; dispatch and labelling live below.
FEATURE_TOOLS = frozenset({
    "feature_create",
    "feature_list",
    "feature_read",
    "feature_update",
    "feature_delete",
    "feature_pipeline",
    "pipeline_events",
    "feature_watch",
})

#: Feature tools whose intent signature is per-feature
#: (`feature:<feature_id>`); the rest are listing operations
#: (`feature:list:<status-or-filter>`).
FEATURE_CARD_TOOLS = frozenset({
    "feature_read",
    "feature_update",
    "feature_delete",
    "feature_pipeline",
    "feature_watch",
})


def _board_label(name: str, arguments: dict) -> str:
    """Human-readable label for a board tool call.

    The label names the real target of the call: the goal id for
    per-goal tools (``goal_move <goal_id> -> todo``), the title for
    ``goal_create``, the column/filter for listing tools.
    """
    goal_id = str(arguments.get("goal_id", "")).strip()
    column = str(arguments.get("column", "")).strip()
    if name == "goal_create":
        title = str(arguments.get("title", "")).strip()
        return f'{name} "{title}"' if title else name
    if name == "goal_move":
        if goal_id and column:
            return f"{name} {goal_id} -> {column}"
        if goal_id:
            return f"{name} {goal_id}"
        return name
    if goal_id:
        return f"{name} {goal_id}"
    if column:
        return f"{name} {column}"
    return name


def _feature_label(name: str, arguments: dict) -> str:
    """Human-readable label for a feature tool call.

    The label names the real target of the call: the feature id for
    per-feature tools, the title for ``feature_create``, the status
    filter for ``feature_list``.
    """
    feature_id = str(arguments.get("feature_id", "")).strip()
    if name == "feature_create":
        title = str(arguments.get("title", "")).strip()
        return f'{name} "{title}"' if title else name
    if name == "feature_list":
        status = str(arguments.get("status", "")).strip()
        return f"{name} {status}" if status else name
    if feature_id:
        return f"{name} {feature_id}"
    return name


#: Dispatch table for the implemented board tools: name -> a callable
#: ``(store, arguments) -> result string``. Tools not listed here fall
#: through to the "not implemented yet" branch.
_BOARD_CORE_DISPATCH = {
    "goal_list": lambda store, a: goal_list(
        store, column=a.get("column"), search=a.get("search"),
        limit=a.get("limit"), tag=a.get("tag")),
    "goal_read": lambda store, a: goal_read(
        store, goal_id=a.get("goal_id"), title=a.get("title"),
        history_limit=a.get("history_limit")),
    "goal_create": lambda store, a: goal_create(
        store, title=a.get("title", ""), description=a.get("description"),
        goal_title=a.get("goal_title"), body=a.get("body"),
        prompt=a.get("prompt"), column=a.get("column"),
        workspace=a.get("workspace"), instance=a.get("instance"),
        position=a.get("position"), feature_id=a.get("feature_id")),
    "goal_update": lambda store, a: goal_update(
        store, goal_id=a.get("goal_id", ""), title=a.get("title"),
        description=a.get("description"), goal_title=a.get("goal_title"),
        body=a.get("body"), prompt=a.get("prompt")),
    "goal_delete": lambda store, a: goal_delete(
        store, goal_id=a.get("goal_id", "")),
    "goal_move": lambda store, a: goal_move(
        store, goal_id=a.get("goal_id", ""), column=a.get("column", ""),
        position=a.get("position")),
    "board_history": lambda store, a: board_history(
        store, goal_id=a.get("goal_id"), limit=a.get("limit"),
        offset=a.get("offset")),
    "goal_events": lambda store, a: goal_events(
        store, goal_id=a.get("goal_id", ""),
        iteration=a.get("iteration"), kind=a.get("kind"),
        after=a.get("after"), limit=a.get("limit")),
    "board_stats": lambda store, a: board_stats(
        store, since_days=a.get("since_days")),
    "board_query": lambda store, a, default_limit=None: board_query(
        store, db=a.get("db", ""), sql=a.get("sql", ""),
        limit=a.get("limit"), default_limit=default_limit),
    "board_search": lambda store, a, default_limit=None: board_search(
        store, query=a.get("query", ""), column=a.get("column"),
        limit=a.get("limit"), default_limit=default_limit),
    "goal_tag": lambda store, a: goal_tag(
        store, goal_id=a.get("goal_id", ""), add=a.get("add"),
        remove=a.get("remove")),
    "goal_link": lambda store, a: goal_link(
        store, goal_id=a.get("goal_id", ""), link_to=a.get("link_to"),
        kind=a.get("kind"), remove=a.get("remove")),
    "goal_comment": lambda store, a: goal_comment(
        store, goal_id=a.get("goal_id", ""), add=a.get("add"),
        author=a.get("author")),
}

#: Dispatch table for the feature tools: name -> a callable
#: ``(store, arguments) -> result string``.
_FEATURE_DISPATCH = {
    "feature_create": lambda store, a: feature_create(
        store, title=a.get("title", ""),
        description=a.get("description"), status=a.get("status")),
    "feature_list": lambda store, a: feature_list(
        store, status=a.get("status"), limit=a.get("limit")),
    "feature_read": lambda store, a: feature_read(
        store, feature_id=a.get("feature_id", ""),
        history_limit=a.get("history_limit")),
    "feature_update": lambda store, a: feature_update(
        store, feature_id=a.get("feature_id", ""), title=a.get("title"),
        description=a.get("description"), status=a.get("status")),
    "feature_delete": lambda store, a: feature_delete(
        store, feature_id=a.get("feature_id", "")),
    "feature_pipeline": lambda store, a: feature_pipeline(
        store, feature_id=a.get("feature_id", ""),
        runs_limit=a.get("runs_limit")),
    "pipeline_events": lambda store, a: pipeline_events(
        store, run_id=a.get("run_id"), step_id=a.get("step_id"),
        after=a.get("after"), limit=a.get("limit")),
}


def _board_dispatch_with_limits(name: str, query_limit, search_limit):
    """Return the dispatch callable for ``name`` with injected row limits.

    ``board_query`` / ``board_search`` accept a ``default_limit``
    keyword (the row/card cap used when the caller omits ``limit``);
    the injected ``query_limit`` / ``search_limit`` are forwarded as
    ``default_limit``. ``None`` keeps the module default, so the plain
    dispatch table entry is returned unchanged for every other tool.
    """
    dispatch = _BOARD_CORE_DISPATCH[name]
    if name == "board_query" and query_limit is not None:
        return lambda store, a: dispatch(
            store, a, default_limit=min(query_limit, MAX_QUERY_LIMIT))
    if name == "board_search" and search_limit is not None:
        return lambda store, a: dispatch(
            store, a, default_limit=min(search_limit, MAX_SEARCH_LIMIT))
    return dispatch


@dataclass
class ToolOutcome:
    """Result of executing one tool call."""

    result: str
    exit_code: int | None
    duration_s: float
    timed_out: bool
    command: str
    metadata: dict


def _resolve_workspace_path(workspace: Path, path: str) -> Path | None:
    target = (workspace / path).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return None
    return target


def make_execute_tool(tools: list, *, board_tools: bool = False):
    """Build an ``execute_tool`` dispatch function for one tool set.

    ``tools`` is the registry's ``TOOLS`` list. A tool whose spec is not
    in ``tools`` is reported as unknown even though the dispatch branch
    exists, so a tool registered in one registry is never visible in the
    other.

    ``board_tools`` (chat registry only) makes the board tool names
    routable even before their specs are appended to ``TOOLS`` (the specs
    land with the tools themselves); the loop registry passes ``False``
    so board names are always unknown there. Feature tools (goal 11)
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
        max_write_size: int = DEFAULT_MAX_WRITE_SIZE,
        max_hunks: int = DEFAULT_MAX_HUNKS,
        search_skip_dirs: list[str] | None = None,
        search_context_lines: int = None,
        search_max_matches: int = None,
        search_line_max_chars: int = None,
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
    ) -> ToolOutcome:
        """Execute one tool call and return a ToolOutcome.

        ``cancel_check`` (optional) is a zero-argument callable; while a
        ``run_command`` subprocess is in flight it is polled so the caller
        can cancel the turn and kill the process tree.

        The remaining keyword arguments carry the configured tool settings
        (see ``ralphman/loop/settings.py`` / ``ralphman/settings.py``); each
        defaults to the value the tool module used to hard-code, so direct
        callers and tests are unaffected.

        ``search_skip_dirs`` / ``search_context_lines`` /
        ``search_max_matches`` / ``search_line_max_chars`` (optional) are
        the ``search_file`` settings (goal 54): the skip-dir list for
        directory recursion, the default context-lines / max-matches
        (the model's per-call arguments still win), and the per-line
        truncation threshold. ``None`` keeps the values the tool module
        hard-codes, so direct callers and tests are unaffected.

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
        the coordinator (goal 14). When ``None`` the tool reports an
        error instead of writing.

        ``chat_id`` / ``chat_rename_fn`` (optional) are the chat context
        the ``chat_rename`` tool (chat registry only) operates on:
        ``chat_id`` is the chat the current turn is running in and
        ``chat_rename_fn`` is the wired callable ``rename(title) ->
        dict`` (built from the engine's store plus the shared rename
        helper, goal 1). When either is ``None`` the tool reports an
        error instead of renaming.

        ``compact_fn`` (optional) is the wired callable ``compact(ids,
        summary) -> dict`` the ``compact`` tool (goal F2, chat registry
        only) operates on: built per turn from the engine's store, it
        validates the selection against the stored messages and records
        the compaction through goal F1's API. When ``None`` the tool
        reports an error instead of compacting.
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
            # The consolidation agent's only write path (goal 14). The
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
                    )
                else:
                    result = feature_watch(
                        store, feature_id=arguments.get("feature_id", ""),
                        until=arguments.get("until"),
                        chat_id=chat_id,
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


def make_tool_metadata(tools: list, *, board_tools: bool = False):
    """Build a ``tool_metadata`` labelling function for one tool set.

    ``tools`` is the registry's ``TOOLS`` list. A tool whose spec is not
    in ``tools`` falls through to the generic label branch, matching the
    "not visible in this registry" contract of ``make_execute_tool``.

    ``board_tools`` (chat registry only) makes the board tool names
    labelable even before their specs are appended to ``TOOLS``.
    """
    registered = {spec["function"]["name"] for spec in tools}
    if board_tools:
        registered = registered | BOARD_TOOLS | FEATURE_TOOLS

    def tool_metadata(name: str, arguments: dict, *,
                      board_path: str | None = None) -> dict:
        """Best-effort structured metadata for duplicate detection.

        Always includes a human-readable `label` naming the actual target
        of the call (the command, or the tool plus path/range/mode/hunk
        count), so console output, logs, and stuck notes name what really
        ran.

        ``board_path`` (optional) is recorded in the metadata of board
        tool calls so logs name which board database was targeted.
        """
        metadata: dict = {"tool": name}
        if name == "run_command" and name in registered:
            command = str(arguments.get("command", "")).strip()
            metadata["command"] = command
            metadata["label"] = command
        elif name == "read_file" and name in registered:
            path = str(arguments.get("path", ""))
            metadata["path"] = path
            label = f"read_file {path}"
            start = arguments.get("start_line")
            end = arguments.get("end_line")
            if start is not None or end is not None:
                label += f" lines {start if start is not None else 1}-{end if end is not None else 'end'}"
            metadata["label"] = label
        elif name == "search_file" and name in registered:
            pattern = str(arguments.get("pattern", ""))
            path = str(arguments.get("path") or "")
            metadata["pattern"] = pattern
            metadata["path"] = path
            label = f"search_file {pattern}"
            if path:
                label += f" in {path}"
            metadata["label"] = label
        elif name == "write_file" and name in registered:
            path = str(arguments.get("path", ""))
            mode = str(arguments.get("mode", "create"))
            metadata["path"] = path
            metadata["mode"] = mode
            metadata["label"] = f"write_file {path} (mode={mode})"
        elif name == "edit_file" and name in registered:
            path = str(arguments.get("path", ""))
            edits = arguments.get("edits") or []
            metadata["path"] = path
            metadata["hunks"] = len(edits)
            metadata["label"] = f"edit_file {path} ({len(edits)} hunk(s))"
        elif name == "propose_goal" and name in registered:
            title = str(arguments.get("title") or "").strip()
            metadata["title"] = title
            metadata["label"] = ("propose_goal %s" % title) if title \
                else "propose_goal"
        elif name == "progress_update" and name in registered:
            mode = str(arguments.get("mode") or "append")
            metadata["mode"] = mode
            metadata["label"] = f"progress_update (mode={mode})"
        elif name == "chat_rename" and name in registered:
            title = str(arguments.get("title") or "").strip()
            metadata["title"] = title
            metadata["label"] = (f'chat_rename "{title}"') if title \
                else "chat_rename"
        elif name == "compact" and name in registered:
            ids = arguments.get("tool_call_ids") or []
            metadata["tool_call_ids"] = [str(t) for t in ids]
            metadata["label"] = ("compact %s" % ", ".join(str(t) for t in ids)
                                 if isinstance(ids, list) and ids
                                 else "compact")
        elif name in FEATURE_TOOLS and name in registered:
            metadata["board_path"] = board_path
            metadata["label"] = _feature_label(name, arguments)
        elif name in BOARD_TOOLS and name in registered:
            metadata["board_path"] = board_path
            metadata["label"] = _board_label(name, arguments)
        else:
            metadata["label"] = name
        return metadata

    return tool_metadata
