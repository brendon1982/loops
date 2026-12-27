"""Unit tests for `tools/file_tools/read_file.py`."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.file_tools.read_file import read_file


class ReadFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        (self.workspace / "sample.txt").write_text(
            "line1\nline2\nline3\nline4\nline5\n", encoding="utf-8"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_full_read(self):
        result = read_file("sample.txt", self.workspace)
        self.assertIn("lines: 1-5 of 5", result)
        self.assertIn("line3", result)

    def test_line_range(self):
        result = read_file("sample.txt", self.workspace, start_line=2, end_line=3)
        self.assertIn("lines: 2-3 of 5", result)
        self.assertIn("line2", result)
        self.assertNotIn("line1", result)
        self.assertNotIn("line4", result)

    def test_missing_file(self):
        result = read_file("nope.txt", self.workspace)
        self.assertIn("error: no such file", result)

    def test_path_escape_rejected(self):
        result = read_file("../outside.txt", self.workspace)
        self.assertIn("error: path escapes the workspace", result)

    def test_byte_cap_truncates(self):
        result = read_file("sample.txt", self.workspace, max_bytes=12)
        self.assertIn("truncated: true", result)
        body = result.split("content:\n", 1)[1]
        self.assertLessEqual(len(body.encode("utf-8")), 12)

    def test_empty_path(self):
        self.assertIn("error", read_file("", self.workspace))

    def test_default_max_bytes_flow_through(self):
        (self.workspace / "big.txt").write_text("A" * 500, encoding="utf-8")
        result = read_file("big.txt", self.workspace, default_max_bytes=100)
        self.assertIn("truncated: true (max_bytes=100)", result)
        body = result.split("content:\n", 1)[1]
        self.assertLessEqual(len(body.encode("utf-8")), 100)

    def test_explicit_max_bytes_overrides_default(self):
        (self.workspace / "big.txt").write_text("A" * 500, encoding="utf-8")
        result = read_file(
            "big.txt", self.workspace, max_bytes=50, default_max_bytes=100
        )
        self.assertIn("truncated: true (max_bytes=50)", result)


if __name__ == "__main__":
    unittest.main()
