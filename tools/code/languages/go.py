"""Go language plugin: all Go-specific knowledge for the code tools.

This is the third language plugin, added to prove the
plugin architecture: Go's grammar differs from Python and JavaScript
in the ways that matter here -- Go has no exceptions (error handling
is ``if err != nil`` / ``defer recover()``), no decorators, and
methods are declared as ``func (recv Type) Name()`` rather than
nested inside a class.

Go error-handling idiom
-----------------------
Go has no try/catch. The closest structural equivalent is the
``defer func() { if r := recover(); r != nil { ... } }()`` pattern,
which recovers from a panic. ``wrap_try_except`` wraps the function
body in that idiom; the default handler body re-panics
(``panic(r)``), so the wrap is behavior-preserving unless the model
edits the handler afterwards. ``except_clause`` maps to the recovered
value's name (default ``"r"``).
"""

from __future__ import annotations

from tools.code.languages.base import LanguagePlugin
from tools.code.languages.newline import eol_join, line_ending

#: Default Go handler body: re-panic, so the wrap is behavior-preserving.
DEFAULT_GO_HANDLER_BODY = "panic({var})"

#: Default recovered-value name for the Go ``try_except`` transform.
DEFAULT_GO_RECOVER_VAR = "r"

#: Error message when ``except_clause`` (the recover variable) is empty.
EMPTY_EXCEPT_CLAUSE_MESSAGE = (
    "except_clause must not be empty. For Go, except_clause maps to "
    "the recovered value's name in the defer/recover idiom, e.g. 'r' "
    "or 'rec'."
)

#: Error message when ``decorator`` is requested on a Go file.
DECORATOR_NOT_SUPPORTED_MESSAGE = (
    "Decorators are not supported in Go. Use code_edit_node to add "
    "wrapper logic manually."
)


class GoPlugin(LanguagePlugin):
    """Go: tree-sitter-go, Tree-sitter validation only."""

    def __init__(self):
        self.name = "Go"
        self.extension = ".go"
        self.package = "tree_sitter_go"
        self.language_fn = "language"
        self.definition_types = (
            "function_declaration",
            "method_declaration",
            "type_declaration",
        )
        self.kind_labels = (
            # ``type_declaration`` is listed first so the 'class'
            # label resolves to it; Go structs are the closest
            # analogue to a class.
            ("type_declaration", "class"),
            ("function_declaration", "function"),
            ("method_declaration", "method"),
        )

    def queries(self) -> dict:
        """Return the curated ``.go`` S-expression queries.

        ``bare_except`` is omitted: Go has no except/catch clauses.
        ``class_inheriting`` is omitted: Go structs compose via
        embedding, which has no single named base to match.
        """
        return {
            "long_function": (
                "(function_declaration "
                "  name: (identifier) @name "
                "  body: (block) @body)"
            ),
            "todo_comment": "(comment) @comment",
        }

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Wrap ``node``'s body in Go's defer/recover idiom.

        Produces::

            defer func() {
                if <param> := recover(); <param> != nil {
                    panic(<param>)
                }
            }()

        ``param`` is the recovered value's name (default ``"r"``).
        The default handler body re-panics, so the wrap is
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
        # The body's ``block`` field contains a single unnamed
        # ``statement_list``; the statements are its children.
        stmt_list = block.named_children[0]
        statements = [c for c in stmt_list.children if c.is_named]
        if not statements:
            raise ValueError(
                "The node has no body statements to wrap. Use code_outline "
                "to inspect the node, or edit it with code_edit_node."
            )
        # The replaced region spans the whole block, from the
        # opening ``{`` to the closing ``}`` (inclusive). The block
        # is rebuilt from its statements, so this is the only
        # region that changes.
        first_stmt = statements[0]
        last_stmt = statements[-1]
        lines = source.splitlines(keepends=True)

        def offset_of(row: int, col: int) -> int:
            return sum(len(line) for line in lines[:row]) + col

        block_start = offset_of(block.start_point[0], block.start_point[1])
        # Tree-sitter's end point is exclusive of the last character
        # (the closing ``}``), so add 1 to include it.
        block_end = offset_of(block.end_point[0], block.end_point[1]) + 1
        body_text = source[
            offset_of(first_stmt.start_point[0], first_stmt.start_point[1]):
            offset_of(last_stmt.end_point[0], last_stmt.end_point[1])
        ].decode("utf-8")
        # The inserted text is built with the file's own line ending
        # so CRLF files do not gain a stray CR at the splice boundary.
        eol = line_ending(source)

        # Re-indent the body by one level. The first body line starts
        # at the first statement's column (no leading whitespace in
        # ``body_text``), so it gets its implicit original indent
        # (the first statement's column) plus one level; later lines
        # already carry their original indentation, so they shift by
        # exactly one level. Blank lines stay blank.
        body_lines = body_text.splitlines()
        reindented_lines = []
        for i, line in enumerate(body_lines):
            if not line.strip():
                reindented_lines.append(line)
            elif i == 0:
                reindented_lines.append(
                    " " * first_stmt.start_point[1] + "    " + line
                )
            else:
                reindented_lines.append("    " + line)
        reindented = eol_join(reindented_lines, eol) + eol.decode("ascii")

        # The defer line sits at the body's own indentation (the
        # column just past the opening ``{``); the wrapped body
        # shifts one level in from there.
        brace_col = block.start_point[1]
        indent = " " * (brace_col + 4)
        body_indent = " " * (brace_col + 8)
        inner_indent = " " * (brace_col + 12)
        wrapped = (
            f" {{{eol.decode('ascii')}"
            f"{indent}defer func() {{{eol.decode('ascii')}"
            f"{body_indent}if {param} := recover(); {param} != nil {{{eol.decode('ascii')}"
            f"{inner_indent}{DEFAULT_GO_HANDLER_BODY.format(var=param)}{eol.decode('ascii')}"
            f"{body_indent}}}{eol.decode('ascii')}"
            f"{indent}}}(){eol.decode('ascii')}"
            f"{reindented}"
            f"}}"
        )
        return source[:block_start] + wrapped.encode("utf-8") + source[block_end:]

    def default_except_clause(self) -> str:
        """Go's ``except_clause`` maps to the recovered value's name."""
        return DEFAULT_GO_RECOVER_VAR

    def empty_except_clause_message(self) -> str:
        """Actionable error for an empty ``except_clause``."""
        return EMPTY_EXCEPT_CLAUSE_MESSAGE

    def decorator_not_supported_message(self) -> str:
        """Actionable error for ``decorator`` on a Go file."""
        return DECORATOR_NOT_SUPPORTED_MESSAGE

    def try_except_label(self) -> str:
        """Go's error-handling idiom."""
        return "defer/recover"

    def except_clause_description(self) -> str:
        """One sentence describing Go's ``except_clause``."""
        return (
            "For Go, except_clause is the recovered value's name in the "
            "defer/recover idiom, e.g. 'r' (default 'r')."
        )

    def supports_decorator(self) -> bool:
        """Go has no decorators/attributes."""
        return False

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Not supported: Go has no decorators.

        The caller only invokes this when ``supports_decorator()``
        returns ``True``; this raises a clear error if it is ever
        called anyway.
        """
        raise NotImplementedError(DECORATOR_NOT_SUPPORTED_MESSAGE)

    def validate_transform(self, source: bytes) -> list:
        """Validate transformed Go source.

        Returns a list of ``(line, message)`` pairs: Tree-sitter parse
        errors only (Go has no stdlib AST validation hook here).
        """
        from tools.code.ts_adapter import parse_errors, parse_source

        return parse_errors(parse_source(source, self))


PLUGIN = GoPlugin()
