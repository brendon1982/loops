"""Tests for C# support in the code tools.

Covers: the ``.cs`` / ``.csx`` registry entries (same plugin instance
under both extensions), ``code_outline`` / ``code_symbol_at`` on the
``csharp_sample.cs`` fixture, ``code_search_def`` and
``code_search_node`` iterating ``.cs`` files, ``code_edit_node``
handle resolution and replacement in a ``.cs`` file (including
constructors, whose handles carry the method label), and
``code_wrap_node``'s C# try/catch and attribute transforms.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree, language_for_path
from tools.code.languages import CSHARP, PLUGINS
from tools.code_edit_node import code_edit_node
from tools.code_search_def import code_search_def
from tools.code_search_node import code_search_node
from tools.code_outline import code_outline
from tools.code_symbol_at import code_symbol_at
from tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"
SAMPLE_CS = FIXTURES / "csharp_sample.cs"


class RegistryTests(unittest.TestCase):
    def test_language_for_path_resolves_cs_and_csx(self):
        spec = language_for_path("foo.cs")
        self.assertEqual(spec.extension, ".cs")
        self.assertEqual(spec.package, "tree_sitter_c_sharp")
        self.assertIn("method_declaration", spec.definition_types)
        self.assertIn("constructor_declaration", spec.definition_types)
        self.assertIn("class_declaration", spec.definition_types)
        # .csx resolves to the same plugin instance; the plugin's
        # extension stays .cs (the registry is keyed by extension).
        self.assertIs(language_for_path("foo.csx"), spec)

    def test_csharp_registered_under_both_extensions(self):
        self.assertIn(".cs", PLUGINS)
        self.assertIn(".csx", PLUGINS)
        self.assertIs(PLUGINS[".cs"], CSHARP)
        self.assertIs(PLUGINS[".csx"], CSHARP)

    def test_csharp_queries(self):
        queries = PLUGINS[".cs"].queries()
        self.assertIn("long_function", queries)
        self.assertIn("todo_comment", queries)
        self.assertIn("bare_except", queries)
        # C# has no single-base inheritance query.
        self.assertNotIn("class_inheriting", queries)

    def test_csharp_supports_decorator(self):
        self.assertTrue(PLUGINS[".cs"].supports_decorator())


class OutlineTests(unittest.TestCase):
    def test_outline_sample_csharp(self):
        result = code_outline("csharp_sample.cs", FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "class Greeter (6-21)",
                "method Greeter::Greeter (10-13)",
                "method Greeter::Greet (16-20)",
                "class LoudGreeter (23-29)",
                "method LoudGreeter::Greet (25-28)",
                "class IShape (31-34)",
                "method IShape::Area (33-33)",
                "class Point (36-39)",
                "class Helper (41-47)",
                "method Helper::DoWork (43-46)",
                "class Entry (49-58)",
                "method Entry::Main (51-57)",
            ],
        )


class SymbolAtTests(unittest.TestCase):
    def test_line_inside_method_reports_class_chain(self):
        result = code_symbol_at("csharp_sample.cs", 17, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 17 is inside:",
                "  class Greeter (6-21)",
                "    method Greeter::Greet (16-20)",
            ],
        )

    def test_line_inside_constructor(self):
        result = code_symbol_at("csharp_sample.cs", 11, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 11 is inside:",
                "  class Greeter (6-21)",
                "    method Greeter::Greeter (10-13)",
            ],
        )

    def test_line_on_interface_signature(self):
        # The interface method has no body; only the interface
        # declaration is reported.
        result = code_symbol_at("csharp_sample.cs", 33, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 33 is inside:",
                "  class IShape (31-34)",
            ],
        )

    def test_module_level_line_reports_explicitly(self):
        result = code_symbol_at("csharp_sample.cs", 1, FIXTURES)
        self.assertEqual(
            result,
            "line 1 is module-level code (not inside any definition)",
        )


class SearchDefTests(unittest.TestCase):
    def test_search_def_class_name_is_a_prefix_match(self):
        # Substring matching: the constructor 'Greeter::Greeter'
        # contains 'Greeter' and matches too.
        result = code_search_def("Greeter", FIXTURES,
                                path="csharp_sample.cs")
        self.assertEqual(
            result.splitlines(),
            [
                "Greeter  csharp_sample.cs:6-21",
                "Greeter::Greeter  csharp_sample.cs:10-13",
            ],
        )

    def test_search_def_method_same_name_two_classes(self):
        result = code_search_def("Greet", FIXTURES,
                                path="csharp_sample.cs")
        self.assertEqual(
            result.splitlines(),
            [
                "Greeter::Greet  csharp_sample.cs:16-20",
                "LoudGreeter::Greet  csharp_sample.cs:25-28",
            ],
        )

    def test_search_def_workspace_includes_csharp(self):
        result = code_search_def("DoWork", FIXTURES, path=".")
        self.assertIn("Helper::DoWork  csharp_sample.cs:43-46", result)


class SearchNodeTests(unittest.TestCase):
    def test_search_node_todo_comment_in_csharp_file(self):
        result = code_search_node("todo_comment", FIXTURES,
                                path="csharp_sample.cs")
        self.assertEqual(
            result.splitlines(),
            [
                (
                    "todo_comment  csharp_sample.cs:5-5"
                    "  // TODO: add error handling"
                ),
                (
                    "todo_comment Greeter csharp_sample.cs:15-15"
                    "  // FIXME: use resources"
                ),
                (
                    "todo_comment Greeter::Greet csharp_sample.cs:18-18"
                    "  // TODO: localize"
                ),
            ],
        )

    def test_search_node_todo_comment_workspace_includes_csharp(self):
        result = code_search_node("todo_comment", FIXTURES, path=".")
        self.assertIn("csharp_sample.cs", result)

    def test_search_node_long_function_workspace_includes_csharp(self):
        result = code_search_node("long_function", FIXTURES, path=".",
                                min_lines=1)
        self.assertIn("Greeter::Greet csharp_sample.cs:17-20", result)
        self.assertIn("Entry::Main csharp_sample.cs:52-57", result)

    def test_search_node_bare_except_without_catch_reports_no_matches(self):
        # The fixture has no catch clauses; the ``bare_except`` query
        # matches only empty catch blocks, so the tool reports no
        # matches instead of crashing.
        result = code_search_node("bare_except", FIXTURES,
                                path="csharp_sample.cs")
        self.assertIn("No matches for kind 'bare_except'", result)

    def test_search_node_class_inheriting_has_no_csharp_query(self):
        result = code_search_node("class_inheriting", FIXTURES,
                                path="csharp_sample.cs", base="Greeter")
        self.assertIn("No matches for kind 'class_inheriting'", result)


class EditNodeCsharpTests(unittest.TestCase):
    """Each test edits a fresh scratch copy of ``csharp_sample.cs``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "csharp_sample.cs"
        shutil.copyfile(SAMPLE_CS, self.target)
        # Prime the parser cache for the scratch copy.
        get_tree(self.target)

    def edit(self, node_type, qual, new_text, **kwargs):
        return code_edit_node(
            self.target.name, node_type, qual, new_text, self.root, **kwargs
        )

    def source(self):
        return self.target.read_text(encoding="utf-8")

    def test_resolve_and_replace_method(self):
        result = self.edit(
            "method", "Greeter::Greet",
            "public void Greet()\n"
            "        {\n"
            "            System.Console.WriteLine(\"edited wörld\");\n"
            "        }\n",
        )
        self.assertIn("Replaced 'Greeter::Greet'", result)
        self.assertIn("edited wörld", self.source())
        # The other class's method survives.
        self.assertIn("public void Greet()", self.source())

    def test_resolve_and_replace_constructor(self):
        # Constructors carry the 'method' label (not 'function').
        result = self.edit(
            "method", "Greeter::Greeter",
            "public Greeter(string name)\n"
            "        {\n"
            "            _name = name + \"!\";\n"
            "        }\n",
        )
        self.assertIn("Replaced 'Greeter::Greeter'", result)
        self.assertIn("_name = name + \"!\";", self.source())

    def test_resolve_and_replace_class(self):
        result = self.edit(
            "class", "LoudGreeter",
            "public class LoudGreeter\n"
            "    {\n"
            "        public void Hi()\n"
            "        {\n"
            "            System.Console.WriteLine(\"hi\");\n"
            "        }\n"
            "    }\n",
        )
        self.assertIn("Replaced 'LoudGreeter'", result)
        self.assertNotIn("HELLO wörld", self.source())
        # Standalone definitions survive.
        self.assertIn("public static class Entry", self.source())

    def test_unresolved_handle_lists_available_csharp_handles(self):
        result = self.edit(
            "method", "Nope", "public void Nope() {}\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'method Nope' in this file", result)
        self.assertIn("Available handles:", result)
        self.assertIn(
            "method_declaration::Greeter::Greet", result)
        self.assertIn(
            "constructor_declaration::Greeter::Greeter", result)
        self.assertIn(
            "class_declaration::Greeter", result)
        self.assertIn(
            "struct_declaration::Point", result)

    def test_non_ascii_round_trips(self):
        result = self.edit(
            "method", "Greeter::Greet",
            "public void Greet()\n"
            "        {\n"
            "            System.Console.WriteLine(\"ünïcode ✓ 日本語\");\n"
            "        }\n",
        )
        self.assertIn("Replaced 'Greeter::Greet'", result)
        text = self.source()
        self.assertIn("ünïcode ✓ 日本語", text)
        # The other class's UTF-8 line survives.
        self.assertIn("HELLO wörld", text)
        # The file is still valid UTF-8.
        self.target.read_bytes().decode("utf-8")


