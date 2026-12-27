"""Tests for Rust support in the code tools.

Covers: the ``.rs`` registry entry, ``code_outline`` / ``code_symbol_at``
on the ``rust_sample.rs`` fixture, ``code_search_def`` and
``code_search_node`` iterating ``.rs`` files, ``code_edit_node`` handle
resolution and replacement in a ``.rs`` file (including ``impl``
methods, whose handles are prefixed with the impl's type), and
``code_wrap_node``'s rejection of the ``try_except`` and ``decorator``
transforms on Rust (Rust has neither try/catch nor decorators).
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree, language_for_path
from tools.code.languages import PLUGINS, RUST
from tools.code_tools.code_edit_node import code_edit_node
from tools.code_tools.code_search_def import code_search_def
from tools.code_tools.code_search_node import code_search_node
from tools.code_tools.code_outline import code_outline
from tools.code_tools.code_symbol_at import code_symbol_at
from tools.code_tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"
SAMPLE_RS = FIXTURES / "rust_sample.rs"


class RegistryTests(unittest.TestCase):
    def test_language_for_path_resolves_rust(self):
        spec = language_for_path("foo.rs")
        self.assertEqual(spec.extension, ".rs")
        self.assertEqual(spec.package, "tree_sitter_rust")
        self.assertIn("function_item", spec.definition_types)
        self.assertIn("impl_item", spec.definition_types)
        self.assertIn("struct_item", spec.definition_types)
        self.assertIn("enum_item", spec.definition_types)
        self.assertIn("trait_item", spec.definition_types)
        self.assertIn("mod_item", spec.definition_types)

    def test_rust_registered_in_languages(self):
        self.assertIn(".rs", PLUGINS)
        self.assertEqual(PLUGINS[".rs"].extension, ".rs")
        self.assertEqual(PLUGINS[".rs"], RUST)

    def test_rust_queries_are_partial(self):
        # Rust has no except clauses and no single-base inheritance,
        # so only two of the four curated kinds have queries.
        queries = PLUGINS[".rs"].queries()
        self.assertIn("long_function", queries)
        self.assertIn("todo_comment", queries)
        self.assertNotIn("bare_except", queries)
        self.assertNotIn("class_inheriting", queries)

    def test_rust_has_no_decorators(self):
        self.assertFalse(PLUGINS[".rs"].supports_decorator())


class OutlineTests(unittest.TestCase):
    def test_outline_sample_rust(self):
        result = code_outline("rust_sample.rs", FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "class Point (6-8)",
                "class LoudPoint (10-12)",
                "class Point (15-23)",
                "method Point::new (16-18)",
                "method Point::area (20-22)",
                "class LoudPoint (25-29)",
                "method LoudPoint::area (26-28)",
                "class Shape (31-33)",
                "function main (35-39)",
                "function do_work (41-43)",
                "function long_work (45-120)",
                "function short_work (122-126)",
                "function helper (133-135)",
            ],
        )


class SymbolAtTests(unittest.TestCase):
    def test_line_inside_impl_reports_only_the_impl(self):
        # Line 16 is inside the impl block's own span but not yet
        # inside the method's signature line.
        result = code_symbol_at("rust_sample.rs", 16, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 16 is inside:",
                "  class Point (15-23)",
            ],
        )

    def test_line_inside_method_reports_receiver_chain(self):
        result = code_symbol_at("rust_sample.rs", 17, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 17 is inside:",
                "  class Point (15-23)",
                "    method Point::new (16-18)",
            ],
        )

    def test_line_inside_function(self):
        result = code_symbol_at("rust_sample.rs", 45, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 45 is inside:",
                "  function long_work (45-120)",
            ],
        )

    def test_module_level_line_reports_explicitly(self):
        result = code_symbol_at("rust_sample.rs", 1, FIXTURES)
        self.assertEqual(
            result,
            "line 1 is module-level code (not inside any definition)",
        )


class SearchDefTests(unittest.TestCase):
    def test_search_def_struct_and_impl_share_a_name(self):
        result = code_search_def("Point", FIXTURES, path="rust_sample.rs")
        self.assertEqual(
            result.splitlines(),
            ["Point  rust_sample.rs:6-8", "Point  rust_sample.rs:15-23"],
        )

    def test_search_def_impl_method(self):
        result = code_search_def("new", FIXTURES, path="rust_sample.rs")
        self.assertEqual(
            result.splitlines(),
            ["Point::new  rust_sample.rs:16-18"],
        )

    def test_search_def_workspace_includes_rust(self):
        result = code_search_def("do_work", FIXTURES, path=".")
        self.assertIn("do_work  rust_sample.rs:41-43", result)


class SearchNodeTests(unittest.TestCase):
    def test_search_node_todo_comment_in_rust_file(self):
        result = code_search_node("todo_comment", FIXTURES,
                                path="rust_sample.rs")
        self.assertEqual(
            result.splitlines(),
            [
                "todo_comment  rust_sample.rs:5-5  // TODO: add error handling",
                "todo_comment  rust_sample.rs:14-14  // FIXME: use generics",
                (
                    "todo_comment main rust_sample.rs:36-36"
                    "  // TODO: print the area"
                ),
            ],
        )

    def test_search_node_todo_comment_workspace_includes_rust(self):
        result = code_search_node("todo_comment", FIXTURES, path=".")
        self.assertIn("rust_sample.rs", result)

    def test_search_node_long_function_includes_rust(self):
        result = code_search_node("long_function", FIXTURES,
                                path="rust_sample.rs", min_lines=1)
        self.assertIn("main rust_sample.rs:35-39", result)
        self.assertIn("long_work rust_sample.rs:45-120", result)

    def test_search_node_kind_without_rust_query_reports_no_matches(self):
        # Rust has no ``bare_except`` or ``class_inheriting`` query;
        # the tool reports no matches instead of crashing.
        result = code_search_node("bare_except", FIXTURES,
                                path="rust_sample.rs")
        self.assertIn("No matches for kind 'bare_except'", result)
        result = code_search_node("class_inheriting", FIXTURES,
                                path="rust_sample.rs", base="Point")
        self.assertIn("No matches for kind 'class_inheriting'", result)


class EditNodeRustTests(unittest.TestCase):
    """Each test edits a fresh scratch copy of ``rust_sample.rs``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "rust_sample.rs"
        shutil.copyfile(SAMPLE_RS, self.target)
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
            "function", "do_work",
            "fn do_work() -> f64 {\n    42.0\n}\n",
        )
        self.assertIn("Replaced 'do_work'", result)
        self.assertIn("42.0", self.source())
        # The other functions survive.
        self.assertIn("fn long_work()", self.source())

    def test_resolve_and_replace_impl_method(self):
        # The edit tool's node_type vocabulary is 'class'/'function';
        # Rust methods fold into 'function'.
        result = self.edit(
            "function", "Point::new",
            "fn new(x: i32) -> Point {\n    Point { x: x * 2 }\n}\n",
        )
        self.assertIn("Replaced 'Point::new'", result)
        self.assertIn("Point { x: x * 2 }", self.source())
        # The impl block's other method survives.
        self.assertIn("fn area(&self) -> f64 {", self.source())

    def test_resolve_and_replace_trait(self):
        # 'Shape' is unique among class-labeled definitions (the
        # struct/impl pair for 'Point' is ambiguous and covered by
        # the ambiguity test below).
        result = self.edit(
            "class", "Shape",
            "trait Shape {\n    fn area(&self) -> f64 { 1.0 }\n}\n",
        )
        self.assertIn("Replaced 'Shape'", result)
        self.assertIn("fn area(&self) -> f64 { 1.0 }", self.source())
        # Standalone definitions survive.
        self.assertIn("fn main()", self.source())

    def test_ambiguous_class_label_reports_ambiguity(self):
        # ``Point`` matches both ``struct_item`` and ``impl_item``;
        # the tool refuses instead of guessing.
        result = self.edit(
            "class", "Point", "struct Point { z: bool }\n"
        )
        self.assertIn("error:", result)
        self.assertIn(
            "Handle 'Point' matches 2 definitions (lines 15, 6)", result
        )
        # The file is untouched.
        self.assertEqual(self.source(), SAMPLE_RS.read_text(encoding="utf-8"))

    def test_unresolved_handle_lists_available_rust_handles(self):
        result = self.edit(
            "function", "no_such_fn", "fn no_such_fn() {}\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'function no_such_fn' in this file", result)
        self.assertIn("Available handles:", result)
        self.assertIn("function_item::do_work", result)
        self.assertIn("function_item::main", result)
        self.assertIn("impl_item::Point", result)
        self.assertIn("struct_item::Point", result)
        self.assertIn("mod_item::util", result)

    def test_non_ascii_round_trips(self):
        result = self.edit(
            "function", "do_work",
            "fn do_work() -> f64 {\n    0.0 // ünïcode ✓ 日本語\n}\n",
        )
        self.assertIn("Replaced 'do_work'", result)
        text = self.source()
        self.assertIn("0.0 // ünïcode ✓ 日本語", text)
        # The rest of the file (including the fixture's UTF-8 lines
        # elsewhere is untouched) survives byte-for-byte around the edit.
        self.assertIn("fn helper() -> Result<(), std::io::Error> {", text)
        # The file is still valid UTF-8.
        self.target.read_bytes().decode("utf-8")


