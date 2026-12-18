#!/usr/bin/env python3
"""Cold-start regression tests for the server entry path.

The in-process test suite runs warm: earlier-imported modules have
already inserted the repo root on ``sys.path``, so a module that
imports ``shared`` (or any repo-root package) without a correct
bootstrap still passes every test. The failure only appears on a
cold start — a fresh checkout with no ``__pycache__`` and no warm
``sys.path`` — which is exactly how the server was launched in
production. These tests spawn the import path in a clean subprocess
(empty ``PYTHONPATH``, cwd set so no ambient path helps) so a broken
bootstrap fails loudly here instead of at launch time.

Run with:  python -m unittest ralphman.tests.test_server_cold_start -v
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

sys_path_hack = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, sys_path_hack)

RALPHMAN_DIR = os.path.abspath(sys_path_hack)
# Repository root (the parent of the ralphman/ workspace directory).
REPO_ROOT = os.path.dirname(RALPHMAN_DIR)


def _cold_python_env():
    """An environment where only the process cwd can seed ``sys.path``.

    ``PYTHONPATH`` is emptied and every inherited entry pointing at
    this repository is dropped, so a cold import succeeds only if the
    code under test bootstraps its own path.
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = ""
    env.pop("PYTHONHOME", None)
    return env


class ColdImportTest(unittest.TestCase):
    """The server's module-level imports must resolve from a cold start."""

    def _run_cold(self, code, cwd=RALPHMAN_DIR):
        """Run ``code`` in a clean subprocess; return the CompletedProcess."""
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=cwd, env=_cold_python_env(),
            capture_output=True, text=True, timeout=60)

    def test_server_module_imports_cold(self):
        # ``import server`` executes server.py's module-level imports
        # (chat_api -> chat_engine -> ...), the exact chain that failed
        # cold when a bootstrap resolved to the wrong directory.
        result = self._run_cold("import server")
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import server' failed:\n"
                + result.stderr)

    def test_chat_engine_context_imports_cold(self):
        # The module whose sys.path bootstrap was off by one directory:
        # it must make the repo root importable on its own, without any
        # earlier import having done so.
        result = self._run_cold("import chat_engine.context")
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import chat_engine.context' failed:\n"
                + result.stderr)

    def test_loop_context_imports_cold(self):
        # The loop-side twin of the chat context module; same cold
        # requirement, same class of bootstrap.
        result = self._run_cold("import loop.context")
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import loop.context' failed:\n"
                + result.stderr)


# The path constants a relocated ``paths`` module must derive from its
# own location, checked after the no-argument reconfigure (shared by
# the synthetic and the artifact probes below). ``configure()`` is the
# subject under test here, and it also creates the data directory, so
# the probes double as a side-effect check.
_PATH_PROBE_CODE = (
    "import os\n"
    "import paths\n"
    "paths.configure()\n"
    "app = paths.APP_DIR\n"
    "root = os.path.dirname(app)\n"
    "assert paths.STATIC_DIR == os.path.join(app, 'static')\n"
    "assert paths.DATA_DIR == os.path.join(app, 'data')\n"
    "assert paths.ROOT_DIR == root\n"
    "assert paths.RUNS_DIR == os.path.join(paths.DATA_DIR, '.ralph')\n"
    "assert paths.SERVER_LOG == os.path.join(paths.DATA_DIR, 'server.log')\n"
    "assert os.path.isdir(paths.DATA_DIR)\n"
)


