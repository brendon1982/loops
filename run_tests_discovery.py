"""Discovery for the parallel test runner: find every test module.

Recurses into subfolders of each test tree. The convention (every
later test-reorg goal depends on it):

* ``tests/``, ``tools/``, ``shared/tests/`` and ``ralphman/loop/
  tests/`` are packages (each has ``__init__.py``). A test subfolder
  inside them must also contain an ``__init__.py``; modules are then
  run as dotted modules from the repo root (``python -m unittest
  tests.browser.test_foo``).
* ``ralphman/tests/`` is deliberately NOT a package. Its modules run
  per-file with ``unittest discover -s <dir> -t <dir> -p <file>`` from
  the repo root, recursed into subfolders; test subfolders there do
  NOT need ``__init__.py``.
"""

import os
import sys


def discover_tasks(root):
    """Return the sorted list of (label, cwd, argv) tasks under ``root``.

    Each task is one test module: ``label`` is repo-root-relative (what
    the summary table shows), ``cwd`` is always the repo root, and
    ``argv`` is the command that runs the module in its own process.

    Mirrors the per-suite cwd conventions of ``run_tests.py``: every
    tree is discovered from the repo root. (``run_tests.py``'s
    sequential ralphman suite used to run from inside ``ralphman/``,
    but that breaks ``test_migrations``/``test_board_migrations``,
    which import via ``from ralphman import ...`` and need the repo
    root on the path; the top-level-directory form works for every
    module.)
    """
    tasks = []

    def add(label, argv):
        tasks.append((label, root, argv))

    py = sys.executable

    def rel_parts(dirpath, abs_dir):
        """Subpath of ``dirpath`` under ``abs_dir``, split into parts."""
        rel_sub = os.path.relpath(dirpath, abs_dir)
        return () if rel_sub == "." else tuple(rel_sub.split(os.sep))

    def add_package_tree(rel_dir, dotted_prefix):
        """Package tree: dotted-module tasks, recursed into subfolders.

        ``rel_dir`` is repo-root-relative; ``dotted_prefix`` is the
        package path from the repo root (e.g. ``shared.tests``).
        Subfolders without ``__init__.py`` are skipped entirely (not
        importable as dotted modules -- the convention above requires
        it), matching unittest's own discovery semantics.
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
                    label = os.path.join(*rel_dir, *parts,
                                         f[:-3]).replace(os.sep, "/")
                    add(label, [py, "-m", "unittest", dotted + "." + f[:-3]])

    def add_ralphman_tests():
        """``ralphman/tests/``: per-file discover, recursed into
        subfolders (the tree is not a package; see the module
        docstring). ``-s``/``-t`` point at the subfolder holding the
        file; ``-p`` names the single file so only it runs.
        """
        abs_dir = os.path.join(root, "ralphman", "tests")
        for dirpath, _dirnames, filenames in os.walk(abs_dir):
            if "__pycache__" in dirpath.split(os.sep):
                continue
            parts = rel_parts(dirpath, abs_dir)
            s_arg = os.path.join("ralphman", "tests", *parts)
            for f in sorted(filenames):
                if f.startswith("test_") and f.endswith(".py"):
                    label = os.path.join("ralphman", "tests", *parts,
                                         f[:-3])
                    add(label.replace(os.sep, "/"),
                        [py, "-m", "unittest", "discover",
                         "-s", s_arg, "-t", s_arg, "-p", f])

    add_package_tree(("tests",), "tests")
    add_package_tree(("tools",), "tools")
    add_package_tree(("shared", "tests"), "shared.tests")
    add_ralphman_tests()
    add_package_tree(("ralphman", "loop", "tests"),
                     "ralphman.loop.tests")

    # Deterministic order: sort by label so sharding is reproducible.
    tasks.sort(key=lambda t: t[0])
    return tasks
