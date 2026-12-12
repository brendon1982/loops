"""Tree-sitter adapter: the ONLY module that imports ``tree_sitter``.

Thin wrappers over the tree-sitter Python API (0.27.x):

* ``parse_file(path)`` -- read bytes as UTF-8 and parse.
* ``parse_source(source, language)`` -- parse bytes with a given language.
* ``query_nodes(tree, query_string)`` -- run a query via ``QueryCursor``
  (in 0.27 ``Query`` has no ``.matches()``/``.exec()``; go through
  ``QueryCursor(q).matches(node)``).
* ``node_text(node)``, ``node_range(node)``, ``node_kind(node)``.
* ``parse_errors(tree)`` -- syntax-error locations for error tolerance.
* ``resolve_handle(path, node_type, qualified_name)`` -- node handle
  resolution (see the ``tools.code`` package docstring for the scheme).

Tree-sitter is a hard requirement: if it cannot be imported, this module
fails loudly with a clear message rather than degrading silently.
"""

import importlib
from pathlib import Path

try:
    import tree_sitter
    from tree_sitter import Language, Parser, Query, QueryCursor
except ImportError as exc:  # pragma: no cover - environment failure
    raise ImportError(
        "Tree-sitter is required by the code tools. "
        "Run: pip install -r requirements.txt"
    ) from exc

from tools.code.ts_languages import language_for_path

#: Cache of ``Language`` objects keyed by language package name.
_LANGUAGES = {}


class MissingLanguagePackageError(Exception):
    """Raised when a plugin's ``tree_sitter_*`` package is not installed.

    Language packages are imported lazily (goal 61): the import happens
    the first time a parser for the language is created, not at plugin
    registration time. When the import fails, this error carries the
    actionable "pip install" message instead of a raw ImportError.
    """

    def __init__(self, extension: str, package: str):
        self.extension = extension
        self.package = package
        super().__init__(
            f"Language support for {extension} requires {package}. "
            f"Install it with: pip install {package}"
        )


def _language_for_spec(spec):
    """Return (and memoize) the ``Language`` for a ``LanguagePlugin``.

    The plugin's ``package`` is imported lazily here (first use, not at
    registration time); a missing package raises
    ``MissingLanguagePackageError`` with an actionable message.
    """
    lang = _LANGUAGES.get(spec.package)
    if lang is None:
        try:
            module = importlib.import_module(spec.package)
        except ImportError as exc:
            raise MissingLanguagePackageError(
                getattr(spec, "extension", ""), spec.package) from exc
        lang = Language(getattr(module, spec.language_fn)())
        _LANGUAGES[spec.package] = lang
    return lang


def _parser_for_path(path):
    """Return a ``Parser`` configured for the language of ``path``."""
    spec = language_for_path(path)
    parser = Parser(_language_for_spec(spec))
    return parser


def parse_file(path, spec=None):
    """Read ``path`` as UTF-8 bytes and parse it.

    ``spec`` (the ``LanguagePlugin`` for the file) is optional; when
    given, the tree is parsed with that plugin's language instead of
    the global registry lookup (workspace-scoped parsing, goal 61).

    Returns:
        tree_sitter.Tree
    """
    path = Path(path)
    source = path.read_bytes()
    if spec is None:
        spec = language_for_path(path)
    return parse_source(source, spec)


def parse_source(source, language):
    """Parse ``source`` (bytes) with ``language``.

    ``language`` may be a ``LanguagePlugin`` (from the plugin registry)
    or a ``tree_sitter.Language``.

    Returns:
        tree_sitter.Tree
    """
    if isinstance(language, Language):
        lang = language
    else:
        lang = _language_for_spec(language)
    parser = Parser(lang)
    if isinstance(source, str):
        source = source.encode("utf-8")
    return parser.parse(source)


def query_nodes(tree, query_string):
    """Run ``query_string`` against ``tree`` and return the matches.

    Returns:
        A list of ``(match_index, captures)`` tuples, where ``captures``
        maps capture names to lists of nodes. This mirrors
        ``QueryCursor.matches`` in tree-sitter 0.27.
    """
    lang = tree.language
    query = Query(lang, query_string)
    cursor = QueryCursor(query)
    return cursor.matches(tree.root_node)


def node_text(node) -> str:
    """Return the source text of ``node`` decoded as UTF-8."""
    return node.text.decode("utf-8")


def node_range(node):
    """Return ``(start_line, end_line)`` for ``node``, 1-based inclusive.

    ``end_line`` is the line of the node's last character. For nodes
    ending exactly at a newline, the newline belongs to the previous
    line (matching editor conventions).
    """
    start_row, start_col = node.start_point
    end_row, end_col = node.end_point
    if end_col == 0 and end_row > start_row:
        end_row -= 1
    return start_row + 1, end_row + 1


