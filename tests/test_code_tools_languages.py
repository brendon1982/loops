"""Tests for the language plugin registry (goal 59).

Covers: plugin registration and lookup (``plugin_for_path`` /
``plugin_for_extension`` / ``supported_extensions``), that each
plugin's ``queries()`` matches the compatibility-layer ``QUERIES``
dict, that the plugin transforms produce the same output as the
original ``code_wrap_node`` helpers, that ``validate_transform``
matches the original validation logic, and that the compatibility
layer (``ts_languages.py`` / ``ts_queries.py``) still behaves as
before.
"""

import ast
import unittest
from pathlib import Path

from tools.code import get_tree, parse_source
from tools.code.languages import (
    JAVASCRIPT,
    PLUGINS,
    PYTHON,
    LanguagePlugin,
    plugin_for_extension,
    plugin_for_path,
    supported_extensions,
)
from tools.code.ts_languages import (
    LANGUAGES,
    LanguageSpec,
    UnsupportedLanguageError,
    language_for_path,
    spec_for_path,
    supported_extensions_text,
)
from tools.code.ts_queries import KINDS, QUERIES, query_for
from tools.code_wrap_node import (
    _wrap_decorator,
    _wrap_try_except,
    _wrap_try_except_js,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"


def _resolve_node(path: Path, node_type: str):
    """Parse ``path`` and return the first node of ``node_type``."""
    tree = get_tree(path)
    stack = list(tree.root_node.children)
    while stack:
        node = stack.pop()
        if node.type == node_type:
            return node
        stack.extend(node.children)
    raise AssertionError(f"no {node_type} node in {path}")


class RegistryTestCase(unittest.TestCase):
    """Plugin registration and lookup."""

    def test_plugins_registered(self):
        self.assertIsInstance(PYTHON, LanguagePlugin)
        self.assertIsInstance(JAVASCRIPT, LanguagePlugin)
        self.assertIs(PLUGINS[".py"], PYTHON)
        self.assertIs(PLUGINS[".js"], JAVASCRIPT)

    def test_plugin_for_path(self):
        self.assertIs(plugin_for_path("foo.py"), PYTHON)
        self.assertIs(plugin_for_path("foo.js"), JAVASCRIPT)
        self.assertIsNone(plugin_for_path("foo.rs"))

    def test_plugin_for_extension(self):
        self.assertIs(plugin_for_extension(".py"), PYTHON)
        self.assertIs(plugin_for_extension(".JS"), JAVASCRIPT)
        self.assertIsNone(plugin_for_extension(".rs"))

    def test_supported_extensions(self):
        self.assertEqual(supported_extensions(), [".js", ".py"])


class QueriesTestCase(unittest.TestCase):
    """Plugin queries match the compatibility-layer QUERIES dict."""

    def test_python_queries_match(self):
        for kind in KINDS:
            self.assertEqual(
                PYTHON.queries()[kind], QUERIES[kind][".py"], kind
            )

    def test_javascript_queries_match(self):
        for kind in KINDS:
            self.assertEqual(
                JAVASCRIPT.queries()[kind], QUERIES[kind][".js"], kind
            )

    def test_query_for_delegates(self):
        self.assertEqual(query_for("bare_except", ".py"), "(except_clause) @exc")
        self.assertEqual(
            query_for("bare_except", ".js"), "(catch_clause) @exc"
        )
        self.assertIsNone(query_for("bare_except", ".rb"))


class WrapTryExceptTestCase(unittest.TestCase):
    """Plugin transforms match the original code_wrap_node helpers."""

    def test_python_wrap_matches(self):
        path = FIXTURES / "wrap_sample.py"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_definition")
        self.assertEqual(
            PYTHON.wrap_try_except(source, node, "Exception"),
            _wrap_try_except(source, node, "Exception"),
        )

    def test_javascript_wrap_matches(self):
        path = FIXTURES / "wrap_sample.js"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_declaration")
        self.assertEqual(
            JAVASCRIPT.wrap_try_except(source, node, "e"),
            _wrap_try_except_js(source, node, "e"),
        )


class WrapDecoratorTestCase(unittest.TestCase):
    """The Python plugin's decorator transform matches the original."""

    def test_python_decorator_matches(self):
        path = FIXTURES / "wrap_sample.py"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_definition")
        self.assertTrue(PYTHON.supports_decorator())
        self.assertFalse(JAVASCRIPT.supports_decorator())
        self.assertEqual(
            PYTHON.wrap_decorator(source, node, "@staticmethod"),
            _wrap_decorator(source, node, "@staticmethod"),
        )

    def test_javascript_decorator_raises(self):
        with self.assertRaises(NotImplementedError):
            JAVASCRIPT.wrap_decorator(b"function f() {}\n", None, "@x")


class ValidateTransformTestCase(unittest.TestCase):
    """Plugin validation matches the original validation logic."""

    def test_python_valid_source(self):
        source = b"def f():\n    return 1\n"
        self.assertEqual(PYTHON.validate_transform(source), [])

    def test_python_indentation_error_caught_by_ast(self):
        # Tree-sitter's Python grammar is indentation-lenient, but the
        # stdlib parser catches the bad indentation.
        source = b"def f():\n    return 1\n  x = 2\n"
        errors = PYTHON.validate_transform(source)
        self.assertTrue(errors)
        self.assertEqual(errors[0][0], 3)

    def test_python_tree_sitter_error(self):
        source = b"def f(:\n"
        errors = PYTHON.validate_transform(source)
        self.assertTrue(errors)

    def test_javascript_valid_source(self):
        source = b"function f() { return 1; }\n"
        self.assertEqual(JAVASCRIPT.validate_transform(source), [])

    def test_javascript_parse_error(self):
        source = b"function f( {\n"
        errors = JAVASCRIPT.validate_transform(source)
        self.assertTrue(errors)


class CompatibilityLayerTestCase(unittest.TestCase):
    """ts_languages / ts_queries keep their old behavior."""

    def test_languages_dict_is_plugin_registry(self):
        self.assertIs(LANGUAGES, PLUGINS)
        self.assertIs(LANGUAGES[".py"], PYTHON)
        self.assertIs(LANGUAGES[".js"], JAVASCRIPT)
        self.assertIs(LanguageSpec, LanguagePlugin)

    def test_spec_fields(self):
        self.assertEqual(LANGUAGES[".py"].extension, ".py")
        self.assertEqual(LANGUAGES[".py"].package, "tree_sitter_python")
        self.assertEqual(LANGUAGES[".py"].language_fn, "language")
        self.assertEqual(
            LANGUAGES[".py"].definition_types,
            (
                "function_definition",
                "class_definition",
                "decorated_definition",
            ),
        )
        self.assertEqual(LANGUAGES[".js"].extension, ".js")
        self.assertEqual(LANGUAGES[".js"].package, "tree_sitter_javascript")

    def test_language_for_path(self):
        self.assertIs(language_for_path("foo.py"), PYTHON)
        self.assertIs(language_for_path("foo.js"), JAVASCRIPT)
        with self.assertRaises(UnsupportedLanguageError):
            language_for_path("foo.rs")

    def test_spec_for_path(self):
        self.assertIs(spec_for_path("foo.py"), PYTHON)
        self.assertIsNone(spec_for_path("foo.rs"))

    def test_supported_extensions_text(self):
        self.assertEqual(supported_extensions_text(), ".js, .py")

    def test_plugins_still_work_as_language_specs(self):
        # The plugins must satisfy everything ts_adapter needs.
        tree = parse_source(b"def f():\n    pass\n", PYTHON)
        self.assertEqual(tree.root_node.type, "module")
        tree = parse_source(b"function f() {}\n", JAVASCRIPT)
        self.assertEqual(tree.root_node.type, "program")


if __name__ == "__main__":
    unittest.main()
