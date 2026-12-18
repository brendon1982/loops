#!/usr/bin/env python3
"""Reproducible distribution builder: produces the dist/ artifact.

The analogue of ``npm run build`` / ``dotnet publish`` — a re-runnable
command, not a one-time hand-assembled folder. Run it from the repo
root::

    python build_dist.py

What the build does
-------------------
1. Recreates ``dist/`` from scratch (safe to re-run; the artifact is
   disposable, the source checkout is never modified).
2. Copies the *runnable code* into ``dist/`` with the checkout's
   classic flat layout preserved, because the server's imports assume
   the repo root and ``ralphman/`` are on ``sys.path`` at runtime:
     - ``ralphman/`` source and ``ralphman/static/`` assets, minus test
       suites, caches, mypy artifacts and the ``data/`` folder;
     - ``shared/`` and ``tools/`` (minus their test modules), the two
       root-level packages the server's import chain pulls in.
3. Builds a virtualenv in ``dist/.venv`` and runs ``pip install .``
   against the repo's ``pyproject.toml`` — runtime dependencies only
   (``[project].dependencies``). Dev tooling (``[dev]`` extra: ruff,
   semgrep, mypy, pytest) is deliberately NOT installed.
4. Writes a launcher, ``dist/ralphman.cmd`` (same convention as
   ``ralphman/ralphman.cmd``), that activates the dist venv and runs
   ``server.py`` with the right ``PYTHONPATH``.

Code only — data is yours
-------------------------
The build never copies or manages the ``data/`` folder. Copy your data
directory (board.db, chats/, settings.json, ...) into ``dist/ralphman/``
**manually**, after the build. This keeps the build reproducible and
user data out of build state. A re-build wipes ``dist/``, so re-copy
the data folder after each build (or keep it elsewhere and point the
launcher at it with ``--data-dir``).

The launcher passes its arguments through to ``server.py``, so
``dist/ralphman.cmd --port 8080`` and friends work as usual.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import venv

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")

#: Directories copied from the checkout into dist/ with the flat layout
#: the server's imports expect. ``ralphman/`` holds the server and its
#: static assets; ``shared/`` and ``tools/`` are root-level packages in
#: the server's import chain (verified by tracing server.py's imports).
COPY_ROOTS = ("ralphman", "shared", "tools")

#: Directory names pruned anywhere inside the copied trees. ``data`` is
#: the user's data folder (never part of the artifact); the rest are
#: caches, tooling state, and dev-only test fixtures. ``tests`` is
#: pruned by name: the repo's tests live in dedicated ``tests``
#: directories (ralphman/tests, shared/tests, ralphman/loop/tests) plus
#: test_* modules handled separately -- there is no production ``tests``
#: directory inside the copied trees.
PRUNE_DIRS = {
    "__pycache__", "data", "node_modules", ".venv", "venv",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", ".semgrep",
    "tests", "fixtures",
}

#: File-name prefix excluded (test modules live alongside production
#: modules in this repo's classic layout, e.g. ``tools/test_*.py``).
TEST_PREFIXES = ("test_", "conftest.")


def should_skip(name: str) -> bool:
    """Return True for cache/dev artifacts and test modules.

    Every rule is name-based: the copied trees contain no production
    directory that would collide with the excluded names in
    ``PRUNE_DIRS`` (verified by tracing the import chain).
    """
    if name in PRUNE_DIRS:
        return True
    if name.startswith(TEST_PREFIXES):
        return True
    return False


def copy_tree(src: str, dst: str) -> int:
    """Copy ``src`` into ``dst`` honouring :func:`should_skip`.

    Returns the number of files copied. Mirrors ``shutil.copytree`` but
    with per-entry filtering; the source tree is never modified.
    """
    copied = 0
    os.makedirs(dst, exist_ok=True)
    for name in sorted(os.listdir(src)):
        if should_skip(name):
            continue
        src_path = os.path.join(src, name)
        dst_path = os.path.join(dst, name)
        if os.path.isdir(src_path):
            copied += copy_tree(src_path, dst_path)
        else:
            shutil.copy2(src_path, dst_path)
            copied += 1
    return copied


def build_venv() -> None:
    """Create ``dist/.venv`` with only the runtime dependencies.

    Uses the *host* interpreter's stdlib venv module, then installs the
    project's ``[project].dependencies`` (via ``pip install .`` against
    the repo's ``pyproject.toml``). The ``[dev]`` extra is never
    requested, so no linters/type checkers/test tooling land in the
    artifact venv.
    """
    venv_dir = os.path.join(DIST, ".venv")
    print("  creating virtualenv: %s" % venv_dir)
    venv.create(venv_dir, with_pip=True, clear=True, symlinks=False)
    pip = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin",
                       "pip.exe" if os.name == "nt" else "pip")
    print("  installing runtime dependencies (pip install .)")
    subprocess.check_call(
        [pip, "install", "--quiet", ROOT],
        cwd=ROOT,
    )


LAUNCHER_TEMPLATE = r"""@echo off
rem RalphMan distribution launcher (generated by build_dist.py).
rem Activates the dist venv, puts the artifact's import roots on
rem PYTHONPATH (server modules live in ralphman/, shared/ and tools/
rem are root-level packages) and runs the server. Arguments are
rem passed through, e.g.:  ralphman.cmd --port 8080
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0ralphman;%~dp0;%~dp0shared;%~dp0tools"
if exist "%~dp0.venv\Scripts\activate.bat" call "%~dp0.venv\Scripts\activate.bat"
python "%~dp0ralphman\server.py" %*
exit /b %ERRORLEVEL%
"""

SH_LAUNCHER_TEMPLATE = """#!/usr/bin/env bash
# RalphMan distribution launcher (generated by build_dist.py).
# Activates the dist venv, puts the artifact's import roots on
# PYTHONPATH and runs the server. Arguments pass through, e.g.:
#   ./ralphman.sh --port 8080
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PYTHONPATH="$PWD/ralphman:$PWD:$PWD/shared:$PWD/tools"
if [ -f .venv/bin/activate ]; then . .venv/bin/activate; fi
exec python ralphman/server.py "$@"
"""


def write_launchers() -> None:
    """Emit the launchers into dist/ (Windows .cmd, POSIX .sh)."""
    cmd_path = os.path.join(DIST, "ralphman.cmd")
    with open(cmd_path, "w", encoding="ascii", newline="\r\n") as fh:
        fh.write(LAUNCHER_TEMPLATE)
    sh_path = os.path.join(DIST, "ralphman.sh")
    with open(sh_path, "w", encoding="ascii", newline="\n") as fh:
        fh.write(SH_LAUNCHER_TEMPLATE)
    if os.name != "nt":
        os.chmod(sh_path, 0o755)
    print("  wrote launchers: %s" % cmd_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()

    print("Building distribution into: %s" % DIST)
    # Recreate dist/ from scratch: idempotent, and guarantees no stale
    # or dev-only artifact survives. The data folder is never copied;
    # see the module docstring.
    if os.path.isdir(DIST):
        print("  refreshing existing dist/ (wiping previous artifact)")
        shutil.rmtree(DIST)
    os.makedirs(DIST)

    print("  copying runnable code")
    total = 0
    for top in COPY_ROOTS:
        src = os.path.join(ROOT, top)
        if not os.path.isdir(src):
            print("  ERROR: expected source tree missing: %s" % src,
                  file=sys.stderr)
            return 1
        count = copy_tree(src, os.path.join(DIST, top))
        total += count
        print("    %s/ (%d files)" % (top, count))

    build_venv()
    write_launchers()

    print("")
    print("Done. To run:")
    print("  1. Copy your data folder (board.db, chats/, settings.json,")
    print("     ...) into dist/ralphman/data/ -- the build never copies")
    print("     or manages data; do this manually after each build.")
    print("  2. Run dist/ralphman.cmd  (arguments pass through to the")
    print("     server, e.g. --port 8080)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