class WrapNodeRustTests(unittest.TestCase):
    """``code_wrap_node`` on ``.rs``: both structural transforms are
    rejected with actionable messages pointing at the idiomatic
    alternative; the file is never written.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "rust_sample.rs"
        shutil.copyfile(SAMPLE_RS, self.target)
        get_tree(self.target)

    def test_try_except_rejected_with_result_guidance(self):
        result = code_wrap_node(
            "rust_sample.rs", "function", "main", "try_except",
            self.root,
        )
        self.assertIn("error:", result)
        self.assertIn("Result", result)
        self.assertIn("'?'", result)
        self.assertIn("code_edit_node", result)
        # The file is untouched.
        self.assertEqual(
            self.target.read_bytes(), SAMPLE_RS.read_bytes(),
        )

    def test_decorator_rejected(self):
        result = code_wrap_node(
            "rust_sample.rs", "function", "main", "decorator",
            self.root, decorator="@cache",
        )
        self.assertIn("error:", result)
        self.assertIn("Rust has no decorators", result)
        self.assertIn("code_edit_node", result)
        # The file is untouched.
        self.assertEqual(
            self.target.read_bytes(), SAMPLE_RS.read_bytes(),
        )


class ValidateTransformTests(unittest.TestCase):
    def test_valid_rust_source_has_no_errors(self):
        self.assertEqual(
            RUST.validate_transform(b"fn main() {\n    println!(\"x\");\n}\n"),
            [],
        )

    def test_parse_error_is_reported(self):
        errors = RUST.validate_transform(b"fn main() {\n")
        self.assertEqual(len(errors), 1)
        line, message = errors[0]
        self.assertEqual(line, 1)
        self.assertIn("syntax error", message)


if __name__ == "__main__":
    unittest.main()
