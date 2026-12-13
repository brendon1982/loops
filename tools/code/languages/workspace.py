"""Workspace-scoped language registry.

A :class:`WorkspaceLanguageRegistry` scopes the global plugin registry
(``tools.code.languages.PLUGINS``) to one workspace: it exposes only
the extensions the workspace allows (the ``codeToolsWorkspaceLanguages``
setting, defaulting to every registered plugin) and resolves plugins
for paths within that workspace.

The registry is deliberately thin: plugin lookup still delegates to
the global registry, so a workspace can only restrict, never extend,
the set of languages. Workspace-wide searches iterate
``supported_extensions()`` (the workspace's extensions, not the global
list) so a restricted workspace never walks files it cannot parse.

Lazy loading note: constructing a registry never imports any
``tree_sitter_*`` package. The plugin's ``package`` attribute is only
imported when a parser is first created (``ts_adapter``), so a
workspace that never touches ``.rs`` never pays for tree-sitter-rust.
"""

from pathlib import Path

from tools.code.languages.base import LanguagePlugin


def _normalize_extension(ext: str) -> str:
    """Normalize one extension entry to lowercase with a leading dot."""
    ext = str(ext).strip().lower()
    if not ext:
        raise ValueError("extension entries must not be empty")
    if not ext.startswith("."):
        ext = "." + ext
    return ext


def default_extensions() -> list:
    """Return the sorted list of every globally registered extension."""
    from tools.code.languages import PLUGINS
    return sorted(PLUGINS)


class WorkspaceLanguageRegistry:
    """The language plugins available in one workspace.

    ``extensions`` is the list of allowed extensions (each with or
    without a leading dot, case-insensitive). ``None`` means "every
    registered plugin" -- the default for the ``codeToolsWorkspaceLanguages``
    setting. Unknown extensions (registered globally but not in the
    list) are simply not available in this workspace.
    """

    def __init__(self, workspace: Path, extensions: list | None = None):
        # Imported lazily: ``tools.code.languages`` imports this module
        # at package init, so a top-level import would be circular.
        from tools.code.languages import PLUGINS, plugin_for_extension
        self.workspace = Path(workspace)
        if extensions is None:
            self._extensions = default_extensions()
        else:
            self._extensions = sorted(
                {_normalize_extension(ext) for ext in extensions})

    def plugin_for_path(self, path) -> LanguagePlugin | None:
        """Return the plugin for ``path``, respecting workspace config.

        Returns ``None`` when the extension is not registered at all
        or when the workspace does not allow it.
        """
        from tools.code.languages import plugin_for_extension
        plugin = plugin_for_extension(Path(path).suffix)
        if plugin is None:
            return None
        if plugin.extension not in self._extensions:
            return None
        return plugin

    def is_registered(self, ext: str) -> bool:
        """Whether ``ext`` is registered globally (even if not enabled).

        Used to distinguish "registered but disabled in this workspace"
        (the fix is the ``codeToolsWorkspaceLanguages`` setting) from
        "not registered at all" (the fix is a new plugin).
        """
        from tools.code.languages import plugin_for_extension
        return plugin_for_extension(_normalize_extension(ext)) is not None

    def plugin_for_extension(self, ext: str) -> LanguagePlugin | None:
        """Return the plugin for a file extension, or None."""
        return self.plugin_for_path(f"file{_normalize_extension(ext)}")

    def supported_extensions(self) -> list:
        """Return the sorted extensions available in this workspace."""
        return list(self._extensions)

    def supported_extensions_text(self) -> str:
        """Return the comma-joined list of this workspace's extensions."""
        return ", ".join(self._extensions)

    def supported_languages_text(self) -> str:
        """Return the comma-joined display names for this workspace's
        registered extensions (same ordering as ``supported_extensions()``).
        """
        from tools.code.languages import plugin_for_extension
        names = []
        for ext in self._extensions:
            plugin = plugin_for_extension(ext)
            if plugin is not None and plugin.name not in names:
                names.append(plugin.name)
        return ", ".join(names)

    def missing_package_message(self, ext: str, package: str) -> str:
        """Return the actionable error for a missing language package.

        Used when the plugin exists but its ``tree_sitter_*`` package
        is not installed: the message names the extension, the package,
        and the pip install command.
        """
        ext = _normalize_extension(ext)
        return (
            f"Language support for {ext} requires {package}. Install it "
            f"with: pip install {package}"
        )

    def __repr__(self):
        return (f"WorkspaceLanguageRegistry(workspace={str(self.workspace)!r}, "
                f"extensions={self._extensions!r})")


__all__ = [
    "WorkspaceLanguageRegistry",
    "default_extensions",
]
