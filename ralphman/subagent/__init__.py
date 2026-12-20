#!/usr/bin/env python3
"""The subagent runner and its dedicated worker queue.

A subagent run is one model/tool loop executed against a brief: the
parent authors the brief, the runner executes it end-to-end against
the model, and every step is persisted through the chat store's
subagent API (the transcript is the state — see
:mod:`ralphman.subagent.runner`). The durable job queue side lives in
:mod:`ralphman.subagent.worker`; restart recovery in
:mod:`ralphman.subagent.recovery`.

Deliberately isolated: nothing in this package imports ``ralphman.loop``
(the loop's board furniture does not transfer) and the chat engine does
not import this package (the ``subagent`` tool wiring is a sibling
concern).
"""

from .settings import SubagentSettings  # noqa: F401 — re-export surface

__all__ = ["SubagentSettings"]
