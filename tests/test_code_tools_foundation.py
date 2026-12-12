"""Tests for the code-tools foundation (tools/code package).

Covers: parsing, cache invalidation, the language registry, node handle
resolution (including ambiguity rejection), parse-error reporting, and
non-ASCII round-tripping.
"""

import tempfile
import unittest
from pathlib import Path

from tools.code import (
    HandleResolutionError,
    get_tree,
    invalidate,
    language_for_path,
    node_kind,
    node_range,
    node_text,
    parse_errors,
    parse_file,
    parse_source,
    query_nodes,
    resolve_handle,
)
from tools.code.languages import PLUGINS
from tools.code.ts_languages import UnsupportedLanguageError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "code_tools"
SAMPLE = FIXTURES / "sample.py"
BROKEN = FIXTURES / "broken.py"


class ParseTests(unittest.TestCase):
    def test_parse_file(self):
        tree = parse_file(SAMPLE)
        self.assertEqual(node_kind(tree.root_node), "module")
        self.assertFalse(tree.root_node.has_error)

    def test_parse_source(self):
        tree = parse_source(b"def f():\n    pass\n", PLUGINS[".py"])
        self.assertFalse(tree.root_node.has_error)

    def test_query_nodes(self):
        tree = parse_file(SAMPLE)
        matches = query_nodes(
            tree,
            "(function_definition name: (identifier) @name)",
        )
        names = sorted(
            node_text(captures["name"][0]) for _, captures in matches
        )
        self.assertEqual(
            names, ["_cleanup", "decorated", "helper", "run"]
        )

    def test_node_range_is_1_based_inclusive(self):
        tree = parse_file(SAMPLE)
        node = resolve_handle(SAMPLE, "function_definition", "helper")
        start, end = node_range(node)
        lines = SAMPLE.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[start - 1].strip(), "def helper(x):")
        self.assertEqual(lines[end - 1].strip(), "return x + 1")


class CacheTests(unittest.TestCase):
    def test_cache_invalidates_on_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mod.py"
            path.write_text("def f():\n    return 1\n", encoding="utf-8")
            tree1 = get_tree(path)
            self.assertEqual(node_text(tree1.root_node),
                             path.read_bytes().decode("utf-8"))
            # Same file, unchanged: cached tree object is reused.
            self.assertIs(get_tree(path), tree1)

            # Rewrite with different content; size changes, so the
            # cache entry must be dropped even if mtime granularity
            # hides the change.
            path.write_text(
                "def f():\n    return 222222\n", encoding="utf-8"
            )
            tree2 = get_tree(path)
            self.assertIsNot(tree2, tree1)
            self.assertIn("222222", node_text(tree2.root_node))

    def test_invalidate_drops_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mod.py"
            path.write_text("x = 1\n", encoding="utf-8")
            tree1 = get_tree(path)
            invalidate(path)
            tree2 = get_tree(path)
            self.assertIsNot(tree1, tree2)


class LanguageRegistryTests(unittest.TestCase):
    def test_resolves_py(self):
        spec = language_for_path(SAMPLE)
        self.assertEqual(spec.package, "tree_sitter_python")
        self.assertIn("function_definition", spec.definition_types)

    def test_rejects_unknown_extension(self):
        with self.assertRaises(UnsupportedLanguageError) as ctx:
            language_for_path("thing.rs")
        self.assertIn(".py", str(ctx.exception))


class HandleResolutionTests(unittest.TestCase):
    def test_resolves_method(self):
        node = resolve_handle(SAMPLE, "function_definition",
                              "SchedulerService::run")
        self.assertEqual(node_kind(node), "function_definition")
        self.assertEqual(node_text(node.child_by_field_name("name")), "run")

    def test_resolves_top_level_function(self):
        node = resolve_handle(SAMPLE, "function_definition", "helper")
        self.assertEqual(node_kind(node), "function_definition")

    def test_unresolvable_handle_lists_available(self):
        with self.assertRaises(HandleResolutionError) as ctx:
            resolve_handle(SAMPLE, "function_definition", "nope")
        message = str(ctx.exception)
        self.assertIn("Available handles", message)
        self.assertIn("function_definition::helper", message)
        self.assertIn("class_definition::SchedulerService", message)

    def test_ambiguous_handle_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dup.py"
            path.write_text(
                "class A:\n"
                "    def dup(self):\n"
                "        pass\n"
                "    def dup(self):\n"
                "        pass\n",
                encoding="utf-8",
            )
            with self.assertRaises(HandleResolutionError) as ctx:
                resolve_handle(path, "function_definition", "A::dup")
            self.assertIn("Ambiguous", str(ctx.exception))

    def test_handle_resolves_against_fresh_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mod.py"
            path.write_text("def f():\n    return 1\n", encoding="utf-8")
            node1 = resolve_handle(path, "function_definition", "f")
            start1, end1 = node_range(node1)
            # Warm the cache, then rewrite the file.
            get_tree(path)
            path.write_text(
                "def f():\n    return 1\n\n\ndef g():\n    pass\n",
                encoding="utf-8",
            )
            node2 = resolve_handle(path, "function_definition", "f")
            # Ranges must come from the fresh read, not a cached tree.
            self.assertEqual(node_range(node2), (start1, end1))
            text = path.read_bytes().decode("utf-8")
            self.assertIn("def g():", text)
            g_text = node_text(
                resolve_handle(path, "function_definition", "g")
            )
            self.assertEqual(g_text, "def g():\r\n    pass")


class ParseErrorTests(unittest.TestCase):
    def test_broken_file_reports_errors_with_lines(self):
        tree = parse_file(BROKEN)
        self.assertTrue(tree.root_node.has_error)
        errors = parse_errors(tree)
        self.assertTrue(errors)
        lines = [line for line, _ in errors]
        # 'def broken_fn(:' is on line 4; the error node starts there.
        self.assertIn(4, lines)
        self.assertIn(8, lines)  # 'x = = 5' is on line 8
        for line, message in errors:
            self.assertIsInstance(line, int)
            self.assertIsInstance(message, str)
            self.assertTrue(message)


class NonAsciiTests(unittest.TestCase):
    def test_non_ascii_round_trips(self):
        text = SAMPLE.read_text(encoding="utf-8")
        self.assertIn("héllo", text)
        tree = parse_file(SAMPLE)
        # The string literal must round-trip byte-for-byte through UTF-8.
        matches = query_nodes(tree, '(string) @s')
        values = [node_text(captures["s"][0]) for _, captures in matches]
        self.assertIn('"héllo — wörld ✓ 日本語"', values)

    def test_byte_offsets_vs_characters(self):
        # A line with multi-byte characters before the target node:
        # node ranges must be character-based (rows/cols), and node_text
        # must decode UTF-8 correctly even when byte offsets differ.
        source = 'x = "日本語"\ny = 1\n'
        tree = parse_source(source.encode("utf-8"), PLUGINS[".py"])
        matches = query_nodes(tree, "(assignment right: (string) @s)")
        self.assertEqual(len(matches), 1)
        node = matches[0][1]["s"][0]
        start_line, end_line = node_range(node)
        self.assertEqual((start_line, end_line), (1, 1))
        self.assertEqual(node_text(node), '"日本語"')
        # Sanity: byte length differs from character length.
        self.assertNotEqual(len('"日本語"'), len('"日本語"'.encode("utf-8")))


if __name__ == "__main__":
    unittest.main()
