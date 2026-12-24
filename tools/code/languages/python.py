"""Python language plugin: all Python-specific knowledge for the code
tools lives here (moved out of ``ts_languages.py``, ``ts_queries.py``,
and ``code_wrap_node.py``).

Behavior is unchanged: the transform and validation logic is a
mechanical move of the Python branches of ``code_wrap_node``'s
``_wrap_try_except`` / ``_wrap_decorator`` and the ``.py``-gated
``ast.parse`` validation.
"""

from __future__ import annotations

import ast

# Imported lazily inside validate_transform: tools.code.ts_adapter
# imports tools.code.ts_languages, which imports this package, so a
# module-level import would be circular.
from tools.code.languages.base import LanguagePlugin
from tools.code.languages.newline import consume_eol, eol_join, line_ending

#: Default handler body: re-raise, so the wrap is behavior-preserving.
DEFAULT_HANDLER_BODY = "raise"

#: Default exception type for the ``try_except`` transform.
DEFAULT_EXCEPT_CLAUSE = "Exception"

#: Error message when ``except_clause`` is empty.
EMPTY_EXCEPT_CLAUSE_MESSAGE = (
    "except_clause must not be empty. Pass an exception type, e.g. "
    "'ValueError' or '(ValueError, TypeError)'."
)


class PythonPlugin(LanguagePlugin):
    """Python: tree-sitter-python plus stdlib ``ast`` validation."""

    def __init__(self):
        self.name = "Python"
        self.extension = ".py"
        self.package = "tree_sitter_python"
        self.language_fn = "language"
        self.definition_types = (
            "function_definition",
            "class_definition",
            "decorated_definition",
        )
        self.kind_labels = (
            ("class_definition", "class"),
            ("function_definition", "function"),
        )

    def queries(self) -> dict:
        """Return the curated ``.py`` S-expression queries."""
        return {
            "long_function": (
                "(function_definition "
                "  name: (identifier) @name "
                "  body: (block) @body)"
            ),
            "bare_except": "(except_clause) @exc",
            "class_inheriting": (
                "(class_definition "
                "  name: (identifier) @name "
                "  superclasses: (argument_list (identifier) @base))"
            ),
            "todo_comment": "(comment) @comment",
        }

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Wrap ``node``'s body in ``try:`` / ``except <param>: raise``.

        Returns the new source bytes. Raises ``ValueError`` with an
        actionable message when the node has no body to wrap.
        """
        block = node.child_by_field_name("body")
        if block is None or block.named_child_count == 0:
            raise ValueError(
                "The node has no body statements to wrap. Use code_outline "
                "to inspect the node, or edit it with code_edit_node."
            )
        if block.start_point[0] == node.start_point[0]:
            raise ValueError(
                "The node's body is on the same line as its 'def' (a one-line "
                "definition). code_wrap_node cannot wrap it; use "
                "code_edit_node to rewrite the node."
            )
        # The inserted text is built with the file's own line ending
        # so CRLF files do not gain a stray CR at the splice boundary.
        eol = line_ending(source)
        # The ``try:``/``except`` lines sit at the body block's own
        # indentation (the first body statement's column), NOT the
        # ``def`` line's column -- otherwise ``try:`` would land
        # outside the function body. The wrapped body shifts one level
        # in from there, so nesting at any depth is preserved.
        indent = " " * block.start_point[1]
        body_indent = " " * (block.start_point[1] + 4)
        lines = source.splitlines(keepends=True)

        def offset_of(row: int, col: int) -> int:
            return sum(len(line) for line in lines[:row]) + col

        # Splice at the start of the block's first LINE (column 0), not
        # at the first statement: the prefix then ends with the ``def``
        # line's newline, so ``try:`` lands exactly at the def's
        # indentation.
        splice_at = offset_of(block.start_point[0], 0)
        body_start = offset_of(block.start_point[0], block.start_point[1])
        body_end = offset_of(block.end_point[0], block.end_point[1])
        body_text = source[body_start:body_end].decode("utf-8")

        # Re-indent the body by one level. The first body line starts
        # at the block's column (no leading whitespace in
        # ``body_text``), so it gets its implicit original indent (the
        # block's column) plus one level; later lines already carry
        # their original indentation, so they shift by exactly one
        # level. Blank lines stay blank. The block's end point excludes
        # the terminating newline, so a newline is always appended
        # after the body.
        first_line_indent = " " * (block.start_point[1] + 4)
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
            f"{indent}try:{eol.decode('ascii')}"
            f"{reindented}"
            f"{indent}except {param}:{eol.decode('ascii')}"
            f"{body_indent}{DEFAULT_HANDLER_BODY}{eol.decode('ascii')}"
        )
        # The block's end point sits at the last character of the last
        # statement (tree-sitter excludes the terminating line ending),
        # so extend the replaced region past the whole terminator (a
        # bare CR on CRLF files must not survive); the wrapped text
        # already ends with one.
        body_end = consume_eol(source, body_end)
        return source[:splice_at] + wrapped.encode("utf-8") + source[body_end:]

    def default_except_clause(self) -> str:
        """Python's default ``except_clause`` is an exception type."""
        return DEFAULT_EXCEPT_CLAUSE

    def empty_except_clause_message(self) -> str:
        """Actionable error for an empty ``except_clause``."""
        return EMPTY_EXCEPT_CLAUSE_MESSAGE

    def decorator_not_supported_message(self) -> str:
        """Python has decorators, so this is never shown."""
        return "Decorators are supported in Python."

    def try_except_label(self) -> str:
        """Python's error-handling idiom."""
        return "try/except"

    def except_clause_description(self) -> str:
        """One sentence describing Python's ``except_clause``."""
        return (
            "For Python, except_clause is an exception type, e.g. "
            "'ValueError' (default 'Exception')."
        )

    def supports_decorator(self) -> bool:
        """Python has decorators."""
        return True

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Insert ``decorator`` above the node's ``def`` line.

        Returns the new source bytes. Raises ``ValueError`` when the
        node is already decorated (v1 does not stack decorators).
        """
        parent = node.parent
        if parent is not None and parent.type == "decorated_definition":
            raise ValueError(
                "The node is already decorated. code_wrap_node does not "
                "stack decorators in v1; use code_edit_node to replace the "
                "whole node with the decorator included."
            )
        decorator = decorator.strip()
        if not decorator.startswith("@"):
            raise ValueError(
                f"decorator must start with '@', got {decorator!r}. Pass the "
                f"full decorator expression, e.g. '@staticmethod'."
            )
        indent = " " * node.start_point[1]
        lines = source.splitlines(keepends=True)
        insert_at = sum(len(line) for line in lines[:node.start_point[0]])
        new_line = f"{indent}{decorator}{line_ending(source).decode('ascii')}"
        return source[:insert_at] + new_line.encode() + source[insert_at:]

    def validate_transform(self, source: bytes) -> list:
        """Validate transformed Python source.

        Returns a list of ``(line, message)`` pairs. Tree-sitter's
        Python grammar is indentation-lenient, so the stdlib parser is
        also run; indentation errors are only caught there.
        """
        from tools.code.ts_adapter import parse_errors, parse_source

        errors = parse_errors(parse_source(source, self))
        if errors:
            return errors
        try:
            ast.parse(source.decode("utf-8"))
        except SyntaxError as exc:
            return [(exc.lineno, exc.msg)]
        return []


PLUGIN = PythonPlugin()
