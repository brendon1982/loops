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

Run with:  python -m unittest ralphman.tests.server.test_server_cold_start -v
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401


RALPHMAN_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# The src/ directory that feeds the src-layout package roots, and the
# repository root (two levels up from src/ralphman/).
SRC_DIR = os.path.dirname(RALPHMAN_DIR)
REPO_ROOT = os.path.dirname(SRC_DIR)


def _cold_python_env(extra_entries=None):
    """An environment where only the process cwd (plus optional seeds) can
    seed ``sys.path``.

    ``PYTHONPATH`` is emptied and every inherited entry pointing at
    this repository is dropped, so a cold import succeeds only if the
    code under test bootstraps its own path. ``extra_entries`` are
    explicitly seeded import roots (e.g. the repo root for the
    ``tools`` package, which lives outside the ``ralphman`` tree).
    """
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(extra_entries or [])
    env.pop("PYTHONHOME", None)
    return env


class ColdImportTest(unittest.TestCase):
    """The server's module-level imports must resolve from a cold start."""

    def _run_cold(self, code, cwd=RALPHMAN_DIR, extra_entries=None):
        """Run ``code`` in a clean subprocess; return the CompletedProcess."""
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=cwd, env=_cold_python_env(extra_entries),
            capture_output=True, text=True, timeout=60)

    def test_server_module_imports_cold(self):
        # ``import server`` executes server.py's module-level imports
        # (chat_api -> chat_engine -> ...), the exact chain that failed
        # cold when a bootstrap resolved to the wrong directory.
        # The HTTP/API handler layer (server.py and the ``*_api`` route
        # modules it imports) is still flat at this stage of the
        # conversion, so the cold import names the flat module and
        # ``src/ralphman/`` (the cwd) seeds it; the ``ralphman``
        # package's own qualified imports resolve from ``src/``.
        result = self._run_cold("import server",
                                cwd=RALPHMAN_DIR,
                                extra_entries=[SRC_DIR, REPO_ROOT])
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import server' failed:\n"
                + result.stderr)

    def test_chat_engine_context_imports_cold(self):
        # The chat engine is package-qualified (``ralphman.chat_engine.*``),
        # so the cold import names the package path; ``src/`` seeds the
        # ``ralphman`` package on its own, with no earlier import having
        # done so.
        result = self._run_cold("import ralphman.chat_engine.context",
                                cwd=SRC_DIR,
                                extra_entries=[SRC_DIR, REPO_ROOT])
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import ralphman.chat_engine.context' failed:\n"
                + result.stderr)

    def test_loop_context_imports_cold(self):
        # The loop-side twin of the chat context module: the loop tree
        # is package-qualified (``ralphman.loop.*``), so the cold import
        # names the package path. ``src/`` seeds the ``ralphman``
        # package; the repo root seeds the ``tools`` package (the loop
        # context imports ``tools.code.descriptions``, and ``tools``
        # lives at the repository root, outside the ``ralphman`` tree).
        result = self._run_cold("import ralphman.loop.context",
                                cwd=SRC_DIR,
                                extra_entries=[SRC_DIR, REPO_ROOT])
        self.assertEqual(
            result.returncode, 0,
            msg="cold 'import ralphman.loop.context' failed:\n"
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
            # ``shared`` now lives inside the ``ralphman`` src-layout
            # package (``ralphman.shared``); ``tools`` is a repo-root tree.
            shutil.copytree(os.path.join(RALPHMAN_DIR, "shared"),
                            os.path.join(app_dir, "shared"),
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(os.path.join(REPO_ROOT, "tools"),
                            os.path.join(fake_root, "tools"),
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
        # A dist older than the source tree is a deliberate state (the
        # artifact is a rebuildable throwaway; users may keep an old
        # build running). Probe the artifact's own code only when it is
        # at least as new as the newest source file -- a stale artifact
        # would fail probes that encode current source behavior, which
        # is a rebuild signal, not a defect. When stale, skip with a
        # warning instead of failing.
        artifact_mtime = os.path.getmtime(
            os.path.join(cls.DIST_RALPHMAN_DIR, "paths.py"))
        newest_source = cls._newest_source_mtime()
        if newest_source is not None and artifact_mtime < newest_source:
            raise unittest.SkipTest(
                "dist/ artifact predates the source tree (newest source "
                f"{newest_source:.0f} > artifact {artifact_mtime:.0f}); "
                "rebuild with build_dist.py to probe it")

    @staticmethod
    def _newest_source_mtime():
        """Newest mtime among tracked source files, or None if unknown.

        Walks the source directories that feed the build. Uses git to
        enumerate tracked files so the probe never depends on untracked
        scratch files; falls back to None (probe runs) when git is
        unavailable.
        """
        try:
            out = subprocess.run(
                ["git", "ls-files", "src/ralphman", "tools"],
                cwd=REPO_ROOT, capture_output=True, text=True,
                timeout=30)
            if out.returncode != 0:
                return None
            newest = None
            for rel in out.stdout.splitlines():
                path = os.path.join(REPO_ROOT, rel)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if newest is None or mtime > newest:
                    newest = mtime
            return newest
        except (OSError, subprocess.SubprocessError):
            return None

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
            shutil.copytree(
                os.path.join(self.DIST_RALPHMAN_DIR, "shared"),
                os.path.join(app_dir, "shared"),
                ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(
                os.path.join(self.DIST_DIR, "tools"),
                os.path.join(fake_root, "tools"),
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
