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

from ralphman.events import bus as _bus

# Re-export the bus module's surface at the package level so ``events``
# keeps resolving as the bus module did when it was a flat file:
# ``events.bus`` (the process-wide instance), ``events.EventBus``,
# ``events.MAX_QUEUE_SIZE``.
from ralphman.events.bus import MAX_QUEUE_SIZE, EventBus  # noqa: F401
from ralphman.events.bus import bus  # noqa: F401
