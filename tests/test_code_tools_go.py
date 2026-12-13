"""Tests for Go support in the code tools.

Covers: the ``.go`` registry entry, ``code_outline`` / ``code_symbol_at``
on the ``go_sample.go`` fixture, ``code_search_def`` and ``code_search_node``
iterating ``.go`` files, ``code_edit_node`` handle resolution and
replacement in a ``.go`` file (including Go methods, whose handles are
prefixed with the receiver type), and ``code_wrap_node``'s Go
defer/recover transform plus decorator rejection.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree, language_for_path
from tools.code.languages import PLUGINS
from tools.code_edit_node import code_edit_node
from tools.code_search_def import code_search_def
from tools.code_search_node import code_search_node
from tools.code_outline import code_outline
from tools.code_symbol_at import code_symbol_at
from tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"
SAMPLE_GO = FIXTURES / "go_sample.go"


class RegistryTests(unittest.TestCase):
    def test_language_for_path_resolves_go(self):
        spec = language_for_path("foo.go")
        self.assertEqual(spec.extension, ".go")
        self.assertEqual(spec.package, "tree_sitter_go")
        self.assertIn("function_declaration", spec.definition_types)
        self.assertIn("method_declaration", spec.definition_types)
        self.assertIn("type_declaration", spec.definition_types)

    def test_go_registered_in_languages(self):
        self.assertIn(".go", PLUGINS)
        self.assertEqual(PLUGINS[".go"].extension, ".go")

    def test_go_queries_are_partial(self):
        # Go has no except clauses and no single-base inheritance, so
        # only two of the four curated kinds have queries.
        queries = PLUGINS[".go"].queries()
        self.assertIn("long_function", queries)
        self.assertIn("todo_comment", queries)
        self.assertNotIn("bare_except", queries)
        self.assertNotIn("class_inheriting", queries)

    def test_go_has_no_decorators(self):
        self.assertFalse(PLUGINS[".go"].supports_decorator())


class OutlineTests(unittest.TestCase):
    def test_outline_sample_go(self):
        result = code_outline("go_sample.go", FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "class Greeter (6-8)",
                "class LoudGreeter (10-12)",
                "method Greeter::Greet (15-17)",
                "method LoudGreeter::Greet (19-21)",
                "function main (23-29)",
                "function doWork (31-33)",
            ],
        )


class SymbolAtTests(unittest.TestCase):
    def test_line_inside_method_returns_receiver_chain(self):
        result = code_symbol_at("go_sample.go", 15, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 15 is inside:",
                "  method Greeter::Greet (15-17)",
            ],
        )

    def test_line_inside_function(self):
        result = code_symbol_at("go_sample.go", 24, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 24 is inside:",
                "  function main (23-29)",
            ],
        )

    def test_module_level_line_reports_explicitly(self):
        result = code_symbol_at("go_sample.go", 1, FIXTURES)
        self.assertEqual(
            result,
            "line 1 is module-level code (not inside any definition)",
        )


class SearchDefTests(unittest.TestCase):
    def test_search_def_struct_in_go_file(self):
        result = code_search_def("Greeter", FIXTURES, path="go_sample.go")
        self.assertEqual(
            result.splitlines(),
            ["Greeter  go_sample.go:6-8"],
        )

    def test_search_def_method_matches_both_receivers(self):
        result = code_search_def("Greet", FIXTURES, path="go_sample.go")
        self.assertEqual(
            result.splitlines(),
            [
                "Greeter::Greet  go_sample.go:15-17",
                "LoudGreeter::Greet  go_sample.go:19-21",
            ],
        )

    def test_search_def_workspace_includes_go(self):
        result = code_search_def("doWork", FIXTURES, path=".")
        self.assertIn("doWork  go_sample.go:31-33", result)


class SearchNodeTests(unittest.TestCase):
    def test_search_node_todo_comment_in_go_file(self):
        result = code_search_node("todo_comment", FIXTURES,
                                path="go_sample.go")
        self.assertEqual(
            result.splitlines(),
            [
                "todo_comment  go_sample.go:5-5  // TODO: add error handling",
                "todo_comment  go_sample.go:14-14  // FIXME: use context",
            ],
        )

    def test_search_node_todo_comment_workspace_includes_go(self):
        result = code_search_node("todo_comment", FIXTURES, path=".")
        self.assertIn("go_sample.go", result)

    def test_search_node_long_function_workspace_includes_go(self):
        result = code_search_node("long_function", FIXTURES, path=".",
                                min_lines=1)
        self.assertIn("main go_sample.go:23-29", result)
        self.assertIn("doWork go_sample.go:31-33", result)

    def test_search_node_kind_without_go_query_reports_no_matches(self):
        # Go has no ``bare_except`` or ``class_inheriting`` query; the
        # tool reports no matches instead of crashing.
        result = code_search_node("bare_except", FIXTURES,
                                path="go_sample.go")
        self.assertIn("No matches for kind 'bare_except'", result)
        result = code_search_node("class_inheriting", FIXTURES,
                                path="go_sample.go", base="Greeter")
        self.assertIn("No matches for kind 'class_inheriting'", result)


class EditNodeGoTests(unittest.TestCase):
    """Each test edits a fresh scratch copy of ``go_sample.go``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "go_sample.go"
        shutil.copyfile(SAMPLE_GO, self.target)
        # Prime the parser cache for the scratch copy.
        get_tree(self.target)

    def edit(self, node_type, qual, new_text, **kwargs):
        return code_edit_node(
            self.target.name, node_type, qual, new_text, self.root, **kwargs
        )

    def source(self):
        return self.target.read_text(encoding="utf-8")

    def test_resolve_and_replace_function(self):
        result = self.edit(
            "function", "doWork",
            "func doWork() error {\n\treturn errors.New(\"boom\")\n}\n",
        )
        self.assertIn("Replaced 'doWork'", result)
        self.assertIn("errors.New", self.source())
        self.assertNotIn("return nil", self.source())

    def test_resolve_and_replace_method(self):
        result = self.edit(
            "method", "Greeter::Greet",
            "func (g Greeter) Greet() string {\n\treturn \"hi\"\n}\n",
        )
        self.assertIn("Replaced 'Greeter::Greet'", result)
        self.assertIn("return \"hi\"", self.source())
        # The other receiver's method survives.
        self.assertIn("func (g LoudGreeter) Greet()", self.source())

    def test_resolve_and_replace_struct(self):
        result = self.edit(
            "class", "Greeter",
            "type Greeter struct {\n\tempty bool\n}\n",
        )
        self.assertIn("Replaced 'Greeter'", result)
        self.assertNotIn("name string", self.source())
        # Standalone definitions survive.
        self.assertIn("func main()", self.source())

    def test_unresolved_handle_lists_available_go_handles(self):
        result = self.edit(
            "function", "no_such_fn", "func no_such_fn() {}\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'function no_such_fn' in this file", result)
        self.assertIn("Available handles:", result)
        self.assertIn("function_declaration::main", result)
        self.assertIn("type_declaration::Greeter", result)

    def test_non_ascii_round_trips(self):
        result = self.edit(
            "function", "doWork",
            "func doWork() error {\n\treturn nil // ünïcode ✓ 日本語\n}\n",
        )
        self.assertIn("Replaced 'doWork'", result)
        text = self.source()
        self.assertIn("return nil // ünïcode ✓ 日本語", text)
        self.assertIn("héllo", text)
        self.assertIn("wörld", text)
        # The file is still valid UTF-8.
        self.target.read_bytes().decode("utf-8")


