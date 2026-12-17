#!/usr/bin/env python3
"""Compatibility shim: the board package replaced this module.

``ralphman.board`` used to be this single module; it is now a package
(:mod:`ralphman/board/__init__.py`) whose :class:`BoardStore` is composed
from one mixin module per responsibility group (cards, features, tags,
links, comments, history, search, and the shared db helpers). Every
public name is re-exported from the package, so both import styles keep
working:

* ``from ralphman.board import BoardStore``
* ``import board`` / ``from board import BoardStore`` (server mode, with
  ``ralphman/`` itself on ``sys.path``)

This file exists only so a stale ``board.pyc`` or a direct
``import ralphman.board`` path that still resolves here lands on the
package; prefer importing the package itself.
"""

import os as _os
import sys as _sys

if __package__:
    # Imported as ``ralphman.board``: hand over to the package.
    from importlib import import_module as _import_module
    _pkg = _import_module("%s._shim_pkg" % __package__)  # placeholder
    raise ImportError("unreachable")  # pragma: no cover

# Server mode: ``ralphman/`` itself is on sys.path and ``board`` resolves
# to this file. Load the sibling ``board`` package under a private name
# and re-export everything from it.
_pkg_dir = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "board")
if _os.path.isdir(_pkg_dir):
    from importlib.util import spec_from_file_location as _spec_from
    from importlib.util import module_from_spec as _mod_from_spec
    _spec = _spec_from("ralphman.board",
                       _os.path.join(_pkg_dir, "__init__.py"),
                       submodule_search_locations=[_pkg_dir])
    _mod = _mod_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    _sys.modules[__name__] = _mod
else:  # pragma: no cover - package missing is a hard error
    raise ImportError("ralphman/board package not found next to board.py")
