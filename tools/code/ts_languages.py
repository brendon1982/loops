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
    WorkspaceLanguageRegistry,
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
    "unsupported_language_message",
    "workspace_registry_for",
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


def workspace_registry_for(workspace, extensions=None) -> WorkspaceLanguageRegistry:
    """Build the :class:`WorkspaceLanguageRegistry` for ``workspace``.

    ``extensions`` is the ``codeToolsWorkspaceLanguages`` setting value;
    ``None`` means every registered plugin is available.
    """
    return WorkspaceLanguageRegistry(workspace, extensions)


def unsupported_language_message(tool_name: str, ext: str,
                                 registry=None, hint: str = "") -> str:
    """Return the workspace-aware "unsupported file type" error message.

    ``registry`` (a :class:`WorkspaceLanguageRegistry`) scopes the
    listed extensions to the workspace the tool ran in; ``None`` falls
    back to the global registry. ``hint`` is the tool-specific next
    step (e.g. "Use read_file for other file types.").
    """
    ext = ext if ext.startswith(".") else "." + ext
    if registry is not None:
        supported = registry.supported_extensions_text()
        if registry.is_registered(ext):
            # Registered globally but not enabled in this workspace.
            enable = (
                f"Add {ext} to codeToolsWorkspaceLanguages in settings, "
                f"or install the language's tree-sitter package."
            )
        else:
            # Not registered at all: the workspace list cannot help.
            enable = (
                f"No language plugin is registered for {ext}. Register "
                f"one in tools/code/languages, or install the language's "
                f"tree-sitter package."
            )
    else:
        supported = supported_extensions_text()
        enable = (
            f"No language plugin is registered for {ext}. Register one "
            f"in tools/code/languages, or install the language's "
            f"tree-sitter package."
        )
    return (
        f"error: Unsupported file type '{ext}'. {tool_name} supports: "
        f"{supported}. {enable} {hint}"
    ).strip()
