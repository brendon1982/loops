"""Language registry: file extension -> (language package, definition node types).

v1 covers ``.py`` only. Adding ``.js``, ``.html``, or ``.css`` later is a
one-line entry in ``LANGUAGES`` plus the corresponding language package
in ``requirements.txt``.

``language_for_path(path)`` returns a ``LanguageSpec`` and raises
``UnsupportedLanguageError`` (with a clear message) for unknown
extensions.
"""

from dataclasses import dataclass
from pathlib import Path


class UnsupportedLanguageError(Exception):
    """Raised when no language is registered for a file extension."""


@dataclass(frozen=True)
class LanguageSpec:
    """What the code tools need to know about one language.

    Attributes:
        extension: File extension including the dot, e.g. ``".py"``.
        package: Importable language package, e.g. ``"tree_sitter_python"``.
        language_fn: Name of the callable inside ``package`` that returns
            the raw language pointer, e.g. ``"language"``.
        definition_types: Tree-sitter node types that count as
            "definitions" for outline/qualified-name purposes.
        kind_labels: Map of tree-sitter node type to the friendly kind
            label used by ``code_outline`` / ``code_symbol_at`` (e.g.
            ``"class_definition" -> "class"``).
    """

    extension: str
    package: str
    language_fn: str
    definition_types: tuple
    kind_labels: tuple = (
        ("class_definition", "class"),
        ("function_definition", "function"),
    )


#: Registry keyed by lowercase file extension. Adding a language is a
#: one-line entry here (plus its package in requirements.txt).
LANGUAGES = {
    ".py": LanguageSpec(
        extension=".py",
        package="tree_sitter_python",
        language_fn="language",
        definition_types=(
            "function_definition",
            "class_definition",
            "decorated_definition",
        ),
    ),
    ".js": LanguageSpec(
        extension=".js",
        package="tree_sitter_javascript",
        language_fn="language",
        definition_types=(
            "function_declaration",
            "class_declaration",
            "method_definition",
            "arrow_function",
        ),
        kind_labels=(
            ("class_declaration", "class"),
            ("function_declaration", "function"),
            ("method_definition", "method"),
            # Arrow functions are listed last so the 'function'
            # node_type alias in code_edit_node resolves to
            # function_declaration (the first non-method label).
            ("arrow_function", "function"),
        ),
    ),
}


def spec_for_path(path):
    """Return the ``LanguageSpec`` for ``path``, or None if unregistered.

    Unlike ``language_for_path`` this never raises; callers that need
    to skip files of unknown extensions (e.g. workspace-wide walks)
    use this instead.
    """
    return LANGUAGES.get(Path(path).suffix.lower())


def supported_extensions_text() -> str:
    """Return the comma-joined list of registered extensions.

    Used in "unsupported file type" error messages so the list always
    reflects the registry (never a hardcoded extension).
    """
    return ", ".join(sorted(LANGUAGES))


def language_for_path(path) -> LanguageSpec:
    """Return the ``LanguageSpec`` for ``path``.

    Raises:
        UnsupportedLanguageError: if the file extension is not registered.
    """
    ext = Path(path).suffix.lower()
    spec = LANGUAGES.get(ext)
    if spec is None:
        supported = ", ".join(sorted(LANGUAGES))
        raise UnsupportedLanguageError(
            f"No language registered for extension {ext!r} "
            f"(file: {path}). Supported extensions: {supported}."
        )
    return spec
