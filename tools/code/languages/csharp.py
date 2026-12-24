"""C# language plugin: all C#-specific knowledge for the code tools.

C# has a full try/catch idiom (``try { } catch (Exception e) { }``)
and attributes (``[Attr]`` above declarations), so both structural
transforms are supported. The plugin is registered under two
extensions -- ``.cs`` (C# source) and ``.csx`` (C# script) -- both
parsed by the same tree-sitter-c-sharp grammar.

``try_except`` wraps a method body in ``try { ... } catch
(<param>) { ... }``; the default handler body re-throws
(``throw;``), so the wrap is behavior-preserving unless the model
edits the handler afterwards. ``except_clause`` maps to the catch
parameter name (default ``"e"``).

``decorator`` inserts an attribute line above the declaration at the
declaration's own indentation; the model passes the attribute text
without brackets (e.g. ``"Cache"``), and the transform wraps it.
"""

from __future__ import annotations

from tools.code.languages.base import LanguagePlugin
from tools.code.languages.newline import consume_eol, eol_join, line_ending

#: Default handler body: re-throw, so the wrap is behavior-preserving.
DEFAULT_CSHARP_HANDLER_BODY = "throw;"

#: Default catch parameter name for the C# ``try_except`` transform.
DEFAULT_CSHARP_CATCH_PARAM = "e"

#: Error message when ``except_clause`` (the catch parameter) is empty.
EMPTY_EXCEPT_CLAUSE_MESSAGE = (
    "except_clause must not be empty. For C#, except_clause maps to "
    "the catch parameter name, e.g. 'e' or 'ex'."
)

#: Error message when ``decorator`` is requested on a C# file that
#: does not support it (never shown: C# supports attributes).
DECORATOR_NOT_SUPPORTED_MESSAGE = (
    "Decorators are not supported in C#. Use code_edit_node to add "
    "wrapper logic manually."
)


class CSharpPlugin(LanguagePlugin):
    """C#: tree-sitter-c-sharp, Tree-sitter validation only."""

    def __init__(self):
        self.name = "C#"
        self.extension = ".cs"
        self.package = "tree_sitter_c_sharp"
        self.language_fn = "language"
        self.definition_types = (
            "method_declaration",
            "constructor_declaration",
            "class_declaration",
            "interface_declaration",
            "struct_declaration",
            "record_declaration",
        )
        self.kind_labels = (
            # ``class_declaration`` is listed first so the 'class'
            # label resolves to it; C# classes are the closest
            # analogue to a class. ``interface_declaration`` and
            # ``struct_declaration`` also carry the 'class' label
            # (they are type definitions the tools address), while
            # ``record_declaration`` has no friendly label (not in
            # ``kind_labels``) but is a definition for search/handle
            # purposes.
            ("class_declaration", "class"),
            ("interface_declaration", "class"),
            ("struct_declaration", "class"),
            ("method_declaration", "method"),
            ("constructor_declaration", "method"),
        )

    def queries(self) -> dict:
        """Return the curated ``.cs`` S-expression queries."""
        return {
            "long_function": (
                "(method_declaration "
                "  name: (identifier) @name "
                "  body: (block) @body)"
            ),
            "bare_except": "(catch_clause) @exc",
            "todo_comment": "(comment) @comment",
        }

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Wrap ``node``'s body in ``try { ... } catch (<param>) { ... }``.

        ``param`` is the catch parameter name (default ``"e"``).
        The default handler body re-throws (``throw;``), so the wrap is
        behavior-preserving unless the model edits the handler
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
        brace_col = block.end_point[1]
        indent = " " * (brace_col + 4)
        body_indent = " " * (brace_col + 8)
        # The replaced region spans the statements only: from the first
        # statement's start to the last statement's end. The block's
        # own end point includes the closing ``}``, which must NOT be
        # replaced (the wrapped text ends with the catch block's
        # ``}``).
        first_stmt = block.named_children[0]
        last_stmt = block.named_children[-1]
        lines = source.splitlines(keepends=True)

        def offset_of(row: int, col: int) -> int:
            return sum(len(line) for line in lines[:row]) + col

        # Splice at the start of the first statement's line (column 0):
        # the prefix then ends with the signature line's newline, so
        # ``try {`` lands exactly at the body's indentation. The
        # replaced region runs to the END of the last statement (NOT
        # the block's end, which includes the closing ``}``); the
        # wrapped text reproduces that ``}`` as the catch block's
        # closing ``}``.
        body_start = offset_of(first_stmt.start_point[0],
                             first_stmt.start_point[1])
        splice_at = offset_of(first_stmt.start_point[0], 0)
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
            f"{body_indent}{DEFAULT_CSHARP_HANDLER_BODY}{eol.decode('ascii')}"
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
        """C#'s ``except_clause`` maps to the catch parameter name."""
        return DEFAULT_CSHARP_CATCH_PARAM

    def empty_except_clause_message(self) -> str:
        """Actionable error for an empty ``except_clause``."""
        return EMPTY_EXCEPT_CLAUSE_MESSAGE

    def decorator_not_supported_message(self) -> str:
        """C# supports attributes, so this is never shown."""
        return DECORATOR_NOT_SUPPORTED_MESSAGE

    def try_except_label(self) -> str:
        """C#'s error-handling idiom."""
        return "try/catch"

    def except_clause_description(self) -> str:
        """One sentence describing C#'s ``except_clause``."""
        return (
            "For C#, except_clause is the catch parameter name, e.g. "
            "'e' (default 'e')."
        )

    def supports_decorator(self) -> bool:
        """C# has attributes (``[Attr]`` above declarations)."""
        return True

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Insert ``decorator`` (an attribute) above ``node``.

        The model passes the attribute text without brackets (e.g.
        ``"Cache"``); the transform wraps it in ``[...]`` and inserts
        the line at the node's own indentation. Returns the new source
        bytes. Raises ``ValueError`` when the node already has an
        attribute list (v1 does not stack attributes).
        """
        decorator = decorator.strip()
        if not decorator:
            raise ValueError(
                "decorator must not be empty. Pass the attribute text, "
                "e.g. 'Cache' (without brackets)."
            )
        if decorator.startswith("["):
            decorator = decorator[1:]
            if decorator.endswith("]"):
                decorator = decorator[:-1].strip()
        if not decorator:
            raise ValueError(
                "decorator must not be empty after stripping brackets. "
                "Pass the attribute text, e.g. 'Cache'."
            )
        # v1 does not stack attributes: the grammar attaches an
        # ``attribute_list`` as a CHILD of the declaration node (it is
        # not a sibling), so check the declaration's own children.
        if any(c.type == "attribute_list" for c in node.children):
            raise ValueError(
                "The node already has an attribute. code_wrap_node does "
                "not stack attributes in v1; use code_edit_node to "
                "replace the whole node with the attribute included."
            )
        indent = " " * node.start_point[1]
        lines = source.splitlines(keepends=True)
        insert_at = sum(len(line) for line in lines[:node.start_point[0]])
        eol = line_ending(source).decode("ascii")
        new_line = f"{indent}[{decorator}]{eol}"
        return source[:insert_at] + new_line.encode() + source[insert_at:]

    def validate_transform(self, source: bytes) -> list:
        """Validate transformed C# source.

        Returns a list of ``(line, message)`` pairs: Tree-sitter parse
        errors only (no stdlib AST validation for C#).
        """
        from tools.code.ts_adapter import parse_errors, parse_source

        return parse_errors(parse_source(source, self))


PLUGIN = CSharpPlugin()
