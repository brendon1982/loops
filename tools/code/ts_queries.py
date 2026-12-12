"""Curated Tree-sitter queries for the ``code_find_node`` tool.

Each entry maps a curated query kind to a hand-written S-expression
query run through the foundation adapter's ``query_nodes``. There is
deliberately NO raw query passthrough: the tool only accepts the kinds
listed here.

Kinds
-----
``long_function``
    Function definitions with a named body block. The caller filters
    by body length (``min_lines``); the query itself captures the
    function name and its body block.
``bare_except``
    ``except`` clauses. The caller decides which are "bare" (no
    exception type) and/or whose body is only ``pass``.
``class_inheriting``
    Class definitions with a superclass list. The caller filters by
    the requested base name.
``todo_comment``
    ``# TODO`` / ``# FIXME`` comments (matched by text, since comment
    nodes carry no structure).
"""

#: The curated query kinds, in canonical order.
KINDS = ("long_function", "bare_except", "class_inheriting", "todo_comment")

#: Tree-sitter S-expression queries, keyed by kind.
QUERIES = {
    "long_function": (
        "(function_definition "
        "  name: (identifier) @name "
        "  body: (block) @body)"
    ),
    "bare_except": (
        "(except_clause) @exc"
    ),
    "class_inheriting": (
        "(class_definition "
        "  name: (identifier) @name "
        "  superclasses: (argument_list (identifier) @base))"
    ),
    "todo_comment": (
        "(comment) @comment"
    ),
}

#: Tree-sitter S-expression queries for JavaScript, keyed by kind.
#: Verified against tree-sitter-javascript 0.25.0. JS bodies are
#: ``statement_block``; class heritage is a ``class_heritage`` node
#: whose direct ``identifier`` child is the base name.
JS_QUERIES = {
    "long_function": (
        "(function_declaration "
        "  name: (identifier) @name "
        "  body: (statement_block) @body)"
    ),
    "bare_except": (
        "(catch_clause) @exc"
    ),
    "class_inheriting": (
        "(class_declaration "
        "  name: (identifier) @name "
        "  (class_heritage (identifier) @base))"
    ),
    "todo_comment": (
        "(comment) @comment"
    ),
}


def queries_for(spec) -> dict:
    """Return the query dict for a ``LanguageSpec``.

    Python uses ``QUERIES``; JavaScript uses ``JS_QUERIES``. Falls back
    to ``QUERIES`` for any other registered language (none today).
    """
    if spec.package == "tree_sitter_javascript":
        return JS_QUERIES
    return QUERIES

#: Substrings that mark a comment as a TODO/FIXME note.
TODO_MARKERS = ("TODO", "FIXME")


def valid_kinds_text() -> str:
    """Return the comma-joined list of valid kinds for error messages."""
    return ", ".join(KINDS)
