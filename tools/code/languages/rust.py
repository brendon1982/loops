"""Rust language plugin: all Rust-specific knowledge for the code tools.

Rust's grammar differs from the other registered languages in the
ways that matter here: there is no try/catch idiom (error handling is
the ``Result`` type plus the ``?`` operator), no decorators, and
definitions are not nested inside classes -- ``impl`` blocks associate
methods with a type but the functions are their own top-level
definitions.

Error handling
--------------
Rust has no try/catch. ``wrap_try_except`` raises ``NotImplementedError``
pointing at the idiomatic alternatives: returning ``Result`` and using
the ``?`` operator, or ``unwrap``/``expect`` at deliberate panic sites.
"""

from __future__ import annotations

from tools.code.languages.base import LanguagePlugin

#: Error message when ``try_except`` is requested on a Rust file.
TRY_EXCEPT_NOT_SUPPORTED_MESSAGE = (
    "Rust has no try/catch idiom. Use the idiomatic alternatives: "
    "return Result<T, E> and propagate errors with the '?' operator, or "
    "unwrap()/expect() at deliberate panic sites. code_wrap_node cannot "
    "rewrite error handling for Rust; use code_edit_node to rewrite the "
    "function."
)

#: Error message when ``decorator`` is requested on a Rust file.
DECORATOR_NOT_SUPPORTED_MESSAGE = (
    "Rust has no decorators. Use code_edit_node to add wrapper logic "
    "manually."
)


class RustPlugin(LanguagePlugin):
    """Rust: tree-sitter-rust, Tree-sitter validation only."""

    def __init__(self):
        self.name = "Rust"
        self.extension = ".rs"
        self.package = "tree_sitter_rust"
        self.language_fn = "language"
        self.definition_types = (
            "function_item",
            "impl_item",
            "struct_item",
            "enum_item",
            "trait_item",
            "mod_item",
        )
        self.kind_labels = (
            # ``impl_item``/``struct_item``/``trait_item`` are listed
            # first so the 'class' label resolves to them; Rust types
            # are the closest analogue to a class. ``enum_item`` and
            # ``mod_item`` have no friendly label (they are not
            # class-like units the tools address), so they appear in
            # ``definition_types`` (search/handle resolution) but not
            # here (outline/labeling).
            ("impl_item", "class"),
            ("struct_item", "class"),
            ("trait_item", "class"),
            ("function_item", "function"),
        )

    def queries(self) -> dict:
        """Return the curated ``.rs`` S-expression queries.

        ``bare_except`` is omitted: Rust has no except/catch clauses.
        ``class_inheriting`` is omitted: Rust traits compose via
        supertraits, which have no single named base to match.
        """
        return {
            "long_function": (
                "(function_item "
                "  name: (identifier) @name "
                "  body: (block) @body)"
            ),
            # Rust comments are ``line_comment`` and ``block_comment``;
            # the grammar has no generic ``comment`` node type.
            "todo_comment": (
                "[(line_comment) @comment (block_comment) @comment]"
            ),
        }

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Not supported: Rust has no try/catch idiom.

        Raises ``NotImplementedError`` with an actionable message
        naming the idiomatic alternatives (``Result`` + ``?``).
        """
        raise NotImplementedError(TRY_EXCEPT_NOT_SUPPORTED_MESSAGE)

    def default_except_clause(self) -> str:
        """Rust has no ``except_clause`` concept (no try/catch)."""
        raise NotImplementedError(TRY_EXCEPT_NOT_SUPPORTED_MESSAGE)

    def empty_except_clause_message(self) -> str:
        """Actionable error for an empty ``except_clause``."""
        raise NotImplementedError(TRY_EXCEPT_NOT_SUPPORTED_MESSAGE)

    def decorator_not_supported_message(self) -> str:
        """Actionable error for ``decorator`` on a Rust file."""
        return DECORATOR_NOT_SUPPORTED_MESSAGE

    def try_except_label(self) -> str:
        """Rust has no try/catch; the label names the alternative."""
        return "no try/catch"

    def except_clause_description(self) -> str:
        """One sentence describing Rust's ``except_clause``."""
        return (
            "Rust has no try/catch; use Result and the '?' operator "
            "instead of except_clause."
        )

    def supports_decorator(self) -> bool:
        """Rust has no decorators/attributes."""
        return False

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Not supported: Rust has no decorators.

        The caller only invokes this when ``supports_decorator()``
        returns ``True``; this raises a clear error if it is ever
        called anyway.
        """
        raise NotImplementedError(DECORATOR_NOT_SUPPORTED_MESSAGE)

    def validate_transform(self, source: bytes) -> list:
        """Validate transformed Rust source.

        Returns a list of ``(line, message)`` pairs: Tree-sitter parse
        errors only (no stdlib AST validation for Rust).
        """
        from tools.code.ts_adapter import parse_errors, parse_source

        return parse_errors(parse_source(source, self))


PLUGIN = RustPlugin()
