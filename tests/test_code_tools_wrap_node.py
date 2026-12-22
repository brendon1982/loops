"""Tests for the `code_wrap_node` tool (tools/code_wrap_node.py).

Covers: try_except wrapping (default and custom except clauses),
decorator insertion on methods and standalone functions, nested
indentation preservation, rejection of invalid targets (classes,
already-decorated nodes, one-line defs), unresolved/ambiguous handle
errors matching the established patterns, dry-run mode, and the guarantee
that the resulting file parses cleanly in every success case.
"""

import ast
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree
from tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"
WRAP_SAMPLE = FIXTURES / "wrap_sample.py"


class WrapNodeTestCase(unittest.TestCase):
    """Base class: each test transforms a fresh scratch copy."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "wrap_sample.py"
        shutil.copyfile(WRAP_SAMPLE, self.target)
        # Prime the parser cache for the scratch copy.
        get_tree(self.target)

    def wrap(self, node_type, qual, transform, **kwargs):
        return code_wrap_node(
            self.target.name, node_type, qual, transform, self.root, **kwargs
        )

    def source(self):
        return self.target.read_text(encoding="utf-8")

    def assertParses(self):
        """The file on disk must be valid Python."""
        ast.parse(self.source())


class TryExceptTestCase(WrapNodeTestCase):
    """The ``try_except`` transform."""

    def test_wraps_function_body(self):
        result = self.wrap("function", "standalone", "try_except")
        self.assertIn("Wrapped 'standalone'", result)
        self.assertParses()
        text = self.source()
        self.assertIn("    try:\n", text)
        self.assertIn("    except Exception:\n", text)
        self.assertIn("        raise\n", text)
        # The original body statements are still present, indented one
        # level deeper than before.
        self.assertIn('        """A standalone function."""\n', text)
        self.assertIn("        return x + 1\n", text)

    def test_custom_except_clause(self):
        result = self.wrap(
            "method", "Widget::spin", "try_except",
            except_clause="(ValueError, TypeError)",
        )
        self.assertIn("try/except((ValueError, TypeError))", result)
        self.assertParses()
        text = self.source()
        self.assertIn("        except (ValueError, TypeError):\n", text)

    def test_nested_indentation_preserved(self):
        result = self.wrap("method", "Outer::Inner::deep", "try_except")
        self.assertIn("Wrapped 'Outer::Inner::deep'", result)
        self.assertParses()
        text = self.source()
        # try/except at the method body's indentation (12 spaces),
        # body one level deeper (16), handler body at 16.
        self.assertIn("            try:\n", text)
        self.assertIn('                """Method inside a class inside '
                      'another class."""\n', text)
        self.assertIn("                return 1\n", text)
        self.assertIn("            except Exception:\n", text)
        self.assertIn("                raise\n", text)

    def test_one_line_def_rejected(self):
        (self.root / "one.py").write_text(
            "def f(): return 1\n", encoding="utf-8"
        )
        result = code_wrap_node(
            "one.py", "function", "f", "try_except", self.root
        )
        self.assertTrue(result.startswith("error:"))
        self.assertIn("one-line", result)
        self.assertIn("code_edit_node", result)
        # File untouched.
        self.assertEqual(
            (self.root / "one.py").read_text(encoding="utf-8"),
            "def f(): return 1\n",
        )

    def test_empty_except_clause_rejected(self):
        result = self.wrap("function", "standalone", "try_except",
                           except_clause="   ")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("except_clause", result)
        self.assertIn("ValueError", result)  # actionable example


