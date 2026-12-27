"""Tests for the `code_search_def` tool (tools/code_tools/code_search_def.py).

Covers: exact matches with correct qualified names and ranges on the
committed fixtures, decoy variables not matching, the ``path``
restriction, the actionable no-match error, the syntax-error skip note,
the result cap and byte budget, and the whole-workspace performance
budget.
"""

import tempfile
import time
import unittest
from pathlib import Path

from tools.code_tools.code_search_def import code_search_def

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"
SAMPLE = FIXTURES / "sample.py"
DEFS_SAMPLE = FIXTURES / "defs_sample.py"
BROKEN = FIXTURES / "broken.py"


def find(name, workspace=FIXTURES, **kwargs):
    """Call the tool with `path` relative to `workspace`."""
    return code_search_def(name, workspace, **kwargs)


class ExactMatchTests(unittest.TestCase):
    def test_class_and_method_matches(self):
        result = find("Foo", workspace=FIXTURES, path="defs_sample.py")
        self.assertEqual(
            result.splitlines(),
            ["Foo  defs_sample.py:9-18"],
        )

    def test_method_qualified_name_and_range(self):
        result = find("bar", workspace=FIXTURES, path="defs_sample.py")
        self.assertEqual(
            result.splitlines(),
            ["Foo::bar  defs_sample.py:12-14"],
        )

    def test_standalone_function(self):
        result = find("quux", workspace=FIXTURES, path="defs_sample.py")
        self.assertEqual(
            result.splitlines(),
            ["quux  defs_sample.py:21-23"],
        )

    def test_decorated_function_matched_once(self):
        result = find("decorated_fn", workspace=FIXTURES,
                      path="defs_sample.py")
        self.assertEqual(
            result.splitlines(),
            ["decorated_fn  defs_sample.py:27-29"],
        )

    def test_ranges_point_at_real_source_lines(self):
        lines = DEFS_SAMPLE.read_text(encoding="utf-8").splitlines()
        for symbol in ("Foo", "bar", "quux", "decorated_fn"):
            result = find(symbol, workspace=FIXTURES, path="defs_sample.py")
            qual, rest = result.split("  ", 1)
            span = rest.rsplit(":", 1)[1]
            start, end = (int(part) for part in span.split("-"))
            self.assertLessEqual(start, end)
            self.assertTrue(lines[start - 1].strip())
            self.assertTrue(lines[end - 1].strip())
            self.assertIn(qual.split("::")[-1], lines[start - 1])

    def test_sample_fixture_scheduler_service(self):
        result = find("SchedulerService", workspace=FIXTURES,
                      path="sample.py")
        self.assertEqual(
            result.splitlines(),
            ["SchedulerService  sample.py:8-17"],
        )


class DecoyTests(unittest.TestCase):
    def test_decoy_variable_not_matched(self):
        # FooConfig / FooRegistry are variables, not definitions.
        result = find("FooConfig", workspace=FIXTURES, path="defs_sample.py")
        self.assertIn("No definition named 'FooConfig' found", result)
        result = find("Foo", workspace=FIXTURES, path="defs_sample.py")
        self.assertNotIn("FooConfig", result)
        self.assertNotIn("FooRegistry", result)

    def test_no_substring_matching(self):
        # Searching for 'Foo' must not match 'FooConfig' or 'FooRegistry'
        # (they are variables anyway), and 'quux' must not match
        # 'quux_helper'.
        result = find("quux", workspace=FIXTURES, path="defs_sample.py")
        self.assertNotIn("quux_helper", result)
        self.assertEqual(len(result.splitlines()), 1)


class PathRestrictionTests(unittest.TestCase):
    def test_path_restricts_to_one_file(self):
        # SchedulerService exists only in sample.py; restricting to
        # defs_sample.py must find nothing.
        result = find("SchedulerService", workspace=FIXTURES,
                      path="defs_sample.py")
        self.assertIn("No definition named 'SchedulerService' found",
                      result)

    def test_directory_restriction(self):
        result = find("helper", workspace=FIXTURES, path=".")
        self.assertEqual(
            result.splitlines(),
            [
                "helper  rust_sample.rs:133-135",
                "helper  sample.js:14-16",
                "helper  sample.py:20-22",
                "Skipped 1 file(s) with syntax errors.",
            ],
        )

    def test_path_escaping_workspace_rejected(self):
        result = find("Foo", workspace=FIXTURES, path="..")
        self.assertIn("error: path escapes the workspace", result)

    def test_missing_path_rejected(self):
        result = find("Foo", workspace=FIXTURES, path="nope.py")
        self.assertIn("error: no such file or directory: nope.py", result)


class ErrorTests(unittest.TestCase):
    def test_no_match_message_is_actionable(self):
        result = find("NoSuchSymbol", workspace=FIXTURES,
                      path="defs_sample.py")
        self.assertEqual(
            result,
            "No definition named 'NoSuchSymbol' found. Check spelling, "
            "or use code_search_node to search by structure.",
        )

    def test_empty_name_rejected(self):
        result = find("   ", workspace=FIXTURES)
        self.assertIn("error: name must not be empty", result)

    def test_syntax_error_files_skipped_and_counted(self):
        # broken.py has syntax errors; searching the fixtures directory
        # must still find matches and note the skipped file.
        result = find("SchedulerService", workspace=FIXTURES, path=".")
        self.assertIn("SchedulerService  sample.py:8-17", result)
        self.assertIn("Skipped 1 file(s) with syntax errors.", result)


class CapTests(unittest.TestCase):
    def test_result_cap_reports_true_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(5):
                (root / f"mod{i}.py").write_text(
                    f"def dup():\n    return {i}\n", encoding="utf-8"
                )
            result = code_search_def("dup", root, max_results=2)
            lines = result.splitlines()
            self.assertEqual(len(lines), 3)
            self.assertTrue(lines[0].startswith("dup  mod0.py:1-2"))
            self.assertTrue(lines[1].startswith("dup  mod1.py:1-2"))
            self.assertIn("3 more matches not shown", lines[2])
            self.assertIn("cap: 2 results", lines[2])

    def test_byte_budget_truncates_with_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(5):
                (root / f"mod{i}.py").write_text(
                    f"def dup():\n    return {i}\n", encoding="utf-8"
                )
            result = code_search_def("dup", root, max_bytes=60)
            self.assertIn("byte budget: 60 bytes", result)
            body = [line for line in result.splitlines()
                    if not line.startswith("...")]
            self.assertTrue(body)
            self.assertLessEqual(len(result.encode("utf-8")), 60 + 200)


class PerformanceTests(unittest.TestCase):
    def test_whole_workspace_search_under_two_seconds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(50):
                (root / f"mod{i}.py").write_text(
                    "class Widget:\n"
                    "    def spin(self):\n"
                    "        return 1\n"
                    "\n"
                    "def helper():\n"
                    "    return 2\n",
                    encoding="utf-8",
                )
            start = time.monotonic()
            result = code_search_def("Widget", root)
            elapsed = time.monotonic() - start
            self.assertLess(elapsed, 2.0)
            self.assertIn("Widget  mod0.py:1-3", result)


if __name__ == "__main__":
    unittest.main()
