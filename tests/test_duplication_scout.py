"""Tests for duplication_scout.py (the repo-wide duplication fingerprinter).

These tests fingerprint small fixture trees and assert the grouping
behaviour: known duplicates are found, distinct code is not, and the
output contract (schema_version, ordering, files written) holds.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import duplication_scout as ds


DUP_A = '''
def handle(a, b):
    total = a + b
    if total > 10:
        return total * 2
    return total - 1
'''

DUP_B = '''
def process(x, y):
    result = x + y
    if result > 10:
        return result * 2
    return result - 1
'''

DISTINCT = '''
def unrelated(items):
    out = []
    for item in items:
        out.append(item.strip())
    return out
'''


class FingerprintTests(unittest.TestCase):
    def test_cst_pass_groups_structural_clones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(DUP_A, encoding="utf8")
            (root / "b.py").write_text(DUP_B, encoding="utf8")
            (root / "c.py").write_text(DISTINCT, encoding="utf8")

            parser = ds.make_parser()
            findings = []
            for path in sorted(root.glob("*.py")):
                findings.extend(
                    ds.scan_file_cst(parser, path, path.name, 8))

            groups = ds.group(iter(findings), "cst", 2)
            self.assertEqual(len(groups), 1)
            members = groups[0]["members"]
            self.assertEqual(
                {m["file"] for m in members}, {"a.py", "b.py"})
            self.assertEqual({m["func"] for m in members},
                             {"handle", "process"})

    def test_ast_pass_groups_renamed_clones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(DUP_A, encoding="utf8")
            (root / "b.py").write_text(DUP_B, encoding="utf8")
            (root / "c.py").write_text(DISTINCT, encoding="utf8")

            findings = []
            for path in sorted(root.glob("*.py")):
                findings.extend(ds.scan_file_ast(path, path.name))

            groups = ds.group(iter(findings), "ast", 2)
            self.assertEqual(len(groups), 1)
            self.assertEqual(len(groups[0]["members"]), 2)

    def test_docstring_stripped_in_ast_pass(self):
        with_doc = '''
def f(x):
    """Some docstring."""
    return x + 1
'''
        without_doc = '''
def f(x):
    return x + 1
'''
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(with_doc, encoding="utf8")
            (root / "b.py").write_text(without_doc, encoding="utf8")
            findings = []
            for path in sorted(root.glob("*.py")):
                findings.extend(ds.scan_file_ast(path, path.name))
            groups = ds.group(iter(findings), "ast", 2)
            self.assertEqual(len(groups), 1)

    def test_min_tokens_filters_small_functions(self):
        tiny = "def f():\n    return 1\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(tiny, encoding="utf8")
            (root / "b.py").write_text(tiny, encoding="utf8")
            parser = ds.make_parser()
            findings = []
            for path in sorted(root.glob("*.py")):
                findings.extend(
                    ds.scan_file_cst(parser, path, path.name, 8))
            self.assertEqual(findings, [])


class OutputContractTests(unittest.TestCase):
    def test_main_writes_all_outputs_with_schema_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(DUP_A, encoding="utf8")
            (root / "b.py").write_text(DUP_B, encoding="utf8")
            out_dir = root / "out"

            code = ds.main([str(root), "--out", str(out_dir)])
            self.assertEqual(code, 0)

            summary = json.loads(
                (out_dir / "summary.json").read_text(encoding="utf8"))
            self.assertEqual(summary["schema_version"], ds.SCHEMA_VERSION)
            self.assertEqual(summary["stats"]["files"], 2)
            self.assertGreaterEqual(len(summary["top_groups"]), 1)

            lines = (out_dir / "findings.jsonl").read_text(
                encoding="utf8").strip().splitlines()
            self.assertGreaterEqual(len(lines), 1)
            first = json.loads(lines[0])
            self.assertIn("pass", first)
            self.assertIn("hash", first)
            self.assertIn("members", first)

            self.assertTrue((out_dir / "SUMMARY.md").exists())

    def test_json_flag_prints_summary_to_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(DUP_A, encoding="utf8")
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = ds.main([str(root), "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["schema_version"], ds.SCHEMA_VERSION)

    def test_fail_on_findings_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(DUP_A, encoding="utf8")
            (root / "b.py").write_text(DUP_B, encoding="utf8")
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = ds.main([str(root), "--json", "--fail-on-findings"])
            self.assertEqual(code, 1)

    def test_deterministic_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.py").write_text(DUP_A, encoding="utf8")
            (root / "b.py").write_text(DUP_B, encoding="utf8")
            import io
            from contextlib import redirect_stdout
            buf1, buf2 = io.StringIO(), io.StringIO()
            with redirect_stdout(buf1):
                ds.main([str(root), "--json"])
            with redirect_stdout(buf2):
                ds.main([str(root), "--json"])
            self.assertEqual(buf1.getvalue(), buf2.getvalue())


if __name__ == "__main__":
    unittest.main()
