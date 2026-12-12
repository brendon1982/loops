"""Shared definition-walking helpers for the ``code_*`` tools.

Public helpers built on the foundation's node utilities:

* ``definition_name(node)`` -- the simple name of a definition node.
* ``qualified_name(node, definition_types)`` -- the ``::``-joined chain
  of enclosing definition names.
* ``iter_definitions(root, definition_types)`` -- yield every
  definition node in source order, unwrapping ``decorated_definition``
  nodes to their inner function/class so the decorator line is not
  double-counted.

Additive module: existing tools keep their own private copies; this
module is the shared home for new tools (``code_find_def`` and later).
"""

from tools.code.ts_adapter import node_text


def definition_name(node):
    """Return the simple name of a definition node, or None."""
    name_node = node.child_by_field_name("name")
    if name_node is None:
        return None
    return node_text(name_node)


def qualified_name(node, definition_types):
    """Build the ``::``-joined chain of enclosing definition names."""
    parts = []
    current = node
    while current is not None:
        if current.type in definition_types:
            name = definition_name(current)
            if name is not None:
                parts.append(name)
        current = current.parent
    return "::".join(reversed(parts))


def iter_definitions(root, definition_types):
    """Yield every definition node in the tree, in source order.

    Decorated definitions are unwrapped to their inner function/class
    so the decorator line is not double-counted.
    """
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "decorated_definition":
            inner = [
                child
                for child in node.children
                if child.type in ("function_definition", "class_definition")
            ]
            if len(inner) == 1:
                node = inner[0]
            else:
                stack.extend(node.children)
                continue
        if node.type in definition_types:
            yield node
        stack.extend(node.children)