class WrapNodeGoTests(unittest.TestCase):
    """``code_wrap_node`` on ``.go``: the defer/recover transform must
    produce valid Go (no Tree-sitter errors); decorators are rejected.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "go_sample.go"
        shutil.copyfile(SAMPLE_GO, self.target)
        get_tree(self.target)

    def _assert_parses_cleanly(self):
        tree = get_tree(self.target)
        self.assertEqual(
            tree.root_node.has_error, False,
            msg=f"Transformed Go has syntax errors: {tree.root_node}",
        )

    def test_try_except_transform_works_on_function(self):
        result = code_wrap_node(
            "go_sample.go", "function", "doWork", "try_except",
            self.root, dry_run=True,
        )
        self.assertIn("[dry-run]", result)
        self.assertIn("Wrapped 'doWork'", result)
        self.assertIn("defer/recover(r)", result)

    def test_try_except_dry_run_does_not_write(self):
        before = self.target.read_bytes()
        result = code_wrap_node(
            "go_sample.go", "function", "doWork", "try_except",
            self.root, dry_run=True,
        )
        self.assertIn("[dry-run]", result)
        self.assertEqual(self.target.read_bytes(), before)

    def test_try_except_transform_produces_valid_go(self):
        result = code_wrap_node(
            "go_sample.go", "function", "main", "try_except",
            self.root,
        )
        self.assertIn("Wrapped 'main'", result)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("defer func() {", text)
        self.assertIn("if r := recover(); r != nil {", text)
        self.assertIn("panic(r)", text)
        self._assert_parses_cleanly()

    def test_try_except_custom_recover_var(self):
        # For Go, except_clause maps to the recovered value's name.
        result = code_wrap_node(
            "go_sample.go", "function", "main", "try_except",
            self.root, except_clause="rec",
        )
        self.assertIn("Wrapped 'main'", result)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("if rec := recover(); rec != nil {", text)
        self.assertIn("panic(rec)", text)
        self._assert_parses_cleanly()

    def test_try_except_on_method(self):
        result = code_wrap_node(
            "go_sample.go", "method", "Greeter::Greet", "try_except",
            self.root,
        )
        self.assertIn("Wrapped 'Greeter::Greet'", result)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("defer func() {", text)
        self._assert_parses_cleanly()

    def test_decorator_transform_rejected_on_go(self):
        result = code_wrap_node(
            "go_sample.go", "function", "main", "decorator",
            self.root, decorator="@cache",
        )
        self.assertIn("error:", result)
        self.assertIn("Decorators are not supported in Go", result)
        self.assertIn("code_edit_node", result)
        # The file is untouched.
        self.assertEqual(
            self.target.read_bytes(), SAMPLE_GO.read_bytes(),
        )


if __name__ == "__main__":
    unittest.main()
