"""Tests for the `code_edit_node` tool (tools/code_edit_node.py).

Covers: method replacement with cache invalidation, whole-class
replacement, ambiguity rejection, unresolved-handle errors listing
available handles, actionable type-mismatch errors, invalid
replacement text leaving the file untouched, non-ASCII round-trips,
sequential edits, dry-run mode, and the replacement line cap.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree
from tools.code_edit_node import code_edit_node

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"
EDIT_SAMPLE = FIXTURES / "edit_sample.py"


class EditNodeTestCase(unittest.TestCase):
    """Base class: each test edits a fresh scratch copy of the fixture."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.target = self.root / "edit_sample.py"
        shutil.copyfile(EDIT_SAMPLE, self.target)
        # Prime the parser cache for the scratch copy.
        get_tree(self.target)

    def edit(self, node_type, qual, new_text, **kwargs):
        return code_edit_node(
            self.target.name, node_type, qual, new_text, self.root, **kwargs
        )

    def source(self):
        return self.target.read_text(encoding="utf-8")


class MethodReplacementTests(EditNodeTestCase):
    def test_replace_method_body(self):
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n"
            "        \"\"\"Replaced.\"\"\"\n"
            "        return 42\n",
        )
        self.assertIn("Replaced 'Widget::spin'", result)
        self.assertIn("was lines 13-15, 3 lines", result)
        self.assertIn("with 3 lines", result)
        text = self.source()
        self.assertIn("return 42", text)
        self.assertNotIn("return 1", text)
        # The rest of the file is intact.
        self.assertIn("def stop(self):", text)
        self.assertIn("def standalone(x):", text)

    def test_cache_invalidated_after_write(self):
        self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n        return 99\n",
        )
        # A fresh parse (cache was invalidated) reflects the edit.
        tree = get_tree(self.target)
        self.assertIn("return 99", tree.root_node.text.decode("utf-8"))

    def test_replace_whole_class(self):
        result = self.edit(
            "class",
            "Widget",
            "class Widget:\n"
            "    pass\n",
        )
        self.assertIn("Replaced 'Widget'", result)
        text = self.source()
        self.assertIn("class Widget:\n    pass", text)
        self.assertNotIn("def spin", text)
        self.assertNotIn("def stop", text)
        # Standalone definitions survive.
        self.assertIn("def standalone(x):", text)

    def test_replace_standalone_function(self):
        result = self.edit(
            "function",
            "standalone",
            "def standalone(x):\n    return x * 2\n",
        )
        self.assertIn("Replaced 'standalone'", result)
        self.assertIn("return x * 2", self.source())


class HandleErrorTests(EditNodeTestCase):
    def test_ambiguous_handle_rejected(self):
        # Append a second 'standalone' definition -> ambiguity.
        text = self.source()
        self.target.write_text(
            text + "\n\ndef standalone(x):\n    return x\n",
            encoding="utf-8",
        )
        result = self.edit(
            "function", "standalone", "def standalone(x):\n    pass\n"
        )
        self.assertIn("error:", result)
        self.assertIn("matches 2 definitions", result)
        self.assertIn("Use code_outline to inspect, or rename one first.",
                      result)
        # Nothing was written.
        self.assertEqual(self.source(), text + "\n\ndef standalone(x):\n"
                         "    return x\n")

    def test_unresolved_handle_lists_available(self):
        result = self.edit(
            "function", "no_such_fn", "def no_such_fn():\n    pass\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'function no_such_fn' in this file", result)
        self.assertIn("Available handles:", result)
        self.assertIn("function_definition::Widget::spin", result)
        self.assertIn("class_definition::Widget", result)
        self.assertIn("Use code_outline to see the file's structure.",
                      result)

    def test_type_mismatch_is_actionable(self):
        result = self.edit(
            "function", "Widget", "def Widget():\n    pass\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'function Widget' in this file", result)
        self.assertIn("class_definition::Widget", result)

    def test_method_type_requires_qualifier(self):
        # 'standalone' is a function, not a method.
        result = self.edit(
            "method", "standalone", "def standalone(x):\n    pass\n"
        )
        self.assertIn("error:", result)
        self.assertIn("No 'method standalone' in this file", result)

    def test_invalid_node_type_rejected(self):
        result = self.edit(
            "variable", "Widget", "x = 1\n"
        )
        self.assertIn("error: node_type must be one of", result)


class InvalidReplacementTests(EditNodeTestCase):
    def test_syntax_error_leaves_file_untouched(self):
        before = self.source()
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self)\n        return 1\n",  # missing colon
        )
        self.assertIn("error:", result)
        self.assertIn("syntax errors near line", result)
        self.assertIn("The file was NOT modified.", result)
        self.assertEqual(self.source(), before)

    def test_line_cap_enforced(self):
        big = "def standalone(x):\n" + "".join(
            f"    y{i} = {i}\n" for i in range(60)
        )
        result = self.edit("function", "standalone", big)
        self.assertIn("error:", result)
        self.assertIn("over the cap of 50", result)
        self.assertIn("codeEditNodeMaxReplacements", result)

    def test_custom_cap(self):
        text = "def standalone(x):\n    return x\n"
        result = self.edit("function", "standalone", text,
                           max_replacement_lines=1)
        self.assertIn("over the cap of 1", result)


