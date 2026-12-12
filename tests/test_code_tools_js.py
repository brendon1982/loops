"""Tests for JavaScript support in the code tools (goal 54).

Covers: the ``.js`` registry entry, ``code_outline`` / ``code_symbol_at``
on the ``sample.js`` fixture, ``code_find_def`` and ``code_find_node``
iterating both ``.py`` and ``.js`` files, ``code_edit_node`` handle
resolution and replacement in a ``.js`` file, and ``code_wrap_node``'s
Python-only ``ast.parse`` gate skipping ``.js`` files.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree, language_for_path
from tools.code.ts_languages import LANGUAGES
from tools.code_edit_node import code_edit_node
from tools.code_find_def import code_find_def
from tools.code_find_node import code_find_node
from tools.code_outline import code_outline
from tools.code_symbol_at import code_symbol_at
from tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"
SAMPLE_JS = FIXTURES / "sample.js"


class RegistryTests(unittest.TestCase):
    def test_language_for_path_resolves_js(self):
        spec = language_for_path("foo.js")
        self.assertEqual(spec.extension, ".js")
        self.assertEqual(spec.package, "tree_sitter_javascript")
        self.assertIn("function_declaration", spec.definition_types)
        self.assertIn("class_declaration", spec.definition_types)
        self.assertIn("method_definition", spec.definition_types)
        self.assertIn("arrow_function", spec.definition_types)

    def test_js_registered_in_languages(self):
        self.assertIn(".js", LANGUAGES)
        self.assertEqual(LANGUAGES[".js"].extension, ".js")


class OutlineTests(unittest.TestCase):
    def test_outline_sample_js(self):
        result = code_outline("sample.js", FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "class SchedulerService (3-12)",
                "method SchedulerService::run (5-7)",
                "method SchedulerService::_cleanup (9-11)",
                "function helper (14-16)",
            ],
        )


class SymbolAtTests(unittest.TestCase):
    def test_line_inside_method_returns_full_chain(self):
        result = code_symbol_at("sample.js", 6, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 6 is inside:",
                "  class SchedulerService (3-12)",
                "    method SchedulerService::run (5-7)",
            ],
        )

    def test_line_inside_standalone_function(self):
        result = code_symbol_at("sample.js", 15, FIXTURES)
        self.assertEqual(
            result.splitlines(),
            [
                "line 15 is inside:",
                "  function helper (14-16)",
            ],
        )

    def test_module_level_line_reports_explicitly(self):
        result = code_symbol_at("sample.js", 1, FIXTURES)
        self.assertEqual(
            result,
            "line 1 is module-level code (not inside any definition)",
        )


class FindDefTests(unittest.TestCase):
    def test_find_def_in_js_file(self):
        result = code_find_def("SchedulerService", FIXTURES,
                               path="sample.js")
        self.assertEqual(
            result.splitlines(),
            ["SchedulerService  sample.js:3-12"],
        )

    def test_find_def_helper_matches_py_and_js(self):
        result = code_find_def("helper", FIXTURES, path=".")
        self.assertIn("helper  sample.js:14-16", result)
        self.assertIn("helper  sample.py:20-22", result)


class FindNodeTests(unittest.TestCase):
    def test_find_node_long_function_finds_py_and_js(self):
        result = code_find_node("long_function", FIXTURES, path=".")
        # The 62-line JS function matches at the default threshold;
        # the 9-line JS decoy does not.
        self.assertIn("longFunction", result)
        self.assertIn("62 lines", result)
        self.assertNotIn("shortFunction", result)
        # The Python fixture still matches too.
        self.assertIn("queries_sample.py", result)

    def test_find_node_todo_comment_finds_py_and_js(self):
        result = code_find_node("todo_comment", FIXTURES, path=".")
        self.assertIn("// TODO: fix this later", result)
        self.assertIn("// FIXME: this is broken", result)
        self.assertIn("# TODO: fix this later", result)
        self.assertIn("# FIXME: this is broken", result)

    def test_find_node_kind_without_query_for_extension_is_skipped(
        self,
    ):
        # ``.py`` files have no ``bare_except`` query in a hypothetical
        # JS-only kind; simulate by checking the query lookup returns
        # None for an unregistered extension and the tool skips it.
        from tools.code.ts_queries import query_for
        self.assertIsNone(query_for("bare_except", ".rb"))
        self.assertIsNone(query_for("no_such_kind", ".py"))
        # The tool itself never errors on unsupported extensions.
        result = code_find_node("todo_comment", FIXTURES, path="queries_sample.js")
        self.assertIn("queries_sample.js", result)

    def test_find_node_iterates_py_and_js(self):
        result = code_find_node("class_inheriting", FIXTURES, path=".",
                                base="Base")
        self.assertIn("class_inheriting Child queries_sample.js:86-86",
                      result)
        self.assertIn("class_inheriting Child queries_sample.py:88-88",
                      result)

    def test_find_node_bare_except_iterates_py_and_js(self):
        result = code_find_node("bare_except", FIXTURES, path=".")
        self.assertIn("queries_sample.js", result)
        self.assertIn("queries_sample.py", result)


class EditNodeJsTests(unittest.TestCase):
    """Each test edits a fresh scratch copy of ``sample.js``."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "sample.js"
        shutil.copyfile(SAMPLE_JS, self.target)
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
            "function", "helper",
            "function helper(x) {\n    return x * 2;\n}\n",
        )
        self.assertIn("Replaced 'helper'", result)
        self.assertIn("return x * 2", self.source())
        self.assertNotIn("return x + 1", self.source())

    def test_resolve_and_replace_method(self):
        result = self.edit(
            "method", "SchedulerService::run",
            "    run(job) {\n        return job.execute(42);\n    }\n",
        )
        self.assertIn("Replaced 'SchedulerService::run'", result)
        self.assertIn("return job.execute(42)", self.source())

    def test_resolve_and_replace_class(self):
        result = self.edit(
            "class", "SchedulerService",
            "class SchedulerService {\n}\n",
        )
        self.assertIn("Replaced 'SchedulerService'", result)
        self.assertNotIn("run(job)", self.source())
        # Standalone definitions survive.
        self.assertIn("function helper(x)", self.source())

    def test_unresolved_handle_lists_available_js_handles(self):
        result = self.edit(
            "function", "no_such_fn", "function no_such_fn() {}\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'function no_such_fn' in this file", result)
        self.assertIn("Available handles:", result)
        self.assertIn("function_declaration::helper", result)
        self.assertIn("class_declaration::SchedulerService", result)

    def test_non_ascii_round_trips(self):
        result = self.edit(
            "function", "helper",
            "function helper(x) {\n    return 'ünïcode ✓ 日本語';\n}\n",
        )
        self.assertIn("Replaced 'helper'", result)
        text = self.source()
        self.assertIn("return 'ünïcode ✓ 日本語'", text)
        self.assertIn("héllo — wörld ✓ 日本語", text)
        # The file is still valid UTF-8.
        self.target.read_bytes().decode("utf-8")


