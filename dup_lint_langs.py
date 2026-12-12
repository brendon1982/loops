"""Language handlers for dup_lint.py: per-language fingerprinting.

Each handler knows how to find functions in its language, build the
fine-grained CST skeleton (pass 1), and build the coarse second-pass
skeleton (pass 2: stdlib ``ast`` dump for Python, coarse CST shape for
JavaScript). The grouping and reporting machinery in ``dup_lint.py``
is language-agnostic; adding a language means adding a handler here.
"""
from __future__ import annotations

import ast
import builtins
import keyword

import hashlib


def walk_leaves(node):
    if not node.children:
        yield node
        return
    for child in node.children:
        yield from walk_leaves(child)


def skeleton_tokens(node, keywords, builtins_set):
    """Normalized token skeleton: rename locals, keep keywords/operators."""
    mapping: dict[str, str] = {}
    tokens: list[str] = []
    for leaf in walk_leaves(node):
        if leaf.type == "comment":
            continue
        text = leaf.text.decode("utf8", "replace")
        if leaf.is_named:
            if leaf.type == "identifier":
                if text in keywords or text in builtins_set:
                    tokens.append(text)
                else:
                    if text not in mapping:
                        mapping[text] = f"v{len(mapping)}"
                    tokens.append(mapping[text])
            elif leaf.type in ("string", "number"):
                tokens.append("STR" if leaf.type == "string" else "NUM")
            else:
                tokens.append(leaf.type)
        else:
            if text in SKIP_PUNCT:
                continue
            tokens.append(text)
    return tokens


def sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf8")).hexdigest()[:16]

PY_KEYWORDS = frozenset(keyword.kwlist) | {"True", "False", "None"}
PY_BUILTINS = frozenset(dir(builtins))
PY_FUNC_TYPES = {"function_definition"}

JS_KEYWORDS = frozenset({
    "break", "case", "catch", "class", "const", "continue", "debugger",
    "default", "delete", "do", "else", "export", "extends", "finally",
    "for", "function", "if", "import", "in", "instanceof", "let", "new",
    "return", "super", "switch", "this", "throw", "try", "typeof", "var",
    "void", "while", "with", "yield", "async", "await", "true", "false",
    "null", "undefined",
})
JS_BUILTINS = frozenset({
    "console", "Math", "JSON", "Object", "Array", "String", "Number",
    "Boolean", "Promise", "fetch", "document", "window", "setTimeout",
    "setInterval", "clearTimeout", "clearInterval", "parseInt",
    "parseFloat", "isNaN", "encodeURIComponent", "decodeURIComponent",
    "Error", "TypeError", "Map", "Set", "Date", "RegExp",
})
JS_FUNC_TYPES = {
    "function_declaration", "function_expression", "arrow_function",
    "method_definition", "generator_function",
    "generator_function_declaration",
}
# Node types that are structural noise for the coarse shape pass.
JS_SHAPE_SKIP = {
    "formal_parameters", "statement_block", "expression_statement",
    "variable_declaration", "lexical_declaration", "argument",
}

SKIP_PUNCT = frozenset({"(", ")", "[", "]", ":", ",", ""})


# --------------------------------------------------------------------------
# Python
# --------------------------------------------------------------------------

def py_make_parser():
    import tree_sitter_python as tspython
    from tree_sitter import Language, Parser

    return Parser(Language(tspython.language()))


def py_find_functions(node, out):
    if node.type in PY_FUNC_TYPES:
        out.append(node)
    for child in node.children:
        py_find_functions(child, out)


def py_function_name(node):
    for child in node.children:
        if child.type == "identifier":
            return child.text.decode("utf8", "replace")
    return "<anonymous>"


class _Renamer(ast.NodeTransformer):
    """Rename Name/arg identifiers positionally (first-appearance order)."""

    def __init__(self) -> None:
        self._mapping: dict[str, str] = {}

    def _norm(self, name: str) -> str:
        if name not in self._mapping:
            self._mapping[name] = f"v{len(self._mapping)}"
        return self._mapping[name]

    def visit_Name(self, node: ast.Name) -> ast.Name:
        node.id = self._norm(node.id)
        return node

    def visit_arg(self, node: ast.arg) -> ast.arg:
        node.arg = self._norm(node.arg)
        return node

    def visit_alias(self, node: ast.alias) -> ast.alias:
        if node.asname:
            node.asname = self._norm(node.asname)
        return node


def py_strip_docstring(node) -> None:
    body = getattr(node, "body", None)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        node.body = body[1:]


def py_ast_skeleton(func_node) -> str:
    renamer = _Renamer()
    node = renamer.visit(func_node)
    py_strip_docstring(node)
    # The function's own name is not part of the body's structure; two
    # clones may legitimately differ in it (e.g. handle() vs process()).
    node.name = "<fn>"
    return ast.dump(node, include_attributes=False)


