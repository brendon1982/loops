"""The ``code_*`` tool dispatch branches.

Each branch follows the ``search_file`` pattern: read the model's
arguments, substitute the tool module's default constant when the
settings keyword is ``None`` (``None`` is never forwarded as a
``default_*`` value — that would override the module default), call the
tool, and wrap the result in a ``ToolOutcome``.
"""

from __future__ import annotations

from pathlib import Path

from tools.code_edit_node import DEFAULT_MAX_REPLACEMENT_LINES
from tools.code_edit_node import code_edit_node
from tools.code_search_def import DEFAULT_MAX_BYTES as CODE_SEARCH_DEF_DEFAULT_MAX_BYTES
from tools.code_search_def import DEFAULT_MAX_RESULTS as CODE_SEARCH_DEF_DEFAULT_MAX_RESULTS
from tools.code_search_def import code_search_def
from tools.code_search_node import DEFAULT_MAX_RESULTS as CODE_SEARCH_NODE_DEFAULT_MAX_RESULTS
from tools.code_search_node import code_search_node
from tools.code_outline import DEFAULT_MAX_ENTRIES as CODE_OUTLINE_DEFAULT_MAX_ENTRIES
from tools.code_outline import DEFAULT_MAX_FILE_SIZE as CODE_OUTLINE_DEFAULT_MAX_FILE_SIZE
from tools.code_outline import code_outline
from tools.code_symbol_at import code_symbol_at
from tools.code.ts_languages import workspace_registry_for
from tools.code_wrap_node import code_wrap_node
from tools.core.outcome import ToolOutcome


def _code_dispatch(
    name: str,
    arguments: dict,
    *,
    workspace: Path,
    code_outline_max_entries: int | None = None,
    code_outline_max_file_size: int | None = None,
    code_search_def_max_results: int | None = None,
    code_search_def_max_bytes: int | None = None,
    code_search_node_max_results: int | None = None,
    code_edit_node_max_replacement_lines: int | None = None,
    code_dry_run_default: bool | None = None,
    code_tools_enabled: bool = True,
    code_workspace_languages: list | None = None,
) -> ToolOutcome | None:
    """Dispatch one ``code_*`` tool call; ``None`` for other names.

    The ``code_*`` keyword arguments carry the code-tool settings
    (``codeOutlineMaxEntries``, ``codeSearchDefMaxResults``,
    ``codeEditNodeMaxReplacements``, ``codeToolsDryRunDefault``, ...)
    into the branches; each defaults to ``None``, which keeps the tool
    module's hard-coded default, so direct callers and tests are
    unaffected.
    """
    if name.startswith("code_") and not code_tools_enabled:
        return ToolOutcome(
            result=("The code tools are disabled (codeToolsEnabled is "
                    "false). Enable them in the settings to use "
                    "%s." % name),
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"{name} (disabled)",
            metadata={"tool": name, "disabled": True},
        )

    # Workspace-scoped language registry: ``None`` languages
    # means every registered plugin is available in this workspace.
    registry = workspace_registry_for(workspace, code_workspace_languages)

    if name == "code_outline":
        path = str(arguments.get("path", ""))
        result = code_outline(
            path,
            workspace,
            max_entries=arguments.get("max_entries"),
            max_file_size=arguments.get("max_file_size"),
            default_max_entries=(
                code_outline_max_entries
                if code_outline_max_entries is not None
                else CODE_OUTLINE_DEFAULT_MAX_ENTRIES),
            default_max_file_size=(
                code_outline_max_file_size
                if code_outline_max_file_size is not None
                else CODE_OUTLINE_DEFAULT_MAX_FILE_SIZE),
            registry=registry,
        )
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"code_outline {path}",
            metadata={"tool": name, "path": path},
        )

    if name == "code_symbol_at":
        path = str(arguments.get("path", ""))
        line = arguments.get("line")
        result = code_symbol_at(path, line, workspace, registry=registry)
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"code_symbol_at {path}:{line}",
            metadata={"tool": name, "path": path, "line": line},
        )

    if name == "code_search_def":
        symbol = str(arguments.get("name", ""))
        path = str(arguments.get("path") or "")
        result = code_search_def(
            symbol,
            workspace,
            path=path or None,
            max_results=arguments.get("max_results"),
            max_bytes=arguments.get("max_bytes"),
            default_max_results=(
                code_search_def_max_results
                if code_search_def_max_results is not None
                else CODE_SEARCH_DEF_DEFAULT_MAX_RESULTS),
            default_max_bytes=(
                code_search_def_max_bytes
                if code_search_def_max_bytes is not None
                else CODE_SEARCH_DEF_DEFAULT_MAX_BYTES),
            registry=registry,
        )
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"code_search_def {symbol}",
            metadata={"tool": name, "name": symbol, "path": path},
        )

    if name == "code_search_node":
        kind = str(arguments.get("kind", ""))
        path = str(arguments.get("path") or "")
        result = code_search_node(
            kind,
            workspace,
            path=path or None,
            min_lines=arguments.get("min_lines"),
            base=arguments.get("base"),
            max_results=arguments.get("max_results"),
            default_max_results=(
                code_search_node_max_results
                if code_search_node_max_results is not None
                else CODE_SEARCH_NODE_DEFAULT_MAX_RESULTS),
            registry=registry,
        )
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"code_search_node {kind}",
            metadata={"tool": name, "kind": kind, "path": path},
        )

    if name == "code_edit_node":
        path = str(arguments.get("path", ""))
        node_type = str(arguments.get("node_type", ""))
        qualified_name = str(arguments.get("qualified_name", ""))
        result = code_edit_node(
            path,
            node_type,
            qualified_name,
            str(arguments.get("new_text", "")),
            workspace,
            dry_run=arguments.get("dry_run"),
            default_dry_run=(
                code_dry_run_default
                if code_dry_run_default is not None
                else False),
            max_replacement_lines=arguments.get("max_replacement_lines"),
            default_max_replacement_lines=(
                code_edit_node_max_replacement_lines
                if code_edit_node_max_replacement_lines is not None
                else DEFAULT_MAX_REPLACEMENT_LINES),
            registry=registry,
        )
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"code_edit_node {path} {qualified_name}",
            metadata={"tool": name, "path": path,
                      "qualified_name": qualified_name},
        )

    if name == "code_wrap_node":
        path = str(arguments.get("path", ""))
        node_type = str(arguments.get("node_type", ""))
        qualified_name = str(arguments.get("qualified_name", ""))
        transform = str(arguments.get("transform", ""))
        result = code_wrap_node(
            path,
            node_type,
            qualified_name,
            transform,
            workspace,
            except_clause=arguments.get("except_clause"),
            decorator=arguments.get("decorator"),
            dry_run=arguments.get("dry_run"),
            default_dry_run=(
                code_dry_run_default
                if code_dry_run_default is not None
                else False),
            registry=registry,
        )
        return ToolOutcome(
            result=result,
            exit_code=None,
            duration_s=0.0,
            timed_out=False,
            command=f"code_wrap_node {path} {qualified_name} "
                    f"({transform})",
            metadata={"tool": name, "path": path,
                      "qualified_name": qualified_name,
                      "transform": transform},
        )

    return None
