"""Tests for the `code_symbol_at` tool (tools/code_tools/code_symbol_at.py).

Covers: the full class > method chain for a line inside a method, the
standalone-function case, the module-level "not inside any definition"
report, the actionable out-of-range error, syntax-error reporting for
``broken.py``, and the shared error patterns (unsupported extension,
missing file, empty path, workspace escape).
"""

import tempfile
import unittest
from pathlib import Path

from tools.code_tools.code_symbol_at import code_symbol_at

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"
SAMPLE = FIXTURES / "sample.py"
BROKEN = FIXTURES / "broken.py"


def symbol_at(path, line, workspace=FIXTURES):
    """Call the tool with `path` relative to `workspace`."""
    return code_symbol_at(str(path), line, workspace)


class InsideMethodTests(unittest.TestCase):
    def test_line_inside_method_returns_full_chain(self):
        # sample.py: class SchedulerService (8-17), method run (11-13).
        result = symbol_at(SAMPLE, 12)
        self.assertEqual(
            result.splitlines(),
            [
                "line 12 is inside:",
                "  class SchedulerService (8-17)",
                "    method SchedulerService::run (11-13)",
            ],
        )

    def test_line_inside_private_method(self):
        # _cleanup is at lines 15-17.
        result = symbol_at(SAMPLE, 16)
        self.assertEqual(
            result.splitlines(),
            [
                "line 16 is inside:",
                "  class SchedulerService (8-17)",
                "    method SchedulerService::_cleanup (15-17)",
            ],
        )

    def test_class_header_line_reports_class_only(self):
        # Line 8 is the class header itself.
        result = symbol_at(SAMPLE, 8)
        self.assertEqual(
            result.splitlines(),
            [
                "line 8 is inside:",
                "  class SchedulerService (8-17)",
            ],
        )


class StandaloneFunctionTests(unittest.TestCase):
    def test_line_inside_standalone_function(self):
        # helper is at lines 20-22.
        result = symbol_at(SAMPLE, 21)
        self.assertEqual(
            result.splitlines(),
            [
                "line 21 is inside:",
                "  function helper (20-22)",
            ],
        )

    def test_decorated_function_line(self):
        # decorated is at lines 26-28 (decorator on line 25).
        result = symbol_at(SAMPLE, 27)
        self.assertEqual(
            result.splitlines(),
            [
                "line 27 is inside:",
                "  function decorated (26-28)",
            ],
        )


class ModuleLevelTests(unittest.TestCase):
    def test_module_level_line_reports_explicitly(self):
        # Line 19 is blank module-level code between definitions.
        result = symbol_at(SAMPLE, 19)
        self.assertEqual(
            result,
            "line 19 is module-level code (not inside any definition)",
        )

    def test_first_line_module_level(self):
        result = symbol_at(SAMPLE, 1)
        self.assertEqual(
            result,
            "line 1 is module-level code (not inside any definition)",
        )


class OutOfRangeTests(unittest.TestCase):
    def test_out_of_range_is_actionable(self):
        result = symbol_at(SAMPLE, 9999)
        self.assertEqual(
            result,
            "line 9999 is beyond the end of the file (31 lines). "
            "Use code_outline to see the file's structure.",
        )

    def test_line_zero_rejected(self):
        self.assertIn("line must be at least 1", symbol_at(SAMPLE, 0))

    def test_non_integer_line_rejected(self):
        self.assertIn("line must be an integer", symbol_at(SAMPLE, "12"))


class BrokenFileTests(unittest.TestCase):
    def test_syntax_errors_reported_with_line_numbers(self):
        result = symbol_at(BROKEN, 5)
        lines = result.splitlines()
        self.assertTrue(lines[0].startswith("warning:"))
        self.assertIn("syntax errors", lines[0])
        # Parse errors are reported with line numbers.
        self.assertTrue(any("line 4" in line for line in lines))
        self.assertTrue(any("line 8" in line for line in lines))


class ErrorBehaviorTests(unittest.TestCase):
    def test_unsupported_extension_is_actionable(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "thing.txt").write_text("hello", encoding="utf-8")
            result = code_symbol_at("thing.txt", 1, workspace)
            self.assertIn("Unsupported file type '.txt'", result)
            self.assertIn(
                "code_symbol_at supports: .cs, .csx, .go, .js, .py, .rs",
                result,
            )
            self.assertIn("Use read_file for other file types", result)

    def test_missing_file(self):
        result = code_symbol_at("nope.py", 1, FIXTURES)
        self.assertIn("error: no such file", result)

    def test_empty_path(self):
        self.assertIn("error: path must not be empty",
                      code_symbol_at("", 1, FIXTURES))

    def test_path_escape_rejected(self):
        result = code_symbol_at("../outside.py", 1, FIXTURES)
        self.assertIn("escapes the workspace", result)


if __name__ == "__main__":
    unittest.main()