def py_scan_cst(parser, path, rel, min_tokens):
    tree = parser.parse(path.read_bytes())
    funcs = []
    py_find_functions(tree.root_node, funcs)
    for fn in funcs:
        tokens = skeleton_tokens(fn, PY_KEYWORDS, PY_BUILTINS)
        if len(tokens) < min_tokens:
            continue
        yield sha1(" ".join(tokens)), {
            "file": rel, "func": py_function_name(fn),
            "start": fn.start_point[0] + 1, "end": fn.end_point[0] + 1,
            "tokens": len(tokens),
        }


def py_scan_shape(path, rel):
    source = path.read_text(encoding="utf8", errors="replace")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        yield sha1(py_ast_skeleton(node)), {
            "file": rel, "func": node.name,
            "start": node.lineno,
            "end": getattr(node, "end_lineno", node.lineno),
            "tokens": None,
        }


# --------------------------------------------------------------------------
# JavaScript (tree-sitter only; no stdlib AST exists for JS)
# --------------------------------------------------------------------------

def js_make_parser():
    import tree_sitter_javascript as tsjs
    from tree_sitter import Language, Parser

    return Parser(Language(tsjs.language()))


def js_find_functions(node, out):
    if node.type in JS_FUNC_TYPES:
        out.append(node)
    for child in node.children:
        js_find_functions(child, out)


def js_function_name(node):
    if node.type == "method_definition":
        for child in node.children:
            if child.type == "property_identifier":
                return child.text.decode("utf8", "replace")
    if node.type == "function_declaration":
        for child in node.children:
            if child.type == "identifier":
                return child.text.decode("utf8", "replace")
    # arrow_function / function_expression: name comes from the binding.
    parent = node.parent
    if parent is not None and parent.type == "variable_declarator":
        for child in parent.children:
            if child.type == "identifier":
                return child.text.decode("utf8", "replace")
    return "<anonymous>"


def js_shape_tokens(node):
    """Coarse shape: named node types + literals, identifiers dropped."""
    tokens: list[str] = []
    for leaf in walk_leaves(node):
        if leaf.type == "comment":
            continue
        if leaf.is_named:
            if leaf.type == "identifier":
                continue
            if leaf.type in ("string", "number", "template_string"):
                tokens.append(leaf.text.decode("utf8", "replace"))
            elif leaf.type not in JS_SHAPE_SKIP:
                tokens.append(leaf.type)
        else:
            text = leaf.text.decode("utf8", "replace")
            if text in SKIP_PUNCT or text in (";", "{", "}"):
                continue
            tokens.append(text)
    return tokens


def js_scan_cst(parser, path, rel, min_tokens):
    tree = parser.parse(path.read_bytes())
    funcs = []
    js_find_functions(tree.root_node, funcs)
    for fn in funcs:
        tokens = skeleton_tokens(fn, JS_KEYWORDS, JS_BUILTINS)
        if len(tokens) < min_tokens:
            continue
        yield sha1(" ".join(tokens)), {
            "file": rel, "func": js_function_name(fn),
            "start": fn.start_point[0] + 1, "end": fn.end_point[0] + 1,
            "tokens": len(tokens),
        }


def js_scan_shape(parser, path, rel, min_tokens):
    tree = parser.parse(path.read_bytes())
    funcs = []
    js_find_functions(tree.root_node, funcs)
    for fn in funcs:
        tokens = js_shape_tokens(fn)
        if len(tokens) < min_tokens:
            continue
        yield sha1(" ".join(tokens)), {
            "file": rel, "func": js_function_name(fn),
            "start": fn.start_point[0] + 1, "end": fn.end_point[0] + 1,
            "tokens": len(tokens),
        }


# --------------------------------------------------------------------------
# Language registry
# --------------------------------------------------------------------------

class LanguageHandler:
    suffix: str
    pass_name: str  # name of the second pass ("ast" / "shape")

    def make_parser(self):
        raise NotImplementedError

    def scan_cst(self, parser, path, rel, min_tokens):
        raise NotImplementedError

    def scan_shape(self, parser, path, rel, min_tokens):
        raise NotImplementedError


class PythonHandler(LanguageHandler):
    suffix = ".py"
    pass_name = "ast"

    def make_parser(self):
        return py_make_parser()

    def scan_cst(self, parser, path, rel, min_tokens):
        return py_scan_cst(parser, path, rel, min_tokens)

    def scan_shape(self, parser, path, rel, min_tokens):
        return py_scan_shape(path, rel)


class JavaScriptHandler(LanguageHandler):
    suffix = ".js"
    pass_name = "shape"

    def make_parser(self):
        return js_make_parser()

    def scan_cst(self, parser, path, rel, min_tokens):
        return js_scan_cst(parser, path, rel, min_tokens)

    def scan_shape(self, parser, path, rel, min_tokens):
        return js_scan_shape(parser, path, rel, min_tokens)


LANGUAGES: dict[str, LanguageHandler] = {
    ".py": PythonHandler(),
    ".js": JavaScriptHandler(),
}
