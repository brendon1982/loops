"""The shared test bootstrap: ONE sanctioned import setup for test
modules. Importing this module is idempotent and cheap.

Invariant
---------
New and converted test modules import this module FIRST —

    from ralphman.testing import bootstrap  # noqa: F401

— and never mutate ``sys.path`` themselves. It guarantees, by the time
it returns:

* ``src/`` is on ``sys.path``, so package-qualified production imports
  (``from ralphman.chats import ChatStore``) resolve;
* the repo root is on ``sys.path``, so root-level packages (``tools``)
  resolve;
* this test tree's own root directory is on ``sys.path``, so sibling
  test helpers import cleanly by their file names (the per-file
  discovery convention of ``src/ralphman/tests`` and friends).

How to reach it
---------------
The test runners (``run_tests.py``, ``run_tests_parallel.py``) put
``src/`` on ``PYTHONPATH`` for every test subprocess, so the dotted
name resolves everywhere tests run. For a direct
``python -m pytest <module>`` / ``python -m unittest ...`` invocation
from the repo root without that environment, ``src/`` must already be
importable (e.g. via ``pip install -e .``) — the bootstrap itself can
only fix paths once ``ralphman`` is importable, and it never guesses
the repo root by walking up from ``__file__``.

Migration status
----------------
Per-file ``sys.path`` inserts in existing test modules are
grandfathered and are being removed tree by tree; a converted module
keeps only this import plus its regular imports.
"""

import os
import sys

#: The src-layout directory (``.../<repo>/src``), derived from this
#: file's location inside it.
_SRC_DIR = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

#: The repository root (one level above ``src/``).
_REPO_ROOT = os.path.dirname(_SRC_DIR)

#: The "test tree root": ``src/ralphman/tests`` for modules under that
#: tree (where sibling helpers like ``chats_helpers`` live, and what
#: per-file discovery puts on ``sys.path``). The bootstrap lives under
#: ``src/ralphman/testing``, two levels below ``src/``, so the tree
#: root is fixed relative to this file.
_TREE_ROOT = os.path.join(_SRC_DIR, "ralphman", "tests")


def _prepend(entry):
    """Put ``entry`` at the front of ``sys.path`` unless already present."""
    if entry not in sys.path:
        sys.path.insert(0, entry)


#: The entries the bootstrap guarantees, in order (first = highest
#: priority). Module-level so tests and runners can introspect it.
GUARANTEED_ENTRIES = tuple(
    e for e in (_SRC_DIR, _TREE_ROOT, _REPO_ROOT) if e and
    os.path.isdir(e))

for _entry in GUARANTEED_ENTRIES:
    _prepend(_entry)

del _entry
