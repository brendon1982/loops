"""Language lookup: thin re-exports from the plugin registry.

All language knowledge lives in the ``tools.code.languages`` plugin
registry (goal 59); this module only re-exports the lookup helpers
the code tools use (``language_for_path``, ``spec_for_path``,
``supported_extensions_text``) plus ``UnsupportedLanguageError`` for
backward compatibility. ``language_for_path(path)`` returns a
``LanguagePlugin`` and raises ``UnsupportedLanguageError`` (with a
clear message) for unknown extensions.
"""

from pathlib import Path

from tools.code.languages import (
    PLUGINS,
    plugin_for_extension,
    plugin_for_path,
    supported_extensions,
)
from tools.code.languages.base import LanguagePlugin

__all__ = [
    "PLUGINS",
    "LanguagePlugin",
    "UnsupportedLanguageError",
    "language_for_path",
    "plugin_for_extension",
    "plugin_for_path",
    "spec_for_path",
    "supported_extensions",
    "supported_extensions_text",
]


class UnsupportedLanguageError(Exception):
    """Raised when no language is registered for a file extension."""


def language_for_path(path) -> LanguagePlugin:
    """Return the plugin for ``path``.

    Raises:
        UnsupportedLanguageError: if the file extension is not registered.
    """
    plugin = plugin_for_path(path)
    if plugin is None:
        ext = Path(path).suffix.lower()
        supported = supported_extensions_text()
        raise UnsupportedLanguageError(
            f"No language registered for extension {ext!r} "
            f"(file: {path}). Supported extensions: {supported}."
        )
    return plugin


def spec_for_path(path):
    """Return the plugin for ``path``, or None if unregistered.

    Unlike ``language_for_path`` this never raises; callers that need
    to skip files of unknown extensions (e.g. workspace-wide walks)
    use this instead.
    """
    return plugin_for_path(path)


def supported_extensions_text() -> str:
    """Return the comma-joined list of registered extensions.

    Used in "unsupported file type" error messages so the list always
    reflects the registry (never a hardcoded extension).
    """
    return ", ".join(sorted(supported_extensions()))