class DecoratorTestCase(WrapNodeTestCase):
    """The ``decorator`` transform."""

    def test_decorator_on_method(self):
        result = self.wrap("method", "Widget::stop", "decorator",
                           decorator="@staticmethod")
        self.assertIn("Added decorator '@staticmethod'", result)
        self.assertParses()
        text = self.source()
        self.assertIn("    @staticmethod\n    def stop(self):\n", text)

    def test_decorator_on_standalone_function(self):
        result = self.wrap("function", "standalone", "decorator",
                           decorator="@cache")
        self.assertIn("Added decorator '@cache'", result)
        self.assertParses()
        self.assertIn("@cache\ndef standalone(x):\n", self.source())

    def test_already_decorated_rejected(self):
        result = self.wrap("function", "decorated_fn", "decorator",
                           decorator="@extra")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("already decorated", result)
        self.assertIn("code_edit_node", result)
        # File untouched.
        self.assertIn("@decorator\ndef decorated_fn():\n", self.source())

    def test_decorator_must_start_with_at(self):
        result = self.wrap("function", "standalone", "decorator",
                           decorator="staticmethod")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("'@'", result)
        self.assertIn("'@staticmethod'", result)  # actionable example


class ValidationTestCase(WrapNodeTestCase):
    """Target validation and handle resolution (established patterns)."""

    def test_class_node_type_rejected(self):
        result = self.wrap("class", "Widget", "decorator",
                           decorator="@x")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("node_type must be 'function' or 'method'", result)
        self.assertIn("code_edit_node", result)

    def test_unknown_transform_rejected(self):
        result = self.wrap("function", "standalone", "extract_function")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("transform must be one of", result)

    def test_unresolved_handle_lists_available(self):
        result = self.wrap("function", "nope", "try_except")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("No 'function nope' in this file", result)
        self.assertIn("Available handles:", result)
        self.assertIn("function_definition::standalone", result)
        self.assertIn("class_definition::Widget", result)

    def test_ambiguous_handle_rejected(self):
        (self.root / "dup.py").write_text(
            "def dup():\n    return 1\n\n"
            "class A:\n    def dup(self):\n        return 2\n\n"
            "class B:\n    def dup(self):\n        return 3\n",
            encoding="utf-8",
        )
        result = code_wrap_node(
            "dup.py", "method", "dup", "try_except", self.root
        )
        self.assertTrue(result.startswith("error:"))
        self.assertIn("Available handles:", result)
        self.assertIn("function_definition::A::dup", result)
        self.assertIn("function_definition::B::dup", result)

    def test_missing_decorator_parameter(self):
        result = self.wrap("function", "standalone", "decorator")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("'decorator' parameter", result)

    def test_missing_file(self):
        result = code_wrap_node(
            "nope.py", "function", "x", "try_except", self.root
        )
        self.assertTrue(result.startswith("error:"))
        self.assertIn("no such file", result)

    def test_path_escape_rejected(self):
        result = code_wrap_node(
            "../outside.py", "function", "x", "try_except", self.root
        )
        self.assertTrue(result.startswith("error:"))
        self.assertIn("escapes the workspace", result)


class DryRunTestCase(WrapNodeTestCase):
    """Dry-run mode reports without writing."""

    def test_dry_run_does_not_write(self):
        before = self.source()
        result = self.wrap("function", "standalone", "try_except",
                           dry_run=True)
        self.assertTrue(result.startswith("[dry-run]"))
        self.assertIn("Wrapped 'standalone'", result)
        self.assertIn("NOT modified", result)
        self.assertEqual(self.source(), before)

    def test_default_dry_run_setting(self):
        before = self.source()
        result = self.wrap("function", "standalone", "try_except",
                           default_dry_run=True)
        self.assertTrue(result.startswith("[dry-run]"))
        self.assertEqual(self.source(), before)

    def test_dry_run_false_overrides_setting(self):
        result = self.wrap("function", "standalone", "try_except",
                           dry_run=False, default_dry_run=True)
        self.assertFalse(result.startswith("[dry-run]"))
        self.assertParses()


class OutputFormatTestCase(WrapNodeTestCase):
    """Success output confirms what changed with line ranges."""

    def test_summary_reports_line_ranges(self):
        result = self.wrap("function", "standalone", "try_except")
        self.assertIn("was lines 8-10, now 8-13", result)

    def test_decorator_summary_reports_line_ranges(self):
        result = self.wrap("function", "standalone", "decorator",
                           decorator="@cache")
        self.assertIn("was lines 8-10, now 9-11", result)


if __name__ == "__main__":
    unittest.main()
