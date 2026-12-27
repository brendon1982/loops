"""The Tree-sitter code tool surface (the agent-facing tool modules).

The six ``code_*`` tools the agent calls, one module each:

- ``code_outline.py`` — ``code_outline``: the structural map of a file.
- ``code_symbol_at.py`` — ``code_symbol_at``: the definition containing
  a line (stack-trace triage).
- ``code_search_def.py`` — ``code_search_def``: find a definition by
  exact name.
- ``code_search_node.py`` — ``code_search_node``: search code by shape.
- ``code_edit_node.py`` — ``code_edit_node``: replace a whole
  syntactic unit.
- ``code_wrap_node.py`` — ``code_wrap_node``: structural transform of
  a function/method body.

The parsing internals they share (the Tree-sitter adapters, language
plugins, query files) live in the sibling ``tools/code/`` package; this
package is the tool layer, ``tools/code/`` is the engine. ``tools/
core/code_dispatch.py`` routes the tool names to these modules.
"""
