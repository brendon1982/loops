"""Language plugin registry.

Each language's knowledge (extension, tree-sitter package, definition
node types, kind labels, curated queries, transforms, validation)
hangs off a ``LanguagePlugin`` instance. The registry is an explicit
list (not auto-discovery) -- it's more predictable for a loop-built
codebase and avoids import-time side effects.

``plugin_for_path(path)`` / ``plugin_for_extension(ext)`` return the
plugin for a file path / extension, or ``None`` if unregistered.
"""

from pathlib import Path

from tools.code.languages.base import LanguagePlugin
from tools.code.languages.go import PLUGIN as GO
from tools.code.languages.javascript import PLUGIN as JAVASCRIPT
from tools.code.languages.python import PLUGIN as PYTHON
from tools.code.languages.workspace import (
    WorkspaceLanguageRegistry,
    default_extensions,
)

#: Registry keyed by lowercase file extension.
PLUGINS: dict = {
    p.extension: p for p in (PYTHON, JAVASCRIPT, GO)
}


def plugin_for_path(path) -> LanguagePlugin | None:
    """Return the plugin for ``path``, or None if unregistered."""
    return PLUGINS.get(Path(path).suffix.lower())


def plugin_for_extension(ext: str) -> LanguagePlugin | None:
    """Return the plugin for a file extension, or None."""
    return PLUGINS.get(ext.lower())


def supported_extensions() -> list:
    """Return the sorted list of registered extensions."""
    return sorted(PLUGINS)


def supported_languages_text() -> str:
    """Return the comma-joined display names of all registered languages.

    Example: "Python, JavaScript, Go" (order follows the PLUGINS dict
    insertion order, which is the explicit list in this module).
    """
    seen = []
    for plugin in PLUGINS.values():
        if plugin.name not in seen:
            seen.append(plugin.name)
    return ", ".join(seen)


__all__ = [
    "GO",
    "JAVASCRIPT",
    "PLUGINS",
    "PYTHON",
    "LanguagePlugin",
    "WorkspaceLanguageRegistry",
    "default_extensions",
    "plugin_for_extension",
    "plugin_for_path",
    "supported_extensions",
    "supported_languages_text",
]
