"""Curated Tree-sitter queries for the ``code_search_node`` tool.

Each plugin owns its language's S-expression queries
(``plugin.queries()``); this module exposes the canonical kind list
and a ``query_for(kind, extension)`` lookup that delegates to the
plugin registry. The tool selects the query matching each file's
extension; the model-facing kind names are the same regardless of
language. There is deliberately NO raw query passthrough: the tool
only accepts the kinds listed here.

Kinds
-----
``long_function``
    Function definitions with a named body block. The caller filters
    by body length (``min_lines``); the query itself captures the
    function name and its body block. Python bodies are ``block``;
    JS bodies are ``statement_block``.
``bare_except``
    ``except`` / ``catch`` clauses. The caller decides which are
    "bare" (no exception type / no catch parameter) and/or whose body
    is only ``pass`` / ``return null;``.
``class_inheriting``
    Class definitions with a superclass / extends clause. The caller
    filters by the requested base name.
``todo_comment``
    ``# TODO`` / ``# FIXME`` (Python) or ``// TODO`` / ``// FIXME``
    (JS) comments, matched by text since comment nodes carry no
    structure.
"""

from tools.code.languages import PLUGINS

#: The curated query kinds, in canonical order.
KINDS = ("long_function", "bare_except", "class_inheriting", "todo_comment")

#: Substrings that mark a comment as a TODO/FIXME note.
TODO_MARKERS = ("TODO", "FIXME")


def query_for(kind: str, extension: str):
    """Return the query string for ``(kind, extension)``.

    Returns ``None`` when the kind has no query for that extension
    (the caller then skips the file silently) or when the extension
    is not registered at all.
    """
    plugin = PLUGINS.get(extension)
    if plugin is None:
        return None
    return plugin.queries().get(kind)


def valid_kinds_text() -> str:
    """Return the comma-joined list of valid kinds for error messages."""
    return ", ".join(KINDS)
