"""Tests for the `code_outline` tool (tools/code_tools/code_outline.py).

Covers: exact outline entries and line ranges for the committed
``sample.py`` fixture, partial outline plus syntax-error warning for
``broken.py``, the actionable unsupported-extension error, the
file-too-large guard, the entry cap, and the performance budget for a
generated ~500-line file.
"""

import tempfile
import time
import unittest
from pathlib import Path

from tools.code_tools.code_outline import code_outline

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"
SAMPLE = FIXTURES / "sample.py"
BROKEN = FIXTURES / "broken.py"


def outline(path, workspace=FIXTURES, **kwargs):
    """Call the tool with `path` relative to `workspace`."""
    return code_outline(str(path), workspace, **kwargs)


class SampleOutlineTests(unittest.TestCase):
    def test_exact_entries_and_ranges(self):
        result = outline(SAMPLE)
        self.assertEqual(
            result.splitlines(),
            [
                "class SchedulerService (8-17)",
                "method SchedulerService::run (11-13)",
                "method SchedulerService::_cleanup (15-17)",
                "function helper (20-22)",
                "function decorated (26-28)",
            ],
        )

    def test_ranges_point_at_real_source_lines(self):
        lines = SAMPLE.read_text(encoding="utf-8").splitlines()
        result = outline(SAMPLE)
        for entry in result.splitlines():
            kind, rest = entry.split(" ", 1)
            qual, span = rest.rsplit(" ", 1)
            start, end = span.strip("()").split("-")
            start, end = int(start), int(end)
            self.assertLessEqual(start, end)
            self.assertTrue(lines[start - 1].strip())
            self.assertTrue(lines[end - 1].strip())
            # The start line must contain the definition's name.
            self.assertIn(qual.split("::")[-1], lines[start - 1])

    def test_decorated_function_not_double_counted(self):
        result = outline(SAMPLE)
        self.assertEqual(result.count("decorated"), 1)
        self.assertNotIn("decorator", result)


class BrokenFileTests(unittest.TestCase):
    def test_partial_outline_with_warning(self):
        result = outline(BROKEN)
        lines = result.splitlines()
        self.assertTrue(lines[0].startswith("warning:"))
        self.assertIn("syntax errors", lines[0])
        # Parse errors are reported with line numbers.
        self.assertTrue(any("line 4" in line for line in lines))
        self.assertTrue(any("line 8" in line for line in lines))
        # The definition that parsed successfully is still outlined.
        self.assertIn("function broken_fn (4-5)", lines)


class ErrorBehaviorTests(unittest.TestCase):
    def test_unsupported_extension_is_actionable(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "thing.txt").write_text("hello", encoding="utf-8")
            result = code_outline("thing.txt", workspace)
            self.assertIn("Unsupported file type '.txt'", result)
            self.assertIn(
                "code_outline supports: .cs, .csx, .go, .js, .py, .rs",
                result,
            )
            self.assertIn("Use read_file for other file types", result)

    def test_missing_file(self):
        result = code_outline("nope.py", FIXTURES)
        self.assertIn("error: no such file", result)

    def test_empty_path(self):
        self.assertIn("error: path must not be empty",
                      code_outline("", FIXTURES))

    def test_path_escape_rejected(self):
        result = code_outline("../outside.py", FIXTURES)
        self.assertIn("escapes the workspace", result)

    def test_file_too_large_not_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            big = workspace / "big.py"
            big.write_text("x = 1\n" * 100, encoding="utf-8")
            result = code_outline("big.py", workspace, max_file_size=10)
            self.assertIn("file too large", result)
            self.assertIn("read_file", result)


class EntryCapTests(unittest.TestCase):
    def test_cap_truncates_and_reports_total(self):
        result = outline(SAMPLE, max_entries=2)
        lines = result.splitlines()
        self.assertEqual(lines[0], "class SchedulerService (8-17)")
        self.assertEqual(lines[1], "method SchedulerService::run (11-13)")
        self.assertIn("3 more definitions not shown", lines[2])
        self.assertIn("cap: 2 entries", lines[2])

    def test_invalid_cap(self):
        self.assertIn("max_entries must be at least 1",
                      outline(SAMPLE, max_entries=0))


class PerformanceBudgetTests(unittest.TestCase):
    def test_500_line_file_under_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            target = workspace / "big_outline.py"
            chunks = []
            for i in range(100):
                chunks.append(
                    f"class C{i}:\n"
                    f"    def method_a(self):\n"
                    f"        return {i}\n"
                    f"\n"
                    f"    def method_b(self):\n"
                    f"        return {i} + 1\n"
                    f"\n"
                    f"def standalone_{i}(x):\n"
                    f"    return x + {i}\n"
                    f"\n"
                )
            source = "\n".join(chunks)
            target.write_text(source, encoding="utf-8")
            self.assertGreaterEqual(len(source.splitlines()), 400)

            # Warm the parse so the timed call exercises the cached tree.
            code_outline("big_outline.py", workspace)
            start = time.perf_counter()
            result = code_outline(
                "big_outline.py", workspace, max_entries=1000
            )
            elapsed_ms = (time.perf_counter() - start) * 1000

            entry_lines = [
                line for line in result.splitlines()
                if line and not line.startswith(("...", "warning"))
            ]
            self.assertEqual(len(entry_lines), 400)
            self.assertLess(elapsed_ms, 50.0,
                            f"outline took {elapsed_ms:.1f} ms")


if __name__ == "__main__":
    unittest.main()
