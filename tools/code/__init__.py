"""Tree-sitter code tools foundation.

This package is the shared base for the ``code_*`` tools
(``code_outline``, ``code_search_def``, ``code_search_node``,
``code_symbol_at``, ``code_edit_node``, ``code_wrap_node``). It adds
no behavior of its own; later goals build each tool on top of it.

Modules
-------
``ts_adapter``
    The ONLY module that imports ``tree_sitter`` directly. Thin
    wrappers: ``parse_file``, ``parse_source``, ``query_nodes``,
    ``node_text``, ``node_range``, ``node_kind``, ``parse_errors``,
    and ``resolve_handle``.
``ts_cache``
    Parser/tree cache keyed by file path, invalidated when the file's
    mtime or size changes (``get_tree`` / ``invalidate``).
``ts_languages``
    Thin re-exports over the ``tools.code.languages`` plugin registry
    (``language_for_path`` / ``spec_for_path``).

Node handle scheme
------------------
A node handle is a tuple ``(path, node_type, qualified_name)``:

* ``path`` -- filesystem path of the file containing the node.
* ``node_type`` -- the Tree-sitter node type, e.g. ``"function_definition"``
  or ``"class_definition"``.
* ``qualified_name`` -- the ``::``-joined chain of enclosing definition
  names, e.g. ``"SchedulerService::run"`` for the method ``run`` of
  class ``SchedulerService``. Top-level definitions use just their own
  name, e.g. ``"helper"``.

Rules for ``resolve_handle(path, node_type, qualified_name)``:

* Handles resolve against a freshly-read file at call time; ranges are
  never cached across calls.
* If the handle does not resolve, a ``HandleResolutionError`` is raised
  whose message lists the handles that DO exist in the file, so the
  caller can self-correct.
* If two nodes share the same handle (duplicate names in one scope),
  resolution is rejected with an explicit ambiguity error. Never guess.

Tree-sitter is a hard requirement: importing this package without
``tree_sitter`` installed fails loudly with a clear message.
"""

from tools.code.ts_adapter import (
    HandleResolutionError,
    node_kind,
    node_range,
    node_text,
    parse_errors,
    parse_file,
    parse_source,
    query_nodes,
    resolve_handle,
)
from tools.code.ts_cache import get_tree, invalidate
from tools.code.ts_languages import language_for_path

__all__ = [
    "HandleResolutionError",
    "get_tree",
    "invalidate",
    "language_for_path",
    "node_kind",
    "node_range",
    "node_text",
    "parse_errors",
    "parse_file",
    "parse_source",
    "query_nodes",
    "resolve_handle",
]