class ReplacementMustDefineTargetTests(EditNodeTestCase):
    """The replacement must define the target node, not just parse.

    A spliced file can still parse cleanly while the target node has
    silently vanished: orphaned code merges into a neighbouring
    definition as unreachable-but-valid statements. The tool must
    reject that instead of reporting success and leaving the node gone.
    """

    def test_replacement_without_def_leaves_file_untouched(self):
        before = self.source()
        # Replace 'standalone' with text that does NOT define it.
        result = self.edit("function", "standalone", "    return x * 2\n")
        self.assertIn("error:", result)
        self.assertIn("does not define", result)
        self.assertIn("standalone", result)
        self.assertIn("The file was NOT modified.", result)
        # Nothing was written.
        self.assertEqual(self.source(), before)

    def test_vanished_node_is_not_reported_as_success(self):
        # The buggy behaviour: the edit 'succeeds' and standalone is
        # gone. After the fix this must be an error, never success.
        result = self.edit("function", "standalone", "    return x * 2\n")
        self.assertNotIn("Replaced 'standalone'", result)
        # The node must still resolve after the (rejected) edit.
        text = self.source()
        self.assertIn("def standalone(x):", text)

    def test_method_replacement_without_def_rejected(self):
        before = self.source()
        result = self.edit(
            "method", "Widget::spin", "        return 99\n"
        )
        self.assertIn("error:", result)
        self.assertIn("does not define", result)
        self.assertIn("Widget::spin", result)
        self.assertEqual(self.source(), before)

    def test_class_replacement_without_def_rejected(self):
        before = self.source()
        result = self.edit("class", "Widget", "    pass\n")
        self.assertIn("error:", result)
        self.assertIn("does not define", result)
        self.assertIn("Widget", result)
        self.assertEqual(self.source(), before)

    def test_renaming_a_function_is_rejected(self):
        # Replacing 'standalone' with a definition of a DIFFERENT name
        # does not define 'standalone' -> rejected, file untouched.
        before = self.source()
        result = self.edit(
            "function", "standalone", "def renamed(x):\n    return x\n"
        )
        self.assertIn("error:", result)
        self.assertIn("does not define", result)
        self.assertIn("standalone", result)
        self.assertEqual(self.source(), before)

    def test_dry_run_also_rejects_missing_def(self):
        before = self.source()
        result = self.edit(
            "function", "standalone", "    return x * 2\n", dry_run=True
        )
        self.assertIn("error:", result)
        self.assertIn("does not define", result)
        self.assertEqual(self.source(), before)

    def test_valid_replacement_still_succeeds(self):
        # Guard against over-rejection: a proper replacement works.
        result = self.edit(
            "function", "standalone", "def standalone(x):\n    return 0\n"
        )
        self.assertIn("Replaced 'standalone'", result)
        self.assertIn("return 0", self.source())


class DryRunTests(EditNodeTestCase):
    def test_dry_run_does_not_write(self):
        before = self.source()
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n        return 7\n",
            dry_run=True,
        )
        self.assertIn("[dry-run]", result)
        self.assertIn("The file was NOT modified.", result)
        self.assertEqual(self.source(), before)

    def test_default_dry_run_setting(self):
        before = self.source()
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n        return 7\n",
            default_dry_run=True,
        )
        self.assertIn("[dry-run]", result)
        self.assertEqual(self.source(), before)

    def test_dry_run_false_overrides_setting(self):
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n        return 7\n",
            default_dry_run=True,
            dry_run=False,
        )
        self.assertNotIn("[dry-run]", result)
        self.assertIn("return 7", self.source())


class NonAsciiTests(EditNodeTestCase):
    def test_non_ascii_round_trips(self):
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n        return 'ünïcode ✓'\n",
        )
        self.assertIn("Replaced 'Widget::spin'", result)
        text = self.source()
        self.assertIn("return 'ünïcode ✓'", text)
        self.assertIn("héllo — wörld ✓", text)
        # The file is still valid UTF-8 and parses.
        self.target.read_bytes().decode("utf-8")

    def test_non_ascii_file_not_modified_on_error(self):
        before = self.target.read_bytes()
        self.edit("function", "standalone", "def standalone(x)\n    pass\n")
        self.assertEqual(self.target.read_bytes(), before)


class SequentialEditTests(EditNodeTestCase):
    def test_handles_survive_intervening_edits(self):
        # First edit: replace the class with a shorter version.
        self.edit(
            "class",
            "Widget",
            "class Widget:\n"
            "    def spin(self):\n"
            "        return 1\n",
        )
        # The class shrank; 'Widget::spin' now resolves at a new line.
        result = self.edit(
            "method",
            "Widget::spin",
            "    def spin(self):\n        return 2\n",
        )
        self.assertIn("Replaced 'Widget::spin'", result)
        text = self.source()
        self.assertIn("return 2", text)
        self.assertNotIn("return 1", text)
        # The standalone function is still editable by handle.
        result = self.edit(
            "function", "standalone", "def standalone(x):\n    return 0\n"
        )
        self.assertIn("Replaced 'standalone'", result)
        self.assertIn("return 0", self.source())


class PathErrorTests(EditNodeTestCase):
    def test_missing_file(self):
        result = code_edit_node(
            "nope.py", "function", "x", "def x():\n    pass\n", self.root
        )
        self.assertIn("error: no such file: nope.py", result)

    def test_path_escaping_workspace_rejected(self):
        result = code_edit_node(
            "..", "function", "x", "def x():\n    pass\n", self.root
        )
        self.assertIn("error: path escapes the workspace", result)

    def test_empty_path_rejected(self):
        result = code_edit_node(
            "  ", "function", "x", "def x():\n    pass\n", self.root
        )
        self.assertIn("error: path must not be empty", result)


if __name__ == "__main__":
    unittest.main()
