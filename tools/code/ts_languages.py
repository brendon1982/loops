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
    """

    extension: str
    package: str
    language_fn: str
    definition_types: tuple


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
}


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
