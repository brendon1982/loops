#!/usr/bin/env python3
"""The chat storage package: catalogue + per-chat message databases.

The former single-module ``ralphman/chats.py`` was split into focused
submodules (no file exceeds ~500 lines):

* :mod:`ralphman.chats.base` — shared constants, error types
  (:class:`ChatNotFoundError`, :class:`ChatStoreClosedError`), the
  per-chat database path helper (:func:`chat_db_path`), and the
  row-to-dict converters.
* :mod:`ralphman.chats.store` — the :class:`ChatStore` catalogue
  operations and the class assembly.
* :mod:`ralphman.chats.messages` — per-chat message operations
  (mixed into :class:`ChatStore`).
* :mod:`ralphman.chats.compactions` — compaction operations (mixed
  into :class:`ChatStore`).
* :mod:`ralphman.chats.queued` — queued-message operations (mixed
  into :class:`ChatStore`).
* :mod:`ralphman.chats.subagent_runs` — subagent-run records
  (catalogue) and their transcripts (per-chat, run-scoped); mixed
  into :class:`ChatStore`.
* :mod:`ralphman.chats.branch` — the branch operation (prefix copy
  with cut validation, :class:`BranchCutInvalidError`); mixed into
  :class:`ChatStore`.

This ``__init__`` re-exports the public API so every existing
``from ralphman import chats`` / ``import chats`` / ``from chats import
...`` consumer keeps working unchanged. The full design documentation
lives in the :mod:`ralphman.chats.store` module docstring.
"""

from __future__ import annotations

from .branch import BranchCutInvalidError
from .queued import QUEUE_DEPTH_CAP, QueueFullError
from .status_ops import CHAT_STATUSES
from .subagent_runs import RUN_STATUSES
from .store import (
    CATALOGUE_DB,
    DATA_DIR,
    ChatNotFoundError,
    ChatStore,
    ChatStoreClosedError,
    chat_db_path,
)

__all__ = [
    "CATALOGUE_DB",
    "CHAT_STATUSES",
    "DATA_DIR",
    "QUEUE_DEPTH_CAP",
    "BranchCutInvalidError",
    "ChatNotFoundError",
    "ChatStore",
    "ChatStoreClosedError",
    "QueueFullError",
    "RUN_STATUSES",
    "chat_db_path",
]
