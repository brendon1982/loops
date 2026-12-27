"""Tests for the language plugin registry and its thin re-exports.

Covers: plugin registration and lookup (``plugin_for_path`` /
``plugin_for_extension`` / ``supported_extensions``), that each
plugin's ``queries()`` returns the curated queries the tools use,
that the plugin transforms produce the expected output, that
``validate_transform`` catches broken transforms, and that the thin
re-export layer (``ts_languages.py`` / ``ts_queries.py``) still
behaves as the tools expect.
"""

import unittest
from pathlib import Path

from tools.code import get_tree, parse_source
from tools.code.languages import (
    CSHARP,
    GO,
    JAVASCRIPT,
    PLUGINS,
    PYTHON,
    RUST,
    LanguagePlugin,
    plugin_for_extension,
    plugin_for_path,
    supported_extensions,
)
from tools.code.ts_languages import (
    LanguagePlugin as ReExportedLanguagePlugin,
    PLUGINS as ReExportedPLUGINS,
    UnsupportedLanguageError,
    language_for_path,
    plugin_for_extension as re_plugin_for_extension,
    plugin_for_path as re_plugin_for_path,
    spec_for_path,
    supported_extensions as re_supported_extensions,
    supported_extensions_text,
)
from tools.code.ts_queries import KINDS, query_for, valid_kinds_text

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"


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
        self.assertIsInstance(GO, LanguagePlugin)
        self.assertIsInstance(RUST, LanguagePlugin)
        self.assertIsInstance(CSHARP, LanguagePlugin)
        self.assertIs(PLUGINS[".py"], PYTHON)
        self.assertIs(PLUGINS[".js"], JAVASCRIPT)
        self.assertIs(PLUGINS[".go"], GO)
        self.assertIs(PLUGINS[".rs"], RUST)
        self.assertIs(PLUGINS[".cs"], CSHARP)
        # The C# plugin is registered under both extensions.
        self.assertIs(PLUGINS[".csx"], CSHARP)

    def test_plugin_for_path(self):
        self.assertIs(plugin_for_path("foo.py"), PYTHON)
        self.assertIs(plugin_for_path("foo.js"), JAVASCRIPT)
        self.assertIs(plugin_for_path("foo.go"), GO)
        self.assertIs(plugin_for_path("foo.rs"), RUST)
        self.assertIs(plugin_for_path("foo.cs"), CSHARP)
        self.assertIs(plugin_for_path("foo.csx"), CSHARP)
        self.assertIsNone(plugin_for_path("foo.rb"))

    def test_plugin_for_extension(self):
        self.assertIs(plugin_for_extension(".py"), PYTHON)
        self.assertIs(plugin_for_extension(".JS"), JAVASCRIPT)
        self.assertIs(plugin_for_extension(".go"), GO)
        self.assertIs(plugin_for_extension(".rs"), RUST)
        self.assertIs(plugin_for_extension(".CS"), CSHARP)
        self.assertIs(plugin_for_extension(".csx"), CSHARP)
        self.assertIsNone(plugin_for_extension(".rb"))

    def test_supported_extensions(self):
        self.assertEqual(
            supported_extensions(),
            [".cs", ".csx", ".go", ".js", ".py", ".rs"],
        )


class QueriesTestCase(unittest.TestCase):
    """Each plugin owns its language's curated queries."""

    def test_python_queries_complete(self):
        queries = PYTHON.queries()
        for kind in KINDS:
            self.assertIn(kind, queries, kind)
            self.assertIsInstance(queries[kind], str)

    def test_javascript_queries_complete(self):
        queries = JAVASCRIPT.queries()
        for kind in KINDS:
            self.assertIn(kind, queries, kind)
            self.assertIsInstance(queries[kind], str)

    def test_go_queries_partial(self):
        # Go has no except/catch clauses and no single-base
        # inheritance, so only two curated kinds apply.
        queries = GO.queries()
        self.assertIn("long_function", queries)
        self.assertIn("todo_comment", queries)
        self.assertNotIn("bare_except", queries)
        self.assertNotIn("class_inheriting", queries)
        for kind in queries.values():
            self.assertIsInstance(kind, str)

    def test_rust_queries_partial(self):
        # Rust has no except/catch clauses, and trait supertraits have
        # no single named base, so only two curated kinds apply.
        queries = RUST.queries()
        self.assertIn("long_function", queries)
        self.assertIn("todo_comment", queries)
        self.assertNotIn("bare_except", queries)
        self.assertNotIn("class_inheriting", queries)
        for kind in queries.values():
            self.assertIsInstance(kind, str)

    def test_csharp_queries_complete(self):
        # C# has try/catch clauses; class inheritance via base classes
        # has no single named base to match, so class_inheriting is
        # omitted.
        queries = CSHARP.queries()
        self.assertIn("long_function", queries)
        self.assertIn("bare_except", queries)
        self.assertIn("todo_comment", queries)
        self.assertNotIn("class_inheriting", queries)
        for kind in queries.values():
            self.assertIsInstance(kind, str)

    def test_python_bare_except_query(self):
        self.assertEqual(
            PYTHON.queries()["bare_except"], "(except_clause) @exc"
        )

    def test_javascript_bare_except_query(self):
        self.assertEqual(
            JAVASCRIPT.queries()["bare_except"], "(catch_clause) @exc"
        )

    def test_query_for_delegates(self):
        self.assertEqual(query_for("bare_except", ".py"), "(except_clause) @exc")
        self.assertEqual(
            query_for("bare_except", ".js"), "(catch_clause) @exc"
        )
        self.assertIsNone(query_for("bare_except", ".rb"))
        self.assertIsNone(query_for("no_such_kind", ".py"))

    def test_valid_kinds_text(self):
        self.assertEqual(
            valid_kinds_text(),
            "long_function, bare_except, class_inheriting, todo_comment",
        )


