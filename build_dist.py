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
   the repo root and ``ralphman/`` are on ``sys.path`` at runtime. The
   source lives under ``src/`` in the checkout; the artifact restores
   the flat layout:
     - ``dist/ralphman/`` from ``src/ralphman/`` (server, static assets,
       and the ``shared/`` package that lives inside the src-layout
       tree), minus test suites, caches, mypy artifacts and the
       ``data/`` folder;
     - ``dist/shared/`` (re-exported copy of ``src/ralphman/shared/``)
       and ``dist/tools/`` (minus their test modules) -- the two
       root-level packages the server's import chain pulls in.
   It also publishes the C# control plane (``control-plane/``) into
   ``dist/control-plane/`` so a single drop-in folder carries both
   implementations; the host resolves its static shell and launch
   server from the dist's flat ``ralphman/`` tree (see
   ``ControlPlane.Host/Program.cs``). The publish is skipped with a
   warning when the ``dotnet`` SDK is absent, so a Python-only machine
   still builds.
3. Builds a virtualenv in ``dist/.venv`` and installs the runtime
   dependencies (``[project].dependencies``) read from ``pyproject.toml``
   via tomllib. Dev tooling (``[dev]`` extra: ruff, semgrep, mypy,
   pytest) is deliberately NOT installed. The project itself is not
   pip-installed: the dist tree is the runtime source, and an installed
   ``ralphman`` copy would shadow it while its ``tools`` imports break
   (``tools`` is not part of the distribution).
The build emits **no launcher scripts**. Convenience launches go
through the control plane (``ralphman/control_plane.py``), which
registers and supervises each workspace server; a manual launch, when
one is needed, is a direct ``python`` invocation (see "Done" below).

Code only — data is yours
-------------------------
The build never copies or manages the ``data/`` folder. Keep your data
directory (board.db, chats/, settings.json, ...) somewhere stable and
point the server at it with ``--data-dir``. This keeps the build
reproducible and user data out of build state. A re-build wipes
``dist/``, so the data folder must already live outside it.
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

#: (checkout source dir, dist destination dir) pairs. The checkout is
#: src-layout; the artifact keeps the flat layout the server's imports
#: expect: ``dist/ralphman/`` holds the server and its static assets
#: (plus the ``shared/`` package inside the src tree), ``dist/shared/``
#: is the sibling copy of that package, and ``dist/tools/`` is the
#: root-level tools package (verified by tracing server.py's imports).
COPY_ROOTS = (
    (os.path.join("src", "ralphman"), "ralphman"),
    (os.path.join("src", "ralphman", "shared"), "shared"),
    ("tools", "tools"),
)

#: Directory names pruned anywhere inside the copied trees. ``data`` is
#: the user's data folder (never part of the artifact); the rest are
#: caches, tooling state, and dev-only test fixtures. ``tests`` is
#: pruned by name: the repo's tests live in dedicated ``tests``
#: directories (src/ralphman/tests, src/ralphman/shared/tests,
#: src/ralphman/loop/tests) plus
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


def publish_control_plane() -> bool:
    """Publish the C# control plane host into ``dist/control-plane/``.

    Runs ``dotnet publish`` on the Host project (which pulls in the
    Application/Infrastructure/Kernel projects via project references)
    into ``dist/control-plane/``. The published output is self-contained
    enough to run with the installed .NET runtime; the host finds its
    static shell and launch server by walking up to the dist's flat
    ``ralphman/`` tree (``ControlPlane.Host/Program.cs`` resolves both
    the checkout ``src/ralphman`` and the dist ``ralphman`` layouts).

    Returns True when the host was published, False when the ``dotnet``
    SDK is unavailable (the build then skips it with a warning rather
    than failing, so a Python-only machine still produces a dist).
    """
    dotnet = shutil.which("dotnet")
    if dotnet is None:
        print("  WARNING: dotnet SDK not found -- skipping the C# control "
              "plane publish")
        return False

    host_project = os.path.join(ROOT, "control-plane", "src",
                                "ControlPlane.Host", "ControlPlane.Host.csproj")
    if not os.path.isfile(host_project):
        print("  ERROR: control-plane host project missing: %s" % host_project,
              file=sys.stderr)
        return False

    out_dir = os.path.join(DIST, "control-plane")
    print("  publishing C# control plane -> %s" % out_dir)
    subprocess.check_call([
        dotnet, "publish", host_project,
        "--configuration", "Release",
        "--output", out_dir,
        "--nologo", "-v", "quiet",
    ], cwd=ROOT)
    return True


def build_venv() -> None:
    """Create ``dist/.venv`` with only the runtime dependencies.

    Uses the *host* interpreter's stdlib venv module, then installs the
    project's ``[project].dependencies`` read straight from
    ``pyproject.toml`` (tomllib). The ``[dev]`` extra is never
    requested, so no linters/type checkers/test tooling land in the
    artifact venv.

    The project itself is deliberately NOT pip-installed: the dist
    tree is the runtime source (flat layout, ``dist/`` on the path),
    and an installed ``ralphman`` copy in site-packages would shadow
    it — while the root-level ``tools`` package it imports is not part
    of the distribution, so the installed copy breaks at runtime.
    """
    venv_dir = os.path.join(DIST, ".venv")
    print("  creating virtualenv: %s" % venv_dir)
    venv.create(venv_dir, with_pip=True, clear=True, symlinks=False)
    pip = os.path.join(venv_dir, "Scripts" if os.name == "nt" else "bin",
                       "pip.exe" if os.name == "nt" else "pip")
    import tomllib
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        pyproject = tomllib.load(fh)
    deps = pyproject["project"]["dependencies"]
    print("  installing runtime dependencies: %s" % ", ".join(deps))
    subprocess.check_call([pip, "install", "--quiet", *deps], cwd=ROOT)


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
    for src_rel, dst_name in COPY_ROOTS:
        src = os.path.join(ROOT, src_rel)
        if not os.path.isdir(src):
            print("  ERROR: expected source tree missing: %s" % src,
                  file=sys.stderr)
            return 1
        count = copy_tree(src, os.path.join(DIST, dst_name))
        total += count
        print("    %s/ (%d files)" % (dst_name, count))

    build_venv()

    publish_control_plane()

    print("")
    print("Done. To run:")
    print("  Convenience launch -- start the control plane, which")
    print("  registers and supervises each workspace server:")
    print("    dist/.venv/Scripts/python dist/ralphman/control_plane.py \\")
    print("        --data-dir <control-plane data dir> --port <cp port>")
    print("  (POSIX: dist/.venv/bin/python)")
    print("  Manual launch (when needed) -- invoke a server directly:")
    print("    dist/.venv/Scripts/python dist/ralphman/server.py \\")
    print("        --root <workspace dir> --data-dir <data dir> --port <port>")
    print("  The build emits no launcher scripts; set PYTHONPATH to")
    print("  dist/ralphman;dist for a direct run (dist/shared is a")
    print("  re-exported copy; dist/ralphman/shared is the same tree).")
    print("  C# control plane (when the dotnet SDK was present) -- run the")
    print("  published host; it serves the shell from dist/ralphman/static:")
    print("    dist/control-plane/ControlPlane.Host.exe \\")
    print("        --host 127.0.0.1 --port <cp port> --data-dir <cp data dir>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