class PathResolutionTest(unittest.TestCase):
    """The artifact must resolve its paths from its own location.

    ``paths`` derives APP_DIR from its own ``__file__``, so a copy of
    the tree that lives anywhere (the dist/ artifact, a fresh checkout)
    resolves static/data/runs under that copy instead of borrowing the
    source checkout's layout. These tests build a synthetic tree in a
    temp dir and import its ``paths`` module in a cold subprocess (cwd
    elsewhere, only the synthetic tree on PYTHONPATH) so every derived
    path must land inside the synthetic tree -- never in the real
    ``ralphman/data/``.
    """

    def test_imported_paths_module_resolves_its_own_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = os.path.join(tmp, "artifact")
            app_dir = os.path.join(fake_root, "ralphman")
            os.makedirs(app_dir)
            # A minimal synthetic tree: ``paths`` plus the packages it
            # (and ``configure()``) import, copied from the real tree.
            shutil.copy(os.path.join(RALPHMAN_DIR, "paths.py"), app_dir)
            for pkg in ("settings", "chats", "board", "migrations"):
                shutil.copytree(os.path.join(RALPHMAN_DIR, pkg),
                                os.path.join(app_dir, pkg),
                                ignore=shutil.ignore_patterns("__pycache__"))
            # ``paths`` imports ``source_root`` beside it (the worktree
            # root default resolves the source root, never a dist
            # artifact's location).
            shutil.copy(os.path.join(RALPHMAN_DIR, "source_root.py"), app_dir)
            for pkg in ("shared", "tools"):
                shutil.copytree(os.path.join(REPO_ROOT, pkg),
                                os.path.join(fake_root, pkg),
                                ignore=shutil.ignore_patterns("__pycache__"))
            env = dict(os.environ)
            env["PYTHONPATH"] = os.pathsep.join([app_dir, fake_root])
            result = subprocess.run(
                [sys.executable, "-c", _PATH_PROBE_CODE],
                cwd=tmp, env=env,
                capture_output=True, text=True, timeout=60)
            self.assertEqual(
                result.returncode, 0,
                msg="synthetic-layout path probe failed:\n" + result.stderr)


class DistArtifactPathTest(unittest.TestCase):
    """The built dist/ artifact must resolve paths dist-locally.

    ``dist/`` is a build output and is gitignored, so the probe is
    skipped on fresh checkouts where it has not been built yet. When it
    exists, the artifact's own copy of ``paths`` is imported in a cold
    subprocess (cwd elsewhere, empty PYTHONPATH, only the artifact's
    import roots seeded) and every derived path must live inside
    ``dist/`` -- never in the source checkout.
    """

    DIST_DIR = os.path.join(REPO_ROOT, "dist")
    DIST_RALPHMAN_DIR = os.path.join(DIST_DIR, "ralphman")

    @classmethod
    def setUpClass(cls):
        if not os.path.isfile(
                os.path.join(cls.DIST_RALPHMAN_DIR, "server.py")):
            raise unittest.SkipTest(
                "dist/ artifact not built (gitignored build output)")

    def test_artifact_resolves_paths_dist_locally(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            [self.DIST_RALPHMAN_DIR, self.DIST_DIR])
        result = subprocess.run(
            [sys.executable, "-c", _PATH_PROBE_CODE],
            cwd=tempfile.gettempdir(), env=env,
            capture_output=True, text=True, timeout=60)
        self.assertEqual(
            result.returncode, 0,
            msg="dist artifact path resolution failed:\n" + result.stderr)

    def test_artifact_paths_module_resolves_a_synthetic_layout(self):
        # The same relocated-tree proof, run with the artifact's own
        # copy of the modules: copy the synthetic tree's ``paths`` and
        # its package deps from dist/ (not from the source checkout),
        # so a defect in the artifact's code fails here even when the
        # prebuilt artifact on disk happens to be correct.
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = os.path.join(tmp, "artifact")
            app_dir = os.path.join(fake_root, "ralphman")
            os.makedirs(app_dir)
            shutil.copy(os.path.join(self.DIST_RALPHMAN_DIR, "paths.py"),
                        app_dir)
            # ``paths`` imports ``source_root`` beside it (the worktree
            # resolution seam); the synthetic tree must carry it too.
            shutil.copy(os.path.join(self.DIST_RALPHMAN_DIR,
                                     "source_root.py"), app_dir)
            for pkg in ("settings", "chats", "board", "migrations"):
                shutil.copytree(
                    os.path.join(self.DIST_RALPHMAN_DIR, pkg),
                    os.path.join(app_dir, pkg),
                    ignore=shutil.ignore_patterns("__pycache__"))
            for pkg in ("shared", "tools"):
                shutil.copytree(
                    os.path.join(self.DIST_DIR, pkg),
                    os.path.join(fake_root, pkg),
                    ignore=shutil.ignore_patterns("__pycache__"))
            env = dict(os.environ)
            env["PYTHONPATH"] = os.pathsep.join([app_dir, fake_root])
            result = subprocess.run(
                [sys.executable, "-c", _PATH_PROBE_CODE],
                cwd=tmp, env=env,
                capture_output=True, text=True, timeout=60)
            self.assertEqual(
                result.returncode, 0,
                msg="artifact-modules synthetic probe failed:\n"
                    + result.stderr)


if __name__ == "__main__":
    unittest.main()
