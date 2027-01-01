"""Discovery for the parallel test runner: find every test module.

Recurses into subfolders of each test tree. The convention (every
later test-reorg goal depends on it):

* ``tests/``, ``tools/``, ``src/ralphman/shared/tests/`` and
  ``src/ralphman/loop/tests/`` are packages (each has ``__init__.py``).
  A test subfolder inside them must also contain an ``__init__.py``;
  modules are then run as dotted modules from the repo root
  (``python -m unittest tests.browser.test_foo``).
* ``src/ralphman/tests/`` is deliberately NOT a package. Its modules run
  per-file with ``unittest discover -s <dir> -t <dir> -p <file>`` from
  the repo root, recursed into subfolders; test subfolders there do
  NOT need ``__init__.py``.

The ``src/`` prefix in the paths above is the src-layout location of the
production tree (and of the test trees that live inside it). Every task
subprocess gets ``src/`` on ``PYTHONPATH`` once (the parallel runner's
``_task_env``), which is what makes the ``ralphman.*`` package names
resolve -- and what lets a module import the shared test bootstrap
(``ralphman.testing.bootstrap``), the only sanctioned import setup for
test modules. Converted modules import the bootstrap and nothing
else; not-yet-converted modules importing flat legacy names (``shared``,
``paths``, ...) still rely on their own per-file ``sys.path`` hacks.
"""

import os
import sys


def discover_tasks(root):
    """Return the sorted list of (label, cwd, argv) tasks under ``root``.

    Each task is one test module: ``label`` is tree-relative (what the
    summary table shows; stable across the src-layout move), ``cwd`` is
    always the repo root, and ``argv`` is the command that runs the
    module in its own process.

    Mirrors the per-suite cwd conventions of ``run_tests.py``: every
    tree is discovered from the repo root. (The sequential ralphman
    suite used to run from inside the package directory, but that
    breaks the migration tests, which import via ``from ralphman
    import ...`` and need the repo root on the path; the
    top-level-directory form works for every module.)
    """
    tasks = []

    def add(label, argv):
        tasks.append((label, root, argv))

    # Labels stay tree-relative (``ralphman/tests/...``,
    # ``shared/tests/...``) even though the trees now live under
    # ``src/``: labels are what the summary table, ``-k`` filters and
    # the failure-log file names show, and keeping them stable means a
    # filter or log path carried over from before the move keeps
    # working. Only the discovery directories moved.
    # (The comment above ``add_ralphman_tests`` applies to every tree.)

    py = sys.executable

    def rel_parts(dirpath, abs_dir):
        """Subpath of ``dirpath`` under ``abs_dir``, split into parts."""
        rel_sub = os.path.relpath(dirpath, abs_dir)
        return () if rel_sub == "." else tuple(rel_sub.split(os.sep))

    def add_package_tree(rel_dir, dotted_prefix, label_dir):
        """Package tree: dotted-module tasks, recursed into subfolders.

        ``rel_dir`` is repo-root-relative; ``dotted_prefix`` is the
        package path from the repo root (e.g. ``shared.tests``).
        ``label_dir`` is the tree-relative label prefix (the same
        prefix the pre-src-layout trees carried, e.g.
        ``shared/tests``): labels stay stable across the move even
        when the tree itself lives under ``src/``. Subfolders without
        ``__init__.py`` are skipped entirely (not importable as dotted
        modules -- the convention above requires it), matching
        unittest's own discovery semantics.
        """
        abs_dir = os.path.join(root, *rel_dir)
        for dirpath, dirnames, filenames in os.walk(abs_dir):
            if "__pycache__" in dirpath.split(os.sep):
                continue
            parts = rel_parts(dirpath, abs_dir)
            if parts and not os.path.isfile(
                    os.path.join(dirpath, "__init__.py")):
                dirnames[:] = []
                continue
            for f in sorted(filenames):
                if f.startswith("test_") and f.endswith(".py"):
                    dotted = dotted_prefix
                    if parts:
                        dotted += "." + ".".join(parts)
                    label = os.path.join(label_dir, *parts,
                                         f[:-3]).replace(os.sep, "/")
                    add(label, [py, "-m", "unittest", dotted + "." + f[:-3]])

    def add_ralphman_tests():
        """``src/ralphman/tests/``: per-file discover, recursed into
        subfolders (the tree is not a package; see the module
        docstring). ``-s``/``-t`` point at the subfolder holding the
        file; ``-p`` names the single file so only it runs.
        """
        abs_dir = os.path.join(root, "src", "ralphman", "tests")
        for dirpath, _dirnames, filenames in os.walk(abs_dir):
            if "__pycache__" in dirpath.split(os.sep):
                continue
            parts = rel_parts(dirpath, abs_dir)
            s_arg = os.path.join("src", "ralphman", "tests", *parts)
            for f in sorted(filenames):
                if f.startswith("test_") and f.endswith(".py"):
                    label = os.path.join("ralphman", "tests", *parts,
                                         f[:-3])
                    add(label.replace(os.sep, "/"),
                        [py, "-m", "unittest", "discover",
                         "-s", s_arg, "-t", s_arg, "-p", f])

    add_package_tree(("tests",), "tests", "tests")
    add_package_tree(("tools",), "tools", "tools")
    add_package_tree(("src", "ralphman", "shared", "tests"),
                     "ralphman.shared.tests", os.path.join("shared", "tests"))
    add_ralphman_tests()
    add_package_tree(("src", "ralphman", "loop", "tests"),
                     "ralphman.loop.tests",
                     os.path.join("ralphman", "loop", "tests"))

    # Deterministic order: sort by label so sharding is reproducible.
    tasks.sort(key=lambda t: t[0])
    return tasks