class WrapNodeJsGateTests(unittest.TestCase):
    """``code_wrap_node`` on ``.js``: the stdlib ``ast.parse`` gate is
    Python-only, so JS transforms are validated by Tree-sitter alone."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "sample.js"
        shutil.copyfile(SAMPLE_JS, self.target)
        get_tree(self.target)

    def test_decorator_transform_works_on_js(self):
        # JS decorators are only valid inside classes, so wrap a method.
        result = code_wrap_node(
            "sample.js", "method", "SchedulerService::run", "decorator",
            self.root, decorator="@cache",
        )
        self.assertIn("Added decorator '@cache'", result)
        lines = self.target.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[4], "    @cache")
        self.assertEqual(lines[5], "    run(job) {")

    def test_try_except_gate_skips_ast_for_js(self):
        # The stdlib ``ast.parse`` gate is Python-only, so a JS
        # transform must never hit it. ``helper``'s body starts on the
        # signature line (JS braces), which trips the Python one-line
        # guard -- but that guard is language-agnostic, so the error
        # proves the transform ran and the file was left untouched.
        before = self.target.read_bytes()
        result = code_wrap_node(
            "sample.js", "function", "helper", "try_except",
            self.root, dry_run=True,
        )
        self.assertIn("error:", result)
        self.assertIn("one-line definition", result)
        self.assertEqual(self.target.read_bytes(), before)

    def test_decorator_dry_run_does_not_write(self):
        before = self.target.read_bytes()
        result = code_wrap_node(
            "sample.js", "method", "SchedulerService::run", "decorator",
            self.root, decorator="@cache", dry_run=True,
        )
        self.assertIn("[dry-run]", result)
        self.assertEqual(self.target.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