class WrapTryExceptTestCase(unittest.TestCase):
    """Plugin try/except transforms produce the expected output."""

    def test_python_wrap(self):
        path = FIXTURES / "wrap_sample.py"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_definition")
        result = PYTHON.wrap_try_except(source, node, "Exception")
        text = result.decode("utf-8")
        self.assertIn("try:", text)
        self.assertIn("except Exception:", text)
        self.assertIn("raise", text)

    def test_javascript_wrap(self):
        path = FIXTURES / "wrap_sample.js"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_declaration")
        result = JAVASCRIPT.wrap_try_except(source, node, "e")
        text = result.decode("utf-8")
        self.assertIn("try {", text)
        self.assertIn("} catch (e) {", text)
        self.assertIn("throw e;", text)

    def test_go_wrap(self):
        path = FIXTURES / "go_sample.go"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_declaration")
        result = GO.wrap_try_except(source, node, "r")
        text = result.decode("utf-8")
        self.assertIn("defer func() {", text)
        self.assertIn("if r := recover(); r != nil {", text)
        self.assertIn("panic(r)", text)
        # The result must still be valid Go.
        self.assertEqual(GO.validate_transform(result), [])

    def test_go_wrap_empty_body_raises(self):
        path = FIXTURES / "go_sample.go"
        get_tree(path)
        source = path.read_bytes()
        _resolve_node(path, "function_declaration")
        # doWork's body is a single return; wrap it, then wrap the
        # already-wrapped result again -- still fine. Instead test
        # the error path with a body-less node: a type declaration.
        tree = get_tree(path)
        type_decl = next(
            c for c in tree.root_node.children
            if c.type == "type_declaration"
        )
        with self.assertRaises(ValueError):
            GO.wrap_try_except(source, type_decl, "r")


class WrapDecoratorTestCase(unittest.TestCase):
    """The Python plugin's decorator transform; JS rejects it."""

    def test_python_decorator(self):
        path = FIXTURES / "wrap_sample.py"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "function_definition")
        self.assertTrue(PYTHON.supports_decorator())
        self.assertFalse(JAVASCRIPT.supports_decorator())
        result = PYTHON.wrap_decorator(source, node, "@staticmethod")
        self.assertIn(b"@staticmethod", result)

    def test_javascript_decorator_raises(self):
        with self.assertRaises(NotImplementedError):
            JAVASCRIPT.wrap_decorator(b"function f() {}\n", None, "@x")

    def test_go_decorator_not_supported(self):
        self.assertFalse(GO.supports_decorator())
        with self.assertRaises(NotImplementedError):
            GO.wrap_decorator(b"func f() {}\n", None, "@x")

    def test_rust_decorator_not_supported(self):
        self.assertFalse(RUST.supports_decorator())
        with self.assertRaises(NotImplementedError):
            RUST.wrap_decorator(b"fn f() {}\n", None, "@x")

    def test_csharp_decorator_supported(self):
        path = FIXTURES / "csharp_sample.cs"
        get_tree(path)
        source = path.read_bytes()
        node = _resolve_node(path, "method_declaration")
        self.assertTrue(CSHARP.supports_decorator())
        result = CSHARP.wrap_decorator(source, node, "Cache")
        self.assertIn(b"[Cache]", result)
        self.assertEqual(CSHARP.validate_transform(result), [])

    def test_rust_try_except_raises(self):
        # Rust has no try/catch idiom; the plugin supplies the
        # actionable message via NotImplementedError.
        with self.assertRaises(NotImplementedError):
            RUST.wrap_try_except(b"fn f() {}\n", None, "e")
        with self.assertRaises(NotImplementedError):
            RUST.default_except_clause()
        with self.assertRaises(NotImplementedError):
            RUST.empty_except_clause_message()


