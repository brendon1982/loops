"""Network guard for the ``tests/`` suite (loop-program tests).

The single implementation of the blocking function lives in
``shared/network_guard.py`` (loopback-exempt, importable from every
suite). This module re-exports ``setUpModule``/``tearDownModule`` so
the existing ``tests/`` modules keep working unchanged.
"""

from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401


__all__ = ["setUpModule", "tearDownModule"]
