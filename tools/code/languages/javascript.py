"""JavaScript language plugin: all JS-specific knowledge for the code
tools lives here (moved out of ``ts_languages.py``, ``ts_queries.py``,
and ``code_wrap_node.py``).

Behavior is unchanged: the transform logic is a mechanical move of
``code_wrap_node``'s ``_wrap_try_except_js`` function. JS validation
is Tree-sitter parse errors only (no stdlib AST validation).
"""

from __future__ import annotations

# Imported lazily inside validate_transform: tools.code.ts_adapter
# imports tools.code.ts_languages, which imports this package, so a
# module-level import would be circular.
from tools.code.languages.base import LanguagePlugin
from tools.code.languages.newline import consume_eol, eol_join, line_ending

#: Default JS handler body: re-throw, so the wrap is behavior-preserving.
DEFAULT_JS_HANDLER_BODY = "throw e;"

#: Default catch parameter name for the JS ``try_except`` transform.
DEFAULT_JS_CATCH_PARAM = "e"

#: Error message when ``except_clause`` (the catch parameter) is empty.
EMPTY_EXCEPT_CLAUSE_MESSAGE = (
    "except_clause must not be empty. For JavaScript, except_clause "
    "maps to the catch parameter name, e.g. 'e' or 'err'."
)

#: Error message when ``decorator`` is requested on a JS file.
DECORATOR_NOT_SUPPORTED_MESSAGE = (
    "Decorators are not supported in JavaScript. Use code_edit_node to "
    "add wrapper logic manually."
)


