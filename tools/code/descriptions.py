"""Description fragments composed from the language plugin registry.

The code tools' descriptions are built at import time from ``PLUGINS``
(the explicit registry list in ``tools.code.languages``). This module
holds the composition helpers so each tool module stays focused on its
own behavior. Everything here is pure data: no I/O, no parsing, safe
to call at import time.
"""

from tools.code.languages import PLUGINS


def _distinct_plugins():
    """Return the registered plugins, one per plugin instance.

    The registry is keyed by extension, so a plugin registered under
    two extensions (C#: ``.cs`` and ``.csx``) appears twice in
    ``PLUGINS.values()``; every display fragment below must count it
    once.
    """
    seen = []
    for plugin in PLUGINS.values():
        if not any(plugin is other for other in seen):
            seen.append(plugin)
    return seen


def supported_languages_text() -> str:
    """Return the comma-joined display names of all registered languages.

    Example: "Python, JavaScript, Go, Rust, C#" (order follows the
    PLUGINS dict insertion order, which is the explicit list in the
    registry module).
    """
    seen = []
    for plugin in _distinct_plugins():
        if plugin.name not in seen:
            seen.append(plugin.name)
    return ", ".join(seen)


def try_except_idiom_text() -> str:
    """Return the per-language error-handling idioms, e.g.

    "try/except for Python, try/catch for JavaScript, defer/recover
    for Go".
    """
    return ", ".join(
        f"{plugin.try_except_label()} for {plugin.name}"
        for plugin in _distinct_plugins()
    )


def except_clause_text() -> str:
    """Return one sentence per language describing ``except_clause``,
    joined with spaces (each plugin's ``except_clause_description()``
    is a complete sentence).
    """
    return " ".join(
        plugin.except_clause_description()
        for plugin in _distinct_plugins()
    )


def decorator_support_text() -> str:
    """Return which languages support the ``decorator`` transform.

    Example: "supported for Python only" when one language supports
    decorators, or "supported for Python and JavaScript" for several.
    """
    names = [
        plugin.name for plugin in _distinct_plugins()
        if plugin.supports_decorator()
    ]
    if not names:
        return "not supported for any registered language"
    if len(names) == 1:
        return f"supported for {names[0]} only"
    if len(names) == 2:
        return f"supported for {names[0]} and {names[1]}"
    return "supported for " + ", ".join(names[:-1]) + f" and {names[-1]}"


__all__ = [
    "decorator_support_text",
    "except_clause_text",
    "supported_languages_text",
    "try_except_idiom_text",
]
