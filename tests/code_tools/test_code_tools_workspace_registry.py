"""Workspace-aware language plugin loading tests.

Covers:
- ``WorkspaceLanguageRegistry`` respects a restricted extension list
  (normalization, ``plugin_for_path``, ``supported_extensions``);
- the default registry (``extensions=None``) includes Python and JS;
- a tool called with a workspace that does not support the file's
  language returns a clear, workspace-scoped error;
- workspace-wide searches only iterate extensions available in the
  workspace;
- lazy plugin loading: constructing a registry imports no
  ``tree_sitter_*`` language package, and a missing package raises
  ``MissingLanguagePackageError`` with an actionable "pip install"
  message on first use.
"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tools.code.languages import PLUGINS
from tools.code.languages.base import LanguagePlugin
from tools.code.languages.workspace import (
    WorkspaceLanguageRegistry,
    default_extensions,
)
from tools.code.ts_adapter import MissingLanguagePackageError
from tools.code.ts_cache import get_tree
from tools.code.ts_languages import (
    unsupported_language_message,
    workspace_registry_for,
)
from tools.code_tools.code_edit_node import code_edit_node
from tools.code_tools.code_search_def import code_search_def
from tools.code_tools.code_search_node import code_search_node
from tools.code_tools.code_outline import code_outline
from tools.code_tools.code_symbol_at import code_symbol_at
from tools.code_tools.code_wrap_node import code_wrap_node

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "code_tools"

#: A package name that is guaranteed not to be installed.
BOGUS_PACKAGE = "tree_sitter_definitely_not_installed"


class FakePlugin(LanguagePlugin):
    """A minimal plugin whose ``package`` cannot be imported.

    Used to verify lazy loading: the package is only imported when a
    parser is first created, and the failure is reported as
    ``MissingLanguagePackageError`` with the pip install hint.
    """

    def __init__(self, extension=".fake", package=BOGUS_PACKAGE):
        self.extension = extension
        self.package = package
        self.language_fn = "language"
        self.definition_types = ()
        self.kind_labels = ()


class RegistryRestrictionTests(unittest.TestCase):
    """The registry scopes the global plugin list to one workspace."""

    def test_restricted_extension_list(self):
        registry = WorkspaceLanguageRegistry(Path("."), [".py"])
        self.assertEqual(registry.supported_extensions(), [".py"])
        self.assertIsNotNone(registry.plugin_for_path("x.py"))
        self.assertIsNone(registry.plugin_for_path("x.js"))
        self.assertIsNone(registry.plugin_for_extension(".js"))

    def test_extension_normalization(self):
        # "py", "PY", and ".py" all mean the same extension.
        registry = WorkspaceLanguageRegistry(Path("."), ["py", "PY", ".js"])
        self.assertEqual(registry.supported_extensions(), [".js", ".py"])
        self.assertIsNotNone(registry.plugin_for_extension("JS"))

    def test_empty_extension_list_means_nothing_supported(self):
        registry = WorkspaceLanguageRegistry(Path("."), [])
        self.assertEqual(registry.supported_extensions(), [])
        self.assertIsNone(registry.plugin_for_path("x.py"))

    def test_default_registry_includes_python_and_js(self):
        registry = WorkspaceLanguageRegistry(Path("."))
        extensions = registry.supported_extensions()
        self.assertIn(".py", extensions)
        self.assertIn(".js", extensions)
        self.assertEqual(extensions, default_extensions())
        self.assertEqual(extensions, sorted(PLUGINS))

    def test_workspace_registry_for_matches_direct_construction(self):
        registry = workspace_registry_for(Path("."), [".py"])
        self.assertEqual(registry.supported_extensions(), [".py"])

    def test_missing_package_message(self):
        registry = WorkspaceLanguageRegistry(Path("."))
        message = registry.missing_package_message("rs", "tree-sitter-rust")
        self.assertIn(".rs", message)
        self.assertIn("tree-sitter-rust", message)
        self.assertIn("pip install tree-sitter-rust", message)


class UnsupportedLanguageMessageTests(unittest.TestCase):
    """The error message lists THIS workspace's extensions."""

    def test_registered_globally_but_disabled_in_workspace(self):
        registry = WorkspaceLanguageRegistry(Path("."), [".py"])
        message = unsupported_language_message(
            "code_outline", ".js", registry, hint="Use read_file.")
        self.assertIn(".py", message)
        self.assertNotIn(".js supports", message)
        self.assertIn("codeToolsWorkspaceLanguages", message)
        self.assertIn("Use read_file.", message)

    def test_unregistered_extension(self):
        # .rs is registered; use an extension no plugin claims.
        registry = WorkspaceLanguageRegistry(Path("."), [".py"])
        message = unsupported_language_message(
            "code_outline", ".rb", registry)
        self.assertIn(".rb", message)
        self.assertIn("No language plugin is registered", message)


