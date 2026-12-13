"""The ``LanguagePlugin`` protocol: everything the code tools need to
know about one language.

A plugin is a plain class (not an ABC) holding data attributes plus
methods for the transforms and validation the code tools apply. The
protocol is documented here but NOT enforced at runtime: a plugin that
does not implement a method gets a clear ``AttributeError``/``NotImplementedError``
when the tool calls it, which is friendlier than an abstract-class
instantiation failure at import time.

Attributes
----------
``name``
    Human-readable language name, e.g. ``"Python"``.
``extension``
    File extension including the dot, e.g. ``".py"``.
``package``
    Importable language package, e.g. ``"tree_sitter_python"``.
``language_fn``
    Name of the callable inside ``package`` that returns the raw
    language pointer, e.g. ``"language"``.
``definition_types``
    Tree-sitter node types that count as "definitions" for
    outline/qualified-name purposes.
``kind_labels``
    ``(node_type, friendly_label)`` pairs used by ``code_outline`` /
    ``code_symbol_at`` (e.g. ``("class_definition", "class")``).

Methods
-------
``queries()``
    ``{kind: s_expression}`` for the curated query kinds; kinds with
    no entry for this language are omitted (the caller skips the file
    silently for that kind).
``wrap_try_except(source, node, param)``
    Wrap a function body in the language's error-handling idiom
    (Python: ``try/except``; JS: ``try/catch``). Languages without a
    try/catch idiom raise ``NotImplementedError`` with a clear message.
``supports_decorator()``
    Whether this language has decorators/attributes.
``wrap_decorator(source, node, decorator)``
    Add a decorator/attribute above the definition. Only called when
    ``supports_decorator()`` returns ``True``.
``validate_transform(source)``
    Post-transform validation. Returns a list of ``(line, message)``
    pairs. Python additionally runs ``ast.parse`` (catches indentation
    errors Tree-sitter misses); other languages report Tree-sitter
    parse errors only.
``default_except_clause()``
    Default ``except_clause`` value for ``wrap_try_except`` (Python:
    ``"Exception"``; JS: the catch parameter name ``"e"``).
``empty_except_clause_message()``
    Actionable error message when ``except_clause`` is empty.
``decorator_not_supported_message()``
    Actionable error message when ``decorator`` is requested on a
    language without decorators.
``try_except_label()``
    The idiom name used in the tool's summary line (``"try/except"``
    or ``"try/catch"``).
``except_clause_description()``
    One sentence describing what ``except_clause`` means for this
    language, for use in tool descriptions.
"""


class LanguagePlugin:
    """Everything the code tools need to know about one language.

    Subclasses set the data attributes in ``__init__`` and implement
    the methods below. See the module docstring for the full protocol.
    """

    #: Human-readable language name, e.g. ``"Python"``.
    name: str
    #: File extension including the dot, e.g. ``".py"``.
    extension: str
    #: Importable language package, e.g. ``"tree_sitter_python"``.
    package: str
    #: Name of the callable inside ``package`` returning the language.
    language_fn: str
    #: Tree-sitter node types that count as definitions.
    definition_types: tuple
    #: ``(node_type, friendly_label)`` pairs for kind labels.
    kind_labels: tuple

    def queries(self) -> dict:
        """Return ``{kind: s_expression}`` for the curated query kinds.

        Kinds with no entry for this language are omitted (the caller
        skips the file silently for that kind).
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement queries()."
        )

    def wrap_try_except(self, source: bytes, node, param: str) -> bytes:
        """Wrap a function body in the language's error-handling idiom.

        For Python: ``try/except``. For JS: ``try/catch``. For
        languages without try/catch (e.g. Rust): raise
        ``NotImplementedError`` with a clear message.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement wrap_try_except()."
        )

    def supports_decorator(self) -> bool:
        """Whether this language has decorators/attributes."""
        raise NotImplementedError(
            f"{type(self).__name__} does not implement supports_decorator()."
        )

    def wrap_decorator(self, source: bytes, node, decorator: str) -> bytes:
        """Add a decorator/attribute above the definition.

        Only called when ``supports_decorator()`` returns ``True``.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement wrap_decorator()."
        )

    def validate_transform(self, source: bytes) -> list:
        """Post-transform validation. Returns a list of ``(line, message)``.

        For Python: also run ``ast.parse`` (catches indentation errors
        Tree-sitter misses). For other languages: Tree-sitter parse
        errors only.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement validate_transform()."
        )

    def default_except_clause(self) -> str:
        """Return the default ``except_clause`` for ``wrap_try_except``.

        Python returns an exception type (``"Exception"``); JS returns
        the catch parameter name (``"e"``).
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement "
            f"default_except_clause()."
        )

    def empty_except_clause_message(self) -> str:
        """Return the error message for an empty ``except_clause``."""
        raise NotImplementedError(
            f"{type(self).__name__} does not implement "
            f"empty_except_clause_message()."
        )

    def decorator_not_supported_message(self) -> str:
        """Return the error message for ``decorator`` on this language."""
        raise NotImplementedError(
            f"{type(self).__name__} does not implement "
            f"decorator_not_supported_message()."
        )

    def try_except_label(self) -> str:
        """Return the error-handling idiom name (``try/except`` or
        ``try/catch``) used in the tool's summary line."""
        raise NotImplementedError(
            f"{type(self).__name__} does not implement try_except_label()."
        )

    def except_clause_description(self) -> str:
        """Return one sentence describing what ``except_clause`` means
        for this language, for use in tool descriptions.

        Python: an exception type; JavaScript: the catch parameter
        name; Go: the recovered value's name.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not implement "
            f"except_clause_description()."
        )