class WrapNodeCsharpTests(unittest.TestCase):
    """``code_wrap_node`` on ``.cs``: the try/catch transform must
    produce valid C# (no Tree-sitter errors), and the decorator
    transform inserts an attribute line.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "csharp_sample.cs"
        shutil.copyfile(SAMPLE_CS, self.target)
        # Normalize the copied fixture to LF so the line-number
        # assertions below do not depend on checkout line endings
        # (git's core.autocrlf may hand a CRLF fixture on disk). The
        # transform is line-ending aware either way; covered directly
        # by tests/test_code_tools_newline.py.
        self.target.write_bytes(
            self.target.read_bytes().replace(b"\r\n", b"\n")
        )
        get_tree(self.target)

    def _assert_parses_cleanly(self):
        tree = get_tree(self.target)
        self.assertEqual(
            tree.root_node.has_error, False,
            msg=(
                f"Transformed C# has syntax errors: {tree.root_node}"
            ),
        )

    def test_try_except_transform_works_on_method(self):
        result = code_wrap_node(
            "csharp_sample.cs", "method", "Greeter::Greet", "try_except",
            self.root,
        )
        self.assertIn("Wrapped 'Greeter::Greet'", result)
        self.assertIn("lines 16-20, now 16-24", result)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("try {", text)
        # The default handler re-throws, keeping the wrap
        # behavior-preserving.
        self.assertIn("throw;", text)
        self.assertIn("catch (e)", text)
        self._assert_parses_cleanly()

    def test_try_except_dry_run_does_not_write(self):
        before = self.target.read_bytes()
        result = code_wrap_node(
            "csharp_sample.cs", "method", "Greeter::Greet", "try_except",
            self.root, dry_run=True,
        )
        self.assertIn("[dry-run]", result)
        self.assertEqual(self.target.read_bytes(), before)

    def test_try_except_custom_catch_param(self):
        # For C#, except_clause maps to the catch parameter name.
        result = code_wrap_node(
            "csharp_sample.cs", "method", "LoudGreeter::Greet",
            "try_except", self.root, except_clause="ex",
        )
        self.assertIn("Wrapped 'LoudGreeter::Greet'", result)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("catch (ex)", text)
        self.assertIn("throw;", text)
        self._assert_parses_cleanly()

    def test_decorator_transform_inserts_attribute(self):
        result = code_wrap_node(
            "csharp_sample.cs", "method", "Helper::DoWork", "decorator",
            self.root, decorator="Cache",
        )
        self.assertIn("Added decorator 'Cache'", result)
        self.assertIn("Helper::DoWork", result)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn("[Cache]", text)
        self._assert_parses_cleanly()

    def test_decorator_rejects_stacking_on_existing_attribute(self):
        source_with_attribute = (
            "public class A\n"
            "{\n"
            "    [Obsolete]\n"
            "    public void M()\n"
            "    {\n"
            "        System.Console.WriteLine(\"x\");\n"
            "    }\n"
            "}\n"
        )
        self.target.write_text(source_with_attribute, encoding="utf-8")
        get_tree(self.target)
        result = code_wrap_node(
            "csharp_sample.cs", "method", "A::M",
            "decorator", self.root, decorator="Cache",
        )
        self.assertIn("error:", result)
        self.assertIn("already has an attribute", result)
        self.assertIn("code_edit_node", result)
        # The file is untouched.
        self.assertEqual(
            self.target.read_text(encoding="utf-8"), source_with_attribute,
        )

    def test_decorator_requires_parameter(self):
        result = code_wrap_node(
            "csharp_sample.cs", "method", "Helper::DoWork", "decorator",
            self.root,
        )
        self.assertIn("error:", result)
        self.assertIn("'decorator' parameter", result)
        # Compare against the LF-normalized fixture (setUp normalizes
        # the copy; the committed blob's checkout line endings depend
        # on core.autocrlf).
        self.assertEqual(
            self.target.read_bytes(),
            SAMPLE_CS.read_bytes().replace(b"\r\n", b"\n"),
        )


class ValidateTransformTests(unittest.TestCase):
    def test_valid_csharp_source_has_no_errors(self):
        self.assertEqual(
            CSHARP.validate_transform(
                b"public class A\n{\n    public void M() { }\n}\n"
            ),
            [],
        )

    def test_parse_error_is_reported(self):
        errors = CSHARP.validate_transform(b"public class A {")
        self.assertGreaterEqual(len(errors), 1)
        line, message = errors[0]
        self.assertEqual(line, 1)
        self.assertIn("syntax error", message)


if __name__ == "__main__":
    unittest.main()