class ToolWorkspaceScopingTests(unittest.TestCase):
    """Tools honor the workspace registry, not the global plugin list."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        for fixture in FIXTURES.iterdir():
            if fixture.is_file():
                shutil.copy2(fixture, self.workspace / fixture.name)
        # A JS file with a definition that must never be found when the
        # workspace only allows .py.
        (self.workspace / "js_only.js").write_text(
            "function jsOnlyHelper(x) {\n    return x;\n}\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_outline_rejects_disabled_language_with_workspace_error(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_outline("sample.js", self.workspace, registry=registry)
        self.assertTrue(result.startswith("error: Unsupported file type"))
        # Lists only the workspace's extensions, not the global list.
        self.assertIn("code_outline supports: .py", result)
        self.assertNotIn(".py, .js", result)
        # Suggests how to enable the missing language.
        self.assertIn("Add .js to codeToolsWorkspaceLanguages in settings",
                      result)

    def test_symbol_at_rejects_disabled_language(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_symbol_at(
            "sample.js", 15, self.workspace, registry=registry)
        self.assertTrue(result.startswith("error: Unsupported file type"))
        self.assertIn("codeToolsWorkspaceLanguages", result)

    def test_edit_node_rejects_disabled_language(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_edit_node(
            "sample.js", "function", "helper", "x", self.workspace,
            registry=registry)
        self.assertTrue(result.startswith("error: Unsupported file type"))
        self.assertIn("codeToolsWorkspaceLanguages", result)

    def test_wrap_node_rejects_disabled_language(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_wrap_node(
            "sample.js", "function", "helper", "try_except",
            self.workspace, registry=registry)
        self.assertTrue(result.startswith("error: Unsupported file type"))
        self.assertIn("codeToolsWorkspaceLanguages", result)

    def test_search_def_workspace_search_skips_disabled_extensions(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_search_def(
            "jsOnlyHelper", self.workspace, registry=registry)
        self.assertNotIn("js_only.js", result)
        self.assertNotIn("jsOnlyHelper", result)
        # The same search with the full registry DOES find it.
        full = WorkspaceLanguageRegistry(self.workspace)
        result = code_search_def("jsOnlyHelper", self.workspace, registry=full)
        self.assertIn("js_only.js", result)

    def test_search_def_restricted_to_disabled_file_errors(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_search_def(
            "jsOnlyHelper", self.workspace, path="js_only.js",
            registry=registry)
        # The file exists but its language is not enabled here; the
        # search simply finds nothing rather than crashing.
        self.assertIn("No definition named 'jsOnlyHelper' found", result)

    def test_search_node_workspace_search_skips_disabled_extensions(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".py"])
        result = code_search_node(
            "long_function", self.workspace, registry=registry)
        self.assertNotIn(".js", result)
        # Sanity: the Python fixture is still searched.
        self.assertIn("queries_sample.py", result)


class LazyLoadingTests(unittest.TestCase):
    """Plugin packages are imported on first use, never at registration."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.target = self.workspace / "sample.fake"
        self.target.write_text("fake source\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_registry_construction_imports_no_language_package(self):
        before = {
            name for name in sys.modules if name.startswith("tree_sitter_")
        }
        registry = WorkspaceLanguageRegistry(self.workspace)
        registry.plugin_for_path("x.py")
        registry.plugin_for_extension(".js")
        after = {
            name for name in sys.modules if name.startswith("tree_sitter_")
        }
        self.assertEqual(before, after)

    def test_missing_package_raises_actionable_error_on_first_use(self):
        plugin = FakePlugin()
        self.assertNotIn(BOGUS_PACKAGE, sys.modules)
        with self.assertRaises(MissingLanguagePackageError) as ctx:
            get_tree(self.target, plugin)
        message = str(ctx.exception)
        self.assertIn(".fake", message)
        self.assertIn(BOGUS_PACKAGE, message)
        self.assertIn(f"pip install {BOGUS_PACKAGE}", message)
        # The failed import is not left in sys.modules.
        self.assertNotIn(BOGUS_PACKAGE, sys.modules)

    def test_tool_reports_missing_package_error(self):
        registry = WorkspaceLanguageRegistry(self.workspace, [".fake"])
        # Swap in the fake plugin for the .fake extension.
        registry._extensions = [".fake"]
        original = PLUGINS.get(".fake")
        PLUGINS[".fake"] = FakePlugin()
        try:
            result = code_outline(
                "sample.fake", self.workspace, registry=registry)
        finally:
            if original is None:
                PLUGINS.pop(".fake", None)
            else:
                PLUGINS[".fake"] = original
        self.assertTrue(result.startswith("error: Language support for"))
        self.assertIn(f"pip install {BOGUS_PACKAGE}", result)


if __name__ == "__main__":
    unittest.main()
