"""Curated Tree-sitter queries for the ``code_find_node`` tool.

Each entry maps a curated query kind to a per-language dict of
hand-written S-expression queries, keyed by file extension. The tool
selects the query matching each file's extension; the model-facing
kind names are the same regardless of language. There is deliberately
NO raw query passthrough: the tool only accepts the kinds listed here.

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

The JS S-expressions were verified against tree-sitter-javascript
0.25.0 by parsing the ``queries_sample.js`` fixture: JS bodies are
``statement_block``; class heritage is a ``class_heritage`` node whose
direct ``identifier`` child is the base name (there is no separate
``extends_clause`` node in this grammar version).
"""

#: The curated query kinds, in canonical order.
KINDS = ("long_function", "bare_except", "class_inheriting", "todo_comment")

#: Curated Tree-sitter S-expression queries, keyed by kind then by
#: file extension. A kind with no entry for a file's extension means
#: that language is not supported for that kind; the caller skips the
#: file silently.
QUERIES = {
    "long_function": {
        ".py": (
            "(function_definition "
            "  name: (identifier) @name "
            "  body: (block) @body)"
        ),
        ".js": (
            "(function_declaration "
            "  name: (identifier) @name "
            "  body: (statement_block) @body)"
        ),
    },
    "bare_except": {
        ".py": "(except_clause) @exc",
        ".js": "(catch_clause) @exc",
    },
    "class_inheriting": {
        ".py": (
            "(class_definition "
            "  name: (identifier) @name "
            "  superclasses: (argument_list (identifier) @base))"
        ),
        ".js": (
            "(class_declaration "
            "  name: (identifier) @name "
            "  (class_heritage (identifier) @base))"
        ),
    },
    "todo_comment": {
        ".py": "(comment) @comment",
        ".js": "(comment) @comment",
    },
}

#: Substrings that mark a comment as a TODO/FIXME note.
TODO_MARKERS = ("TODO", "FIXME")


def query_for(kind: str, extension: str):
    """Return the query string for ``(kind, extension)``.

    Returns ``None`` when the kind has no query for that extension
    (the caller then skips the file silently).
    """
    return QUERIES.get(kind, {}).get(extension)


def valid_kinds_text() -> str:
    """Return the comma-joined list of valid kinds for error messages."""
    return ", ".join(KINDS)
