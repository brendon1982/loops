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
module is the shared home for new tools (``code_search_def`` and later).
"""

from tools.code.ts_adapter import node_text


def definition_name(node):
    """Return the simple name of a definition node, or None.

    Some grammars keep the name off a ``name`` field: Go's
    ``type_declaration`` names live on the nested ``type_spec`` child,
    and Rust's ``impl_item`` names live on its ``type`` field. Both are
    handled here before giving up.
    """
    name_node = node.child_by_field_name("name")
    if name_node is None and node.type == "impl_item":
        name_node = node.child_by_field_name("type")
    if name_node is None and node.type == "type_declaration":
        for child in node.named_children:
            if child.type == "type_spec":
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    break
    if name_node is None:
        return None
    return node_text(name_node)


def receiver_type(node):
    """Return the receiver type name of a Go method, or None.

    Go methods are declared ``func (recv Type) Name()``; the receiver
    type lives on the ``receiver`` field's ``parameter_declaration``.
    Returns ``None`` for any other node type.
    """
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


def qualified_name(node, definition_types):
    """Build the ``::``-joined chain of enclosing definition names.

    Go methods are prefixed with their receiver type (e.g.
    ``Greeter::Greet``), since Go has no enclosing class to nest them
    in. Rust ``impl`` methods get their impl block's type name as a
    prefix (``Point::new``), but the impl block itself contributes no
    segment to its own methods' chain -- the type name appears once.
    """
    parts = []
    current = node
    while current is not None:
        if current.type in definition_types:
            name = definition_name(current)
            if name is not None:
                parts.append(name)
            if current.type == "method_declaration":
                recv = receiver_type(current)
                if recv is not None:
                    parts.append(recv)
        current = current.parent
    if (
        node.type == "function_item"
        and node.parent is not None
        and node.parent.type == "impl_item"
    ):
        # An impl method's chain leads with its impl block's type
        # name (``Point::new``), not the bare function name. The impl
        # block's own name is NOT part of the method's chain (it is
        # the same segment, so it would repeat).
        impl_name = definition_name(node.parent)
        if (
            impl_name is not None
            and parts
            and parts[-1] == impl_name
        ):
            parts.pop()
            parts.append(impl_name)
        elif impl_name is not None:
            parts.append(impl_name)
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
