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
working; the canonical home is this module.

The canonical module name is the package path (``ralphman.
chat_engine.cancel``) and the engine's ``except`` clauses are keyed on
its ``TurnCancelled``. When ``ralphman/`` itself also sits on
``sys.path`` (the tests' dual-import layout), this file can load a
second time under the alias ``chat_engine.cancel``; the unification
block at the bottom of this file guarantees both names share ONE
``TurnCancelled`` class, so an engine-side ``except`` clause and a
test's ``assertRaises`` always see the identical type.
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


# Import-time unification under the tests' dual-import layout: this
# file can load BOTH as ``ralphman.chat_engine.cancel`` (the canonical
# name — the engine modules import it package-qualified) and as
# ``chat_engine.cancel`` (the sys.path-relative alias). Two module
# objects would carry two distinct TurnCancelled classes and the
# engine's ``except`` clauses (keyed on one side's class) would
# silently miss an exception raised from the other.
#
# Whichever side loads second adopts the side that loaded first:
# * alias loads first — register THIS module object under the
#   canonical name, so the later canonical import reuses this very
#   module (and its class) instead of executing the file a second
#   time;
# * canonical loads first — rebind THIS module's ``TurnCancelled``
#   attribute to the canonical class. The alias-side engine modules
#   import the class from this module AFTER it finishes loading, so
#   every ``from ... import`` binding on both sides resolves to the
#   one canonical class object.
import sys as _sys

if __name__ == "chat_engine.cancel":  # pragma: no cover - import-time
    _canonical = _sys.modules.get("ralphman.chat_engine.cancel")
    if _canonical is None:
        _sys.modules.setdefault("ralphman.chat_engine.cancel",
                                _sys.modules[__name__])
    elif _canonical is not _sys.modules[__name__]:
        TurnCancelled = _canonical.TurnCancelled