class JavaScriptPlugin(LanguagePlugin):
    """JavaScript: tree-sitter-javascript, Tree-sitter validation only."""

    def __init__(self):
        self.name = "JavaScript"
        self.extension = ".js"
        self.package = "tree_sitter_javascript"
        self.language_fn = "language"
        self.definition_types = (
            "function_declaration",
            "class_declaration",
            "method_definition",
            "arrow_function",
        )
        self.kind_labels = (
            ("class_declaration", "class"),
            ("function_declaration", "function"),
            ("method_definition", "method"),
            # Arrow functions are listed last so the 'function'
            # node_type alias in code_edit_node resolves to
            # function_declaration (the first non-method label).
            ("arrow_function", "function"),
        )

    def queries(self) -> dict:
        """Return the curated ``.js`` S-expression queries."""
        return {
            "long_function": (
                "(function_declaration "
                "  name: (identifier) @name "
                "  body: (statement_block) @body)"
            ),
            "bare_except": "(catch_clause) @exc",
            "class_inheriting": (
                "(class_declaration "
                "  name: (identifier) @name "
                "  (class_heritage (identifier) @base))"
            ),
            "todo_comment": "(comment) @comment",
        }

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Wrap ``node``'s body in ``try { ... } catch (<param>) { ... }``.

        ``param`` is the catch parameter name (default ``"e"``).
        The default handler body re-throws (``throw e;``), so the wrap
        is behavior-preserving unless the model edits the handler
        afterwards.

        Returns the new source bytes. Raises ``ValueError`` with an
        actionable message when the node has no body to wrap.
        """
        block = node.child_by_field_name("body")
        if block is None or block.named_child_count == 0:
            raise ValueError(
                "The node has no body statements to wrap. Use code_outline "
                "to inspect the node, or edit it with code_edit_node."
            )
        # The inserted text is built with the file's own line ending
        # so CRLF files do not gain a stray CR at the splice boundary.
        eol = line_ending(source)
        # The ``try {`` line sits one level in from the block's own
        # indentation, and the wrapped body shifts one more level in,
        # so nesting at any depth is preserved. The block's own
        # indentation is the closing ``}``'s column (the ``{`` on the
        # signature line sits one level deeper than that).
        first_stmt = block.named_children[0]
        brace_col = block.end_point[1]
        indent = " " * (brace_col + 4)
        body_indent = " " * (brace_col + 8)
        # The replaced region spans the statements only: from the first
        # statement's start to the last statement's end. The block's
        # own end point includes the closing ``}``, which must NOT be
        # replaced (the wrapped text ends with the catch block's
        # ``}``).
        last_stmt = block.named_children[-1]
        lines = source.splitlines(keepends=True)

        def offset_of(row: int, col: int) -> int:
            return sum(len(line) for line in lines[:row]) + col

        # Splice at the first statement's start (after the ``{`` on the
        # signature line): the prefix keeps the signature line intact,
        # and ``try {`` lands exactly at the body's indentation. The
        # replaced region runs to the END of the last statement (NOT
        # the block's end, which includes the closing ``}``); the
        # wrapped text reproduces that ``}`` as the catch block's
        # closing ``}``.
        body_start = offset_of(first_stmt.start_point[0],
                             first_stmt.start_point[1])
        splice_at = body_start
        body_end = offset_of(last_stmt.end_point[0], last_stmt.end_point[1])
        body_text = source[body_start:body_end].decode("utf-8")

        # Re-indent the body by one level. The first body line starts
        # at the first statement's column (no leading whitespace in
        # ``body_text``), so it gets its implicit original indent (the
        # first statement's column) plus one level; later lines already
        # carry their original indentation, so they shift by exactly
        # one level. Blank lines stay blank. The block's end point
        # excludes the terminating newline, so a newline is always
        # appended after the body.
        first_line_indent = " " * (brace_col + 8)
        body_lines = body_text.splitlines()
        reindented_lines = []
        for i, line in enumerate(body_lines):
            if not line.strip():
                reindented_lines.append(line)
            elif i == 0:
                reindented_lines.append(first_line_indent + line)
            else:
                reindented_lines.append("    " + line)
        reindented = eol_join(reindented_lines, eol) + eol.decode("ascii")

        wrapped = (
            f"{indent}try {{{eol.decode('ascii')}"
            f"{reindented}"
            f"{indent}}} catch ({param}) {{{eol.decode('ascii')}"
            f"{body_indent}{DEFAULT_JS_HANDLER_BODY}{eol.decode('ascii')}"
            f"{indent}}}{eol.decode('ascii')}"
        )
        # The last statement's end point sits at its last character
        # (tree-sitter excludes the terminating line ending), so extend
        # the replaced region past the whole terminator (a bare CR on
        # CRLF files must not survive); the wrapped text already ends
        # with one.
        body_end = consume_eol(source, body_end)
        return source[:splice_at] + wrapped.encode("utf-8") + source[body_end:]

    def default_except_clause(self) -> str:
        """JS's ``except_clause`` maps to the catch parameter name."""
        return DEFAULT_JS_CATCH_PARAM

    def empty_except_clause_message(self) -> str:
        """Actionable error for an empty ``except_clause``."""
        return EMPTY_EXCEPT_CLAUSE_MESSAGE

    def decorator_not_supported_message(self) -> str:
        """Actionable error for ``decorator`` on a JS file."""
        return DECORATOR_NOT_SUPPORTED_MESSAGE

    def try_except_label(self) -> str:
        """JS's error-handling idiom."""
        return "try/catch"

    def except_clause_description(self) -> str:
        """One sentence describing JS's ``except_clause``."""
        return (
            "For JavaScript, except_clause is the catch parameter name, "
            "e.g. 'e' (default 'e')."
        )

    def supports_decorator(self) -> bool:
        """JavaScript has no decorators/attributes."""
        return False

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Not supported: JavaScript has no decorators.

        The caller only invokes this when ``supports_decorator()``
        returns ``True``; this raises a clear error if it is ever
        called anyway.
        """
        raise NotImplementedError(DECORATOR_NOT_SUPPORTED_MESSAGE)

    def validate_transform(self, source: bytes) -> list:
        """Validate transformed JS source.

        Returns a list of ``(line, message)`` pairs: Tree-sitter parse
        errors only (no stdlib AST validation for JS).
        """
        from tools.code.ts_adapter import parse_errors, parse_source

        return parse_errors(parse_source(source, self))


PLUGIN = JavaScriptPlugin()
