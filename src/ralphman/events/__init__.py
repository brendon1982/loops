#!/usr/bin/env python3
"""The events family: in-memory SSE bus, its read API, and the wire model.

The package has three cohesive pieces (extracted from the flat modules
that used to sit beside this package):

* :mod:`ralphman.events.bus` — the thread-safe pub/sub bus for the
  server's Server-Sent Events stream (in-memory only; durable rows are
  the separate ``events_log`` package's job);
* :mod:`ralphman.events.api` — the read-only HTTP endpoints for the
  durable events queue;
* :mod:`ralphman.events.log_events` — the canonical log-event wire
  model and its per-storage adapters.

``bus.py`` is stdlib-only and imported first so the package exposes the
bus at the top level (``from ralphman import events`` gives the module
``events.bus`` AND re-exports the bus machinery): producers across the
codebase reach the process-wide bus through ``events.bus`` under either
import style. The re-export keeps the pre-package import shape working
(``events.EventBus``, ``events.bus``) for every call site that does a
bare ``import events`` with ``ralphman/`` on ``sys.path``.
"""

import sys as _sys

from ralphman.events import bus as _bus

# Re-export the bus module's surface at the package level so ``events``
# keeps resolving as the bus module did when it was a flat file:
# ``events.bus`` (the process-wide instance), ``events.EventBus``,
# ``events.MAX_QUEUE_SIZE``.
from ralphman.events.bus import MAX_QUEUE_SIZE, EventBus  # noqa: F401
from ralphman.events.bus import bus  # noqa: F401

# --------------------------------------------------------------------------
# Bare-import alias (both roots are on sys.path: ``src/`` and ``src/ralphman/``).
# --------------------------------------------------------------------------
#
# ``ralphman.events`` and a bare ``import events`` are otherwise two
# distinct module objects, each with its own re-exported ``bus`` name.
# The bus instance itself is shared (``bus.py`` is one module), but a
# test that sets a fake on one module's ``bus`` name and production
# code reaching the other would diverge. Alias the bare name to this
# package (or vice versa) so there is exactly one ``events`` module
# object per process, mirroring the ``migrations`` package's aliasing.
_self = _sys.modules[__name__]
if _self.__name__ == "ralphman.events":
    # Loaded as ``ralphman.events``: alias the bare name to the same object.
    # ``setdefault`` so a bare ``events`` module already loaded first is
    # never replaced (the reverse direction aliases below).
    _sys.modules.setdefault("events", _self)
elif _self.__name__ == "events":
    # Loaded bare (``ralphman/`` on sys.path). The import machinery has
    # already registered ``ralphman.events`` in ``sys.modules`` before
    # this module's code runs (the parent attribute import happens
    # first), so a plain ``not in`` guard can never fire; check whether
    # the registered entry is *this* module instead. It is not (the
    # parent import executed this same file under the qualified name
    # and stored that separate object), so replace it with the bare
    # module — every later ``from ralphman import events`` then binds
    # this object, keeping the bus name and any test fakes single.
    _sys.modules["ralphman.events"] = _self
    _pkg = _sys.modules.get("ralphman")
    if _pkg is not None and getattr(_pkg, "events", None) is not _self:
        _pkg.events = _self
