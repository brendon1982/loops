"""End-to-end tests that the code tools consume language plugins.

Covers: ``code_outline`` on a ``.js`` file returns the
expected entries via the JavaScript plugin; ``code_wrap_node``
dispatches to the correct plugin method (Python gets ``try/except``,
JS gets ``try/catch``); and ``code_search_node`` gets its queries from
the plugins (``plugin.queries()``) rather than a module-level dict.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from tools.code import get_tree
from tools.code.languages import JAVASCRIPT, PYTHON
from tools.code_tools.code_search_node import code_search_node
from tools.code_tools.code_outline import code_outline
from tools.code_tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"


class OutlineJsEndToEndTests(unittest.TestCase):
    """``code_outline`` on a ``.js`` file uses the JS plugin."""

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

    def test_outline_sample_py(self):
        result = code_outline("sample.py", FIXTURES)
        self.assertIn("class SchedulerService", result)
        self.assertIn("method SchedulerService::run", result)
        self.assertIn("function helper", result)


class WrapNodePluginDispatchTests(unittest.TestCase):
    """``code_wrap_node`` dispatches to the plugin's transform method.

    Python gets ``try/except`` with the plugin's default clause
    (``Exception``); JS gets ``try/catch`` with the plugin's default
    catch parameter (``e``).
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _scratch(self, name):
        target = self.root / name
        shutil.copyfile(FIXTURES / name, target)
        get_tree(target)
        return target

    def test_python_dispatches_to_python_plugin(self):
        self._scratch("wrap_sample.py")
        result = code_wrap_node(
            "wrap_sample.py", "function", "standalone", "try_except",
            self.root,
        )
        self.assertIn("try/except(Exception)", result)
        text = (self.root / "wrap_sample.py").read_text(encoding="utf-8")
        self.assertIn("except Exception:", text)
        self.assertIn("raise", text)
        self.assertNotIn("catch", text)

    def test_javascript_dispatches_to_javascript_plugin(self):
        self._scratch("wrap_sample.js")
        result = code_wrap_node(
            "wrap_sample.js", "function", "unprotected", "try_except",
            self.root,
        )
        self.assertIn("try/catch(e)", result)
        text = (self.root / "wrap_sample.js").read_text(encoding="utf-8")
        self.assertIn("} catch (e) {", text)
        self.assertIn("throw e;", text)
        self.assertNotIn("except", text)

    def test_decorator_dispatches_by_plugin_capability(self):
        # Python supports decorators; JS does not.
        self.assertTrue(PYTHON.supports_decorator())
        self.assertFalse(JAVASCRIPT.supports_decorator())
        self._scratch("wrap_sample.py")
        result = code_wrap_node(
            "wrap_sample.py", "function", "standalone", "decorator",
            self.root, decorator="@staticmethod",
        )
        self.assertIn("Added decorator '@staticmethod'", result)
        self._scratch("wrap_sample.js")
        result = code_wrap_node(
            "wrap_sample.js", "function", "unprotected", "decorator",
            self.root, decorator="@cache",
        )
        self.assertIn("error:", result)
        self.assertIn("Decorators are not supported in JavaScript", result)


class SearchNodePluginQueriesTests(unittest.TestCase):
    """``code_search_node`` gets its queries from the plugins."""

    def test_queries_come_from_plugins(self):
        # The tool's per-file query lookup is plugin.queries().get(kind);
        # verify the plugins supply the queries the tool matches on.
        self.assertEqual(
            PYTHON.queries()["bare_except"], "(except_clause) @exc"
        )
        self.assertEqual(
            JAVASCRIPT.queries()["bare_except"], "(catch_clause) @exc"
        )

    def test_search_node_matches_py_and_js_via_plugins(self):
        result = code_search_node("todo_comment", FIXTURES, path=".")
        self.assertIn("queries_sample.py", result)
        self.assertIn("queries_sample.js", result)

    def test_search_node_bare_except_matches_py_and_js_via_plugins(self):
        result = code_search_node("bare_except", FIXTURES, path=".")
        self.assertIn("queries_sample.py", result)
        self.assertIn("queries_sample.js", result)


if __name__ == "__main__":
    unittest.main()
