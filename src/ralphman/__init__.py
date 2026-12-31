"""ralphman package: init installs the flat-name import alias.

The ``ralphman`` directory doubles as an import root (``src/ralphman/``
is on ``sys.path`` alongside ``src/``), so flat names (``shared``,
``paths``, ...) resolve both flat and package-qualified. This init
installs a meta-path finder that unifies the two forms onto the
``ralphman.*`` module objects (see ``_flat_alias``), so one module —
one set of globals, one set of patch targets — per process.
"""

import os as _os
import sys as _sys

# Guard against re-entrant install during this module's own load.
if __name__ == "ralphman" and "ralphman._flat_alias" not in _sys.modules:
    from ralphman import _flat_alias as _fa

    _fa.install(_os.path.dirname(_os.path.abspath(__file__)))
