"""Line-ending regression tests for the code tools' structural
transforms.

The wrap transforms splice built text into the source bytes, so the
result must respect the file's own line ending: a CRLF file must stay
CRLF with no stray CR at the splice boundary, and the wrapped region
must gain exactly the statements the transform adds -- never an extra
phantom line. These tests build CRLF variants of the LF fixtures in
memory, so they do not depend on checkout line endings (git may
convert fixtures to CRLF on disk via ``core.autocrlf``).
"""

import unittest
from pathlib import Path

from tools.code import get_tree
from tools.code.languages import CSHARP, GO, JAVASCRIPT, PYTHON
from tools.code.languages.newline import consume_eol, eol_join, line_ending

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"


def _to_crlf(source: bytes) -> bytes:
    """Return ``source`` with every LF line ending converted to CRLF."""
    return source.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def _find_node(path: Path, node_type: str, text: bytes = None):
    """Parse ``path`` (LF fixture) and return the matching node.

    ``text`` optionally restricts the match to nodes whose first
    identifier child equals ``text`` (e.g. ``b"DoWork"``). Parsing
    the LF fixture keeps the node positions stable; the CRLF source
    is only used for the transform call.
    """
    tree = get_tree(path)
    stack = list(tree.root_node.children)
    while stack:
        node = stack.pop()
        if node.type == node_type and (
            text is None
            or any(
                c.type == "identifier" and c.text == text
                for c in node.children
            )
        ):
            return node
        stack.extend(node.children)
    raise AssertionError(f"no {node_type} node in {path}")


def _assert_uniform_ending(test, result: bytes, eol: bytes):
    """Assert every line break in ``result`` is ``eol`` (no stray CR)."""
    stripped = result.replace(eol, b"")
    test.assertNotIn(b"\n", stripped)
    if eol == b"\r\n":
        test.assertNotIn(b"\r", stripped)


class LineEndingDetectionTests(unittest.TestCase):
    """``line_ending`` reports the source's own line ending."""

    def test_lf_source(self):
        self.assertEqual(line_ending(b"a\nb\n"), b"\n")

    def test_crlf_source(self):
        self.assertEqual(line_ending(b"a\r\nb\r\n"), b"\r\n")

    def test_no_line_endings_defaults_to_lf(self):
        self.assertEqual(line_ending(b"abc"), b"\n")

    def test_lone_cr_is_not_a_terminator(self):
        self.assertEqual(line_ending(b"a\rb\nc\n"), b"\n")


class ConsumeEolTests(unittest.TestCase):
    """``consume_eol`` steps past a whole line terminator."""

    def test_consumes_crlf(self):
        self.assertEqual(consume_eol(b"x\r\ny", 1), 3)

    def test_consumes_lf(self):
        self.assertEqual(consume_eol(b"x\ny", 1), 2)

    def test_no_terminator_is_a_noop(self):
        self.assertEqual(consume_eol(b"xy", 1), 1)


class EolJoinTests(unittest.TestCase):
    """The shared join helper uses the given line ending."""

    def test_join_with_crlf(self):
        self.assertEqual(eol_join(["a", "b"], b"\r\n"), "a\r\nb")

    def test_join_defaults_to_lf(self):
        self.assertEqual(eol_join(["a", "b"]), "a\nb")


class CrlfWrapTransformTests(unittest.TestCase):
    """Wrapping a CRLF source keeps the file CRLF and line-exact."""

    def _wrap_crlf(self, plugin, fixture: Path, node_type: str, param: str):
        source = _to_crlf(fixture.read_bytes())
        node = _find_node(fixture, node_type)
        return plugin.wrap_try_except(source, node, param)

    def test_python_crlf_wrap(self):
        path = FIXTURES / "wrap_sample.py"
        result = self._wrap_crlf(PYTHON, path, "function_definition",
                                 "Exception")
        _assert_uniform_ending(self, result, b"\r\n")
        self.assertIn(b"try:\r\n", result)
        self.assertIn(b"except Exception:\r\n", result)
        self.assertEqual(PYTHON.validate_transform(result), [])

    def test_javascript_crlf_wrap(self):
        path = FIXTURES / "wrap_sample.js"
        result = self._wrap_crlf(JAVASCRIPT, path, "function_declaration",
                                 "e")
        _assert_uniform_ending(self, result, b"\r\n")
        self.assertIn(b"try {\r\n", result)
        self.assertIn(b"} catch (e) {\r\n", result)
        self.assertEqual(JAVASCRIPT.validate_transform(result), [])

    def test_go_crlf_wrap(self):
        path = FIXTURES / "go_sample.go"
        result = self._wrap_crlf(GO, path, "function_declaration", "r")
        _assert_uniform_ending(self, result, b"\r\n")
        self.assertIn(b"defer func() {\r\n", result)
        self.assertEqual(GO.validate_transform(result), [])

    def test_csharp_crlf_wrap(self):
        path = FIXTURES / "csharp_sample.cs"
        result = self._wrap_crlf(CSHARP, path, "method_declaration", "e")
        _assert_uniform_ending(self, result, b"\r\n")
        self.assertIn(b"try {\r\n", result)
        self.assertIn(b"catch (e) {\r\n", result)
        self.assertEqual(CSHARP.validate_transform(result), [])

    def test_csharp_crlf_wrap_is_line_exact(self):
        # The regression that broke the first C# wrap test: on a CRLF
        # file the old transform consumed only the LF after the last
        # statement, leaving a stray CR and shifting the wrapped
        # region by one line. The CRLF result must span the same
        # number of lines as the LF result.
        path = FIXTURES / "csharp_sample.cs"
        lf_result = CSHARP.wrap_try_except(path.read_bytes(),
                                           _find_node(path,
                                                      "method_declaration"),
                                           "e")
        crlf_result = self._wrap_crlf(CSHARP, path, "method_declaration",
                                      "e")
        self.assertEqual(
            lf_result.count(b"\n"), crlf_result.count(b"\r\n"),
        )


class CrlfDecoratorTests(unittest.TestCase):
    """Decorator/attribute insertion uses the file's line ending."""

    def test_python_decorator_crlf(self):
        path = FIXTURES / "wrap_sample.py"
        source = _to_crlf(path.read_bytes())
        node = _find_node(path, "function_definition")
        result = PYTHON.wrap_decorator(source, node, "@staticmethod")
        self.assertIn(b"@staticmethod\r\n", result)
        _assert_uniform_ending(self, result, b"\r\n")

    def test_csharp_attribute_crlf(self):
        path = FIXTURES / "csharp_sample.cs"
        source = _to_crlf(path.read_bytes())
        # Helper::DoWork has no attribute yet.
        node = _find_node(path, "method_declaration", text=b"DoWork")
        result = CSHARP.wrap_decorator(source, node, "Cache")
        self.assertIn(b"[Cache]\r\n", result)
        _assert_uniform_ending(self, result, b"\r\n")


if __name__ == "__main__":
    unittest.main()
