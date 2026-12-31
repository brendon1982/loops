#!/usr/bin/env python3
"""Chat-support family: the turn manager and the chat auto-classifier.

Two cohesive pieces that sit beside the chat API and the chat consumer:

* :mod:`ralphman.chat_support.turns` — the turn manager: at most one
  running chat turn per chat, on a worker thread the HTTP request that
  started it returns immediately (202); owns the process-wide
  ``manager`` singleton and the shutdown-drain ``shutdown_event``;
* :mod:`ralphman.chat_support.chat_classifier` — the auto-classifier
  that renames a chat after its first turn via a durable-queue job
  (the consumer side lives in :mod:`ralphman.consumers.chat`).

Both modules carry process-wide state (the manager singleton, the
classifier's test seam), so import them through ONE name per process:
a flat ``from chat_support import turns`` and a package-qualified
``from ralphman.chat_support import turns`` are distinct module
objects with separate globals — the same dual-import discipline the
rest of the codebase follows (see ``watch_dispatcher/_common.py``).
"""
