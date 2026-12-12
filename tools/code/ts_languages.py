"""Language registry: file extension -> language knowledge.

Thin compatibility layer over the ``tools.code.languages`` plugin
registry (goal 59). All language-specific knowledge now lives in the
plugins (``tools/code/languages/python.py``,
``tools/code/languages/javascript.py``); this module keeps the old
names (``LANGUAGES``, ``LanguageSpec``, ``language_for_path``,
``spec_for_path``, ``supported_extensions_text``) working so existing
tool code does not break. ``LanguageSpec`` is a type alias for
``LanguagePlugin`` -- the registry values ARE plugin instances.

``language_for_path(path)`` returns a plugin and raises
``UnsupportedLanguageError`` (with a clear message) for unknown
extensions.
"""

from pathlib import Path

from tools.code.languages import (
    PLUGINS,
    LanguagePlugin,
    plugin_for_path,
    supported_extensions,
)


class UnsupportedLanguageError(Exception):
    """Raised when no language is registered for a file extension."""


#: ``LanguageSpec`` is now a ``LanguagePlugin`` (type alias kept for
#: existing annotations and imports).
LanguageSpec = LanguagePlugin

#: Registry keyed by lowercase file extension, built from the plugin
#: registry. Values are ``LanguagePlugin`` instances.
LANGUAGES = PLUGINS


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
    return ", ".join(supported_extensions())


def language_for_path(path) -> LanguageSpec:
    """Return the plugin for ``path``.

    Raises:
        UnsupportedLanguageError: if the file extension is not registered.
    """
    ext = Path(path).suffix.lower()
    spec = plugin_for_path(path)
    if spec is None:
        supported = supported_extensions_text()
        raise UnsupportedLanguageError(
            f"No language registered for extension {ext!r} "
            f"(file: {path}). Supported extensions: {supported}."
        )
    return spec
