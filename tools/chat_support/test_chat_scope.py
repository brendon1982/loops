"""Unit tests for the `set_workspace_scope` tool.

The tool writes the chat's ``scoped_root`` catalogue column (set path,
reset with ``""``) through the store's own connect path, and is
registered in the chat registry only — the loop registries must never
see it. Path validation is existence/directory-ness only (no sandbox).

Run with:  python -m unittest tools.chat_support.test_chat_scope -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]
                 / "src" / "ralphman"))

from ralphman.shared import chat_store_guard, network_guard  # noqa: E402


def setUpModule():
    """Install both per-module guards (network + chat-store flush)."""
    network_guard.setUpModule()
    chat_store_guard.setUpModule()


def tearDownModule():
    """Uninstall both per-module guards; the store guard reports leaks."""
    chat_store_guard.tearDownModule()
    network_guard.tearDownModule()

from tools.chat_support.chat_scope import TOOL_NAME, TOOL_SPEC, set_workspace_scope
from tools.chat_support.chat_registry import TOOLS as CHAT_TOOLS
from tools.chat_support.chat_registry import execute_tool as chat_execute_tool
from tools.chat_support.chat_registry import tool_metadata as chat_tool_metadata
from tools.support.db_template import PathsTemplateMixin
from tools.feature_board.loop_registry_v2 import TOOLS as V2_TOOLS
from tools.feature_board.loop_registry_v2 import execute_tool as v2_execute_tool

_PATH_ATTRS = ("ROOT_DIR", "RUNS_DIR",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store")


def _execute(name, arguments, **kwargs):
    """Call the chat registry's execute_tool with the required kwargs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        return chat_execute_tool(
            name, arguments,
            workspace=Path(tmpdir), shell=["/bin/sh"],
            shell_kind="posix", timeout=5, max_output=1000,
            **kwargs,
        )


class ToolFunctionTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.dir = os.path.join(self.tmpdir, "workdir")
        os.makedirs(self.dir)
        self.file = os.path.join(self.tmpdir, "afile.txt")
        with open(self.file, "w") as fh:
            fh.write("x")

    def test_set_path_calls_wired_callable(self):
        seen = []

        def set_scope(scoped_root):
            seen.append(scoped_root)
            return {"id": "c1", "scoped_root": scoped_root}

        result = set_workspace_scope(
            "c1", set_scope, {"path": self.dir.replace("\\", "/")})
        self.assertNotIn("error", result)
        self.assertEqual(seen, [self.dir])

    def test_reset_with_empty_path_clears_scope(self):
        seen = []

        def set_scope(scoped_root):
            seen.append(scoped_root)
            return {"id": "c1", "scoped_root": scoped_root}

        result = set_workspace_scope("c1", set_scope, {"path": ""})
        self.assertNotIn("error", result)
        self.assertIn("reset", result)
        self.assertEqual(seen, [None])

    def test_reset_with_missing_argument_clears_scope(self):
        seen = []

        def set_scope(scoped_root):
            seen.append(scoped_root)
            return {"id": "c1", "scoped_root": scoped_root}

        result = set_workspace_scope("c1", set_scope, {})
        self.assertNotIn("error", result)
        self.assertEqual(seen, [None])

    def test_nonexistent_path_rejected(self):
        missing = os.path.join(self.tmpdir, "nope").replace("\\", "/")
        result = set_workspace_scope(
            "c1", lambda r: {"scoped_root": r}, {"path": missing})
        self.assertIn("error", result)
        self.assertIn("does not exist", result)

    def test_file_not_directory_rejected(self):
        result = set_workspace_scope(
            "c1", lambda r: {"scoped_root": r},
            {"path": self.file.replace("\\", "/")})
        self.assertIn("error", result)
        self.assertIn("not a directory", result)

    def test_relative_path_rejected(self):
        result = set_workspace_scope(
            "c1", lambda r: {"scoped_root": r}, {"path": "relative/dir"})
        self.assertIn("error", result)
        self.assertIn("absolute", result)

    def test_missing_wiring_reports_error(self):
        result = set_workspace_scope(None, None, {"path": self.dir})
        self.assertIn("error", result)
        self.assertIn("not available", result)

    def test_store_exception_does_not_escape(self):
        def set_scope(scoped_root):
            raise ValueError("Chat not found")

        result = set_workspace_scope(
            "c1", set_scope, {"path": self.dir.replace("\\", "/")})
        self.assertIn("error", result)
        self.assertIn("ValueError", result)

    def test_tool_spec_shape(self):
        self.assertEqual(TOOL_SPEC["function"]["name"], TOOL_NAME)
        parameters = TOOL_SPEC["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]), {"path"})
        self.assertEqual(parameters["required"], [])


class ChatRegistryDispatchTests(PathsTemplateMixin, unittest.TestCase):
    def setUp(self):
        # Per-test template copy (PathsTemplateMixin) before configure.
        super().setUp()
        self.tmpdir = tempfile.mkdtemp()
        self._orig = {}
        import ralphman.paths as paths
        for name in _PATH_ATTRS:
            self._orig[name] = getattr(paths, name)
        self.configure_paths(paths, root=self.tmpdir,
                             data_dir=os.path.join(self.tmpdir, "data"))
        self.paths = paths
        self.store = paths.get_chat_store()
        self.chat = self.store.create_chat("Scoped Chat")
        self.chat_id = self.chat["id"]
        self.workdir = os.path.join(self.tmpdir, "workdir")
        os.makedirs(self.workdir)

    def tearDown(self):
        # Capture the configured store BEFORE the snapshot restore
        # overwrites ``paths``: an unclosed store leaks its flush
        # timer (the chat-store-flush guard fails the module otherwise).
        store = self.paths.chat_store
        for name, value in self._orig.items():
            setattr(self.paths, name, value)
        if store is not None:
            store.close()
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        # Per-test template-copy cleanup (PathsTemplateMixin).
        super().tearDown()

    def _scope_fn(self):
        """The wired callable, mirroring the engine's factory."""
        return lambda scoped_root: self.store.set_scoped_root(
            self.chat_id, scoped_root)

    def test_set_round_trip_persists_scoped_root(self):
        path = self.workdir.replace("\\", "/")
        outcome = _execute(
            TOOL_NAME, {"path": path},
            chat_id=self.chat_id, workspace_scope_fn=self._scope_fn())
        self.assertNotIn("error", outcome.result)
        stored = self.store.get_scoped_root(self.chat_id)
        self.assertEqual(stored, self.workdir)
        self.assertIn(Path(stored).name, outcome.result)
        self.assertEqual(self.store.get_chat(self.chat_id)["scoped_root"],
                         self.workdir)

    def test_reset_round_trip_clears_scoped_root(self):
        path = self.workdir.replace("\\", "/")
        self.store.set_scoped_root(self.chat_id, path)
        outcome = _execute(
            TOOL_NAME, {"path": ""},
            chat_id=self.chat_id, workspace_scope_fn=self._scope_fn())
        self.assertNotIn("error", outcome.result)
        self.assertIsNone(self.store.get_scoped_root(self.chat_id))

    def test_error_path_leaves_scope_untouched(self):
        self.assertIsNone(self.store.get_scoped_root(self.chat_id))
        missing = os.path.join(self.tmpdir, "nope").replace("\\", "/")
        outcome = _execute(
            TOOL_NAME, {"path": missing},
            chat_id=self.chat_id, workspace_scope_fn=self._scope_fn())
        self.assertIn("error", outcome.result)
        self.assertIsNone(self.store.get_scoped_root(self.chat_id))

    def test_unwired_call_reports_error(self):
        outcome = _execute(TOOL_NAME, {"path": self.workdir})
        self.assertIn("error", outcome.result)
        self.assertIn("not available", outcome.result)

    def test_metadata_labels_the_call(self):
        path = self.workdir.replace("\\", "/")
        metadata = chat_tool_metadata(TOOL_NAME, {"path": path})
        self.assertEqual(metadata["label"],
                         f'set_workspace_scope "{path}"')
        metadata = chat_tool_metadata(TOOL_NAME, {"path": ""})
        self.assertEqual(metadata["label"], "set_workspace_scope (reset)")


class RegistryIsolationTests(unittest.TestCase):
    def test_chat_registry_offers_set_workspace_scope(self):
        names = {spec["function"]["name"] for spec in CHAT_TOOLS}
        self.assertIn(TOOL_NAME, names)

    def test_v2_loop_registry_does_not_offer_set_workspace_scope(self):
        names = {spec["function"]["name"] for spec in V2_TOOLS}
        self.assertNotIn(TOOL_NAME, names)

    def test_v2_dispatch_rejects_set_workspace_scope(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            outcome = v2_execute_tool(
                TOOL_NAME, {"path": ""},
                workspace=Path(tmpdir), shell=["/bin/sh"],
                shell_kind="posix", timeout=5, max_output=1000,
            )
        self.assertIn("unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()