class ValidateTransformTestCase(unittest.TestCase):
    """Plugin validation catches broken transforms."""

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

    def test_go_valid_source(self):
        source = b"package main\n\nfunc main() {}\n"
        self.assertEqual(GO.validate_transform(source), [])

    def test_go_parse_error(self):
        source = b"package main\n\nfunc main( {\n"
        errors = GO.validate_transform(source)
        self.assertTrue(errors)

    def test_rust_valid_source(self):
        source = b"fn main() {}\n"
        self.assertEqual(RUST.validate_transform(source), [])

    def test_rust_parse_error(self):
        source = b"fn main( {\n"
        errors = RUST.validate_transform(source)
        self.assertTrue(errors)

    def test_csharp_valid_source(self):
        source = b"class A { void M() {} }\n"
        self.assertEqual(CSHARP.validate_transform(source), [])

    def test_csharp_parse_error(self):
        source = b"class A { void M( { }\n"
        errors = CSHARP.validate_transform(source)
        self.assertTrue(errors)


class ReExportLayerTestCase(unittest.TestCase):
    """ts_languages / ts_queries re-export the registry correctly."""

    def test_reexports_are_the_registry(self):
        self.assertIs(ReExportedPLUGINS, PLUGINS)
        self.assertIs(ReExportedLanguagePlugin, LanguagePlugin)
        self.assertIs(re_plugin_for_path("foo.py"), PYTHON)
        self.assertIs(re_plugin_for_extension(".js"), JAVASCRIPT)
        self.assertIs(re_plugin_for_path("foo.go"), GO)
        self.assertIs(re_plugin_for_path("foo.rs"), RUST)
        self.assertIs(re_plugin_for_extension(".csx"), CSHARP)
        self.assertEqual(
            re_supported_extensions(),
            [".cs", ".csx", ".go", ".js", ".py", ".rs"],
        )

    def test_plugin_fields(self):
        self.assertEqual(PYTHON.extension, ".py")
        self.assertEqual(PYTHON.package, "tree_sitter_python")
        self.assertEqual(PYTHON.language_fn, "language")
        self.assertEqual(
            PYTHON.definition_types,
            (
                "function_definition",
                "class_definition",
                "decorated_definition",
            ),
        )
        self.assertEqual(JAVASCRIPT.extension, ".js")
        self.assertEqual(JAVASCRIPT.package, "tree_sitter_javascript")
        self.assertEqual(GO.extension, ".go")
        self.assertEqual(GO.package, "tree_sitter_go")
        self.assertEqual(RUST.extension, ".rs")
        self.assertEqual(RUST.package, "tree_sitter_rust")
        self.assertEqual(RUST.name, "Rust")
        self.assertEqual(CSHARP.extension, ".cs")
        self.assertEqual(CSHARP.package, "tree_sitter_c_sharp")
        self.assertEqual(CSHARP.name, "C#")

    def test_language_for_path(self):
        self.assertIs(language_for_path("foo.py"), PYTHON)
        self.assertIs(language_for_path("foo.js"), JAVASCRIPT)
        self.assertIs(language_for_path("foo.rs"), RUST)
        self.assertIs(language_for_path("foo.cs"), CSHARP)
        with self.assertRaises(UnsupportedLanguageError):
            language_for_path("foo.rb")

    def test_spec_for_path(self):
        self.assertIs(spec_for_path("foo.py"), PYTHON)
        self.assertIs(spec_for_path("foo.rs"), RUST)
        self.assertIsNone(spec_for_path("foo.rb"))

    def test_supported_extensions_text(self):
        self.assertEqual(
            supported_extensions_text(),
            ".cs, .csx, .go, .js, .py, .rs",
        )

    def test_plugins_still_work_as_language_specs(self):
        # The plugins must satisfy everything ts_adapter needs.
        tree = parse_source(b"def f():\n    pass\n", PYTHON)
        self.assertEqual(tree.root_node.type, "module")
        tree = parse_source(b"function f() {}\n", JAVASCRIPT)
        self.assertEqual(tree.root_node.type, "program")
        tree = parse_source(b"package main\nfunc main() {}\n", GO)
        self.assertEqual(tree.root_node.type, "source_file")
        tree = parse_source(b"fn main() {}\n", RUST)
        self.assertEqual(tree.root_node.type, "source_file")
        tree = parse_source(b"class A { void M() {} }\n", CSHARP)
        self.assertEqual(tree.root_node.type, "compilation_unit")


if __name__ == "__main__":
    unittest.main()
