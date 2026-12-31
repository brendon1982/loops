#!/usr/bin/env python3
"""Cancel context: the exception raised when a turn is stopped.

A cancelled turn must report what was interrupted. When the cancel
lands mid-batch, the announced tool-call batch (persisted as an
assistant message before the batch ran) is split in two: the calls
already answered by a persisted tool result, and the calls interrupted
by the cancel. The cancel path persists a placeholder result for every
interrupted id so the stored transcript never dangles — the
:class:`TurnCancelled` exception carries the ids.

Re-exported from :mod:`ralphman.chat_engine.context` so every existing
``from chat_engine.context import TurnCancelled`` call site keeps
working; the canonical home is this module. Every importer uses the
package path (``ralphman.chat_engine.cancel``); the flat-name alias
machinery (``ralphman._flat_alias``) guarantees a bare
``chat_engine.cancel`` import resolves to this same module object, so
an engine-side ``except`` clause and a test's ``assertRaises`` always
see the identical ``TurnCancelled`` type.
"""

from __future__ import annotations


class TurnCancelled(Exception):
    """Raised inside :func:`run_chat_turn` when the turn is cancelled.

    Carries the cancel context so the raising site can report what was
    interrupted: ``announced`` is the full tool-call batch the turn
    announced (the persisted assistant message), and ``executed_ids``
    the subset already answered by a persisted tool result before the
    cancel landed. The remaining announced ids are interrupted — the
    cancel path persists a placeholder result for each of them so the
    transcript never dangles. Default None keeps plain
    ``TurnCancelled("...")`` construction working for every caller.
    """

    def __init__(self, *args, announced=None, executed_ids=()):
        super().__init__(*args)
        self.announced = announced or []
        self.executed_ids = set(executed_ids or ())

    @property
    def interrupted_ids(self):
        """Announced call ids whose result never landed (the danglers)."""
        return [call.get("id") for call in self.announced
                if call.get("id") and str(call["id"]) not in self.executed_ids]
