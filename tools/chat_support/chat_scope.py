"""The `set_workspace_scope` tool: scope the current chat to a directory.

The user can ask the chat to belong to a specific workspace directory
("work from ~/code/foo from now on"); this tool is the model's write
path to the chat's ``scoped_root`` catalogue column. A path pins the
chat's scope; passing ``""`` (or omitting the argument) resets it to
NULL, which means "use the server default scope" again.

Pure module: the tool function takes the current ``chat_id`` and a
``set_scope`` callable (``set_scope(scoped_root) -> dict``) and never
imports the store itself. The engine (``ralphman/chat_engine/
tools_fn.py``) builds the callable from its turn store, which persists
through ``ChatStore``'s own connect path (migrations included). When
the wiring is missing the dispatch branch reports an error instead of
crashing (the ``chat_rename`` pattern).

Scope semantics: the tool WRITES the column only. Making turns actually
respect the scope (moving the command/file tool roots) is a separate
concern; board and goal tools stay server-scoped regardless of this
setting. Path validation here is existence/directory-ness only, not a
security sandbox.

Registry isolation
------------------

The spec is registered in the chat registry
(:mod:`tools.chat_support.chat_registry`) only — the loop registries must never
see it (the ``chat_rename`` contract).
"""

from __future__ import annotations

from pathlib import Path

TOOL_NAME = "set_workspace_scope"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Set or reset the workspace scope of the current chat. "
            "Passing an absolute directory path pins this chat to that "
            "workspace directory; passing an empty string (or omitting "
            "the argument) resets the scope to the server default. "
            "Board and goal tools remain server-scoped regardless of "
            "this setting."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": (
                        "Absolute path of the directory to scope this "
                        "chat to, or \"\" to reset to the server "
                        "default scope."
                    ),
                },
            },
            "required": [],
        },
    },
}


def set_workspace_scope(chat_id: str | None, set_scope, arguments: dict) -> str:
    """Set or reset the chat's workspace scope.

    ``chat_id`` is the id of the chat the turn belongs to; ``set_scope``
    is the wired callable ``set_scope(scoped_root) -> dict`` (the
    engine builds it from its store). An empty ``path`` argument (or a
    missing one) resets the scope to the server default (NULL).
    Returns a short success result, or an ``error:`` string.
    """
    path = str(arguments.get("path") or "").strip()
    if chat_id is None or set_scope is None:
        return ("error: set_workspace_scope is not available in this "
                "context (no chat wired)")
    scoped_root = None
    if path:
        candidate = Path(path)
        if not candidate.is_absolute():
            return f"error: path must be absolute: {path}"
        if not candidate.exists():
            return f"error: path does not exist: {path}"
        if not candidate.is_dir():
            return f"error: path is not a directory: {path}"
        scoped_root = str(candidate)
    try:
        set_scope(scoped_root)
    except Exception as exc:  # noqa: BLE001 - never escape a tool
        return f"error: {type(exc).__name__}: {exc}"
    if scoped_root is None:
        return ("workspace scope reset to the server default "
                "(no scoped root)")
    return f"workspace scope set to {scoped_root}"