def node_kind(node) -> str:
    """Return the node's type name, e.g. ``"function_definition"``."""
    return node.type


def parse_errors(tree):
    """Return syntax errors in ``tree`` as a list of ``(line, message)``.

    ``line`` is 1-based. Each ERROR/MISSING node yields one entry. The
    message includes the node's source text (truncated) when available.
    """
    results = []
    stack = list(tree.root_node.children)
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            line = node.start_point[0] + 1
            if node.is_missing:
                message = f"missing {node.type} near line {line}"
            else:
                text = node.text.decode("utf-8", errors="replace")
                snippet = text.strip().replace("\n", " ")
                if len(snippet) > 40:
                    snippet = snippet[:37] + "..."
                message = f"syntax error near line {line}"
                if snippet:
                    message += f": {snippet!r}"
            results.append((line, message))
        stack.extend(node.children)
    results.sort(key=lambda item: item[0])
    return results


# ---------------------------------------------------------------------------
# Node handle resolution
# ---------------------------------------------------------------------------


class HandleResolutionError(Exception):
    """Raised when a node handle cannot be resolved.

    Attributes:
        message: Human-readable explanation.
        available: Sorted list of handles that DO exist in the file,
            as ``"node_type::qualified_name"`` strings.
    """

    def __init__(self, message, available=None):
        self.available = list(available or [])
        if self.available:
            listing = "\n".join(f"  {h}" for h in self.available)
            message = f"{message}\nAvailable handles:\n{listing}"
        super().__init__(message)


def _definition_name(node):
    """Return the simple name of a definition node, or None.

    Go's ``type_declaration`` has no ``name`` field of its own: the
    name lives on the nested ``type_spec`` child, so descend into it
    before giving up.
    """
    name_node = node.child_by_field_name("name")
    if name_node is None and node.type == "type_declaration":
        for child in node.named_children:
            if child.type == "type_spec":
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    break
    if name_node is None:
        return None
    return node_text(name_node)


def _receiver_type(node):
    """Return the receiver type name of a Go method, or None."""
    if node.type != "method_declaration":
        return None
    receiver = node.child_by_field_name("receiver")
    if receiver is None:
        return None
    for param in receiver.named_children:
        type_node = param.child_by_field_name("type")
        if type_node is not None:
            return node_text(type_node)
    return None


def _qualified_name(node, definition_types):
    """Build the ``::``-joined chain of enclosing definition names.

    Go methods are prefixed with their receiver type (e.g.
    ``Greeter::Greet``), since Go has no enclosing class to nest them
    in.
    """
    parts = []
    current = node
    while current is not None:
        if current.type in definition_types:
            name = _definition_name(current)
            if name is not None:
                parts.append(name)
            if current.type == "method_declaration":
                recv = _receiver_type(current)
                if recv is not None:
                    parts.append(recv)
        current = current.parent
    return "::".join(reversed(parts))


def _iter_definitions(root, definition_types):
    """Yield every definition node in the tree, in source order."""
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type in definition_types:
            yield node
        stack.extend(node.children)


def _all_handles(tree, definition_types):
    """Return the sorted list of ``"node_type::qualified_name"`` handles."""
    handles = set()
    for node in _iter_definitions(tree.root_node, definition_types):
        name = _definition_name(node)
        if name is None:
            continue
        qual = _qualified_name(node, definition_types)
        handles.add(f"{node.type}::{qual}")
    return sorted(handles)


def resolve_handle(path, node_type, qualified_name):
    """Resolve a node handle against a freshly-read file.

    Args:
        path: Filesystem path of the file.
        node_type: Tree-sitter node type, e.g. ``"function_definition"``.
        qualified_name: ``::``-joined chain of enclosing definition
            names, e.g. ``"SchedulerService::run"``.

    Returns:
        The matching ``tree_sitter.Node``.

    Raises:
        HandleResolutionError: if the handle does not resolve (the error
            lists the handles that DO exist) or if it is ambiguous
            (duplicate names in one scope).
    """
    tree = parse_file(path)
    spec = language_for_path(path)
    definition_types = spec.definition_types

    matches = []
    for node in _iter_definitions(tree.root_node, definition_types):
        if node.type != node_type:
            continue
        if _qualified_name(node, definition_types) == qualified_name:
            matches.append(node)

    if not matches:
        raise HandleResolutionError(
            f"Handle does not resolve: ({path!r}, {node_type!r}, "
            f"{qualified_name!r}).",
            available=_all_handles(tree, definition_types),
        )
    if len(matches) > 1:
        raise HandleResolutionError(
            f"Ambiguous handle: {node_type!r} {qualified_name!r} matches "
            f"{len(matches)} nodes in {path}. Duplicate names in one "
            f"scope are not allowed; refusing to guess."
        )
    return matches[0]
