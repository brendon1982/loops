#!/usr/bin/env python3
"""Kanban board storage for RalphMan: catalogue + per-goal databases.

Two kinds of SQLite database are used:

* a central board catalogue database (``data/board.db``) listing every
  card (id, title, column, position, timestamps) plus the append-only
  ``card_history`` movement log;
* one database per card (``data/goals/goal-<id>.db``) holding that
  card's goal text, loop iterations, event stream, and exporter
  high-water mark.

All access goes through the :class:`BoardStore` abstraction so the
storage engine can be swapped out later without touching the server or
the UI. The package mirrors :mod:`chats` in structure and style, and
:class:`BoardStore` is composed from one mixin module per
responsibility group:

* :mod:`~ralphman.board.db` — connection factory, migrations, position
  scheme, history append helpers;
* :mod:`~ralphman.board.cards` — card CRUD, movement/ordering, listing;
* :mod:`~ralphman.board.features` — feature CRUD, card scoping, rollup;
* :mod:`~ralphman.board.feature_run_order` — the feature's predicted
  run order (the payload ordering the scheduler's pick mirrors);
* :mod:`~ralphman.board.feature_links` — directed feature links;
* :mod:`~ralphman.board.tags` — card tagging;
* :mod:`~ralphman.board.links` — directed card links;
* :mod:`~ralphman.board._links_common` — the shared link implementation
  both link mixins delegate to (table/entity parameterized);
* :mod:`~ralphman.board.comments` — append-only card comments;
* :mod:`~ralphman.board.history` — movement-history queries;
* :mod:`~ralphman.board.search` — the ``card_search`` FTS5 index.

Design notes
------------

* ``move_card`` appends a ``card_history`` row for every successful
  movement (and for card creation, with ``from_column`` NULL and reason
  ``create``). ``reorder`` — a pure position change within the same
  column — deliberately does NOT write history: it is not a movement,
  just a re-sequencing of cards already in the same column.
* ``position`` is REAL, so inserting at a given position is a midpoint
  insert between neighbours (O(1) writes, no renumbering).
* Card deletion removes the card row, its ``card_tags`` rows, and its
  goal database file, but ``card_history`` rows survive: the log is
  append-only and outlives the cards it describes. Orphan tag names may
  remain in ``tags`` (tag names are cheap to recreate on demand).
* Tag names are normalised (trimmed, lowercased) and created on demand
  in the ``tags`` table; ``card_tags`` links cards to tags.
* ``card_links`` records relations between cards (``depends_on``,
  ``related_to``). ``depends_on`` is the sole sequencing/gating edge;
  ``related_to`` is an undirected association. ``from_id``/``to_id``
  are deliberately NOT foreign keys (the log-style tables in this
  schema outlive cards): deleting a card removes its link rows
  explicitly, and a link whose target card no longer exists simply
  resolves to ``(deleted)``. ``depends_on`` links are cycle-checked on
  insert; self links are refused for every kind.
* ``feature_links`` records the same relation shape between FEATURES
  (the feature-level counterpart of ``card_links``; the two id
  namespaces are disjoint, so the tables are separate). The same
  rules hold: no self-links, cycle-checked ``depends_on`` inserts, and
  a link whose target feature is gone resolves to ``(deleted)``. A
  feature's ``depends_on`` predecessors gate the scheduler: the goals
  of a feature with an unmet predecessor (not ``complete``) are not
  picked until the predecessor completes (see
  :meth:`BoardStore.blocked_features`).
* ``card_comments`` holds the card's annotations (decisions, caveats,
  context). Comments are append-only: there is no update or delete of
  individual comments. ``card_id`` is deliberately NOT a foreign key;
  deleting a card removes its comment rows explicitly.
* The ``card_search`` FTS5 index (board database) covers card
  ``title``/``description``, the goal ``title``/``body`` of each
  card's goal database, the card's comment texts, and feature
  ``title``/``description``. FTS5
  triggers cannot reach across databases, so the index is maintained
  by explicit calls: :meth:`BoardStore.rebuild_search_index` for a
  full rebuild, and the per-card / per-feature hooks
  (:meth:`_index_card`, :meth:`_unindex_card`,
  :meth:`refresh_card_search`, :meth:`_index_feature`,
  :meth:`_unindex_feature`) invoked from create/update/delete and
  goal-text writes. A one-time bootstrap rebuilds the index on first
  store construction when it is empty but cards exist.
* Features are the feature-level work entities: a
  ``features`` table in the board database plus a nullable
  ``cards.feature_id`` scoping column. Feature status changes are
  recorded in ``card_history`` with the feature id as ``card_id``
  (``from_column``/``to_column`` hold the feature status; ``reason``
  is ``create`` or ``status``) — the table is append-only and
  survives deletion by design, so feature history outlives the
  feature row just like card history outlives cards.
* Feature deletion policy (settled decision 14): cascade for
  non-done child cards. Deleting a feature deletes its goal cards
  that are not in ``done`` (and their goal database files), keeps
  done cards (their history/events survive), and removes the
  feature's ``card_search`` index rows. When a child card is
  currently running (in ``wip``), the deletion path first signals the
  in-server scheduler's cancel event via the optional ``stop_hook``
  (wired to the scheduler's ``stop_current`` by ``paths``) so the
  loop observes the cancellation before its rows are removed.
"""

from __future__ import annotations

import os

from ralphman.shared.clock import RealClock

from ._common import (  # noqa: F401  (re-exported public names)
    BOARD_DB,
    COLUMNS,
    DATA_DIR,
    FEATURE_REASONS,
    FEATURE_STATUSES,
    LINK_KINDS,
    REASONS,
    CardNotFoundError,
    FeatureNotFoundError,
    goal_db_path,
    publish_created,
    resolve_goal_db,
)
from .cards import CardsMixin
from .comments import CommentsMixin
from .db import DbMixin
from .features import FeaturesMixin
from .feature_links import FeatureLinksMixin
from .feature_run_order import RunOrderMixin
from .history import HistoryMixin
from .links import LinksMixin
from .search import SearchMixin
from .tags import TagsMixin

__all__ = [
    "BOARD_DB",
    "COLUMNS",
    "DATA_DIR",
    "FEATURE_REASONS",
    "FEATURE_STATUSES",
    "LINK_KINDS",
    "REASONS",
    "BoardStore",
    "CardNotFoundError",
    "FeatureNotFoundError",
    "goal_db_path",
    "publish_created",
    "resolve_goal_db",
]


class BoardStore(CardsMixin, FeaturesMixin, RunOrderMixin,
                  FeatureLinksMixin, TagsMixin,
                  LinksMixin, CommentsMixin, HistoryMixin, SearchMixin,
                  DbMixin):
    """Abstraction over Kanban board persistence.

    The public surface (create/get/update/delete/move/reorder/history) is
    the contract the server relies on; alternative backends can implement
    the same methods and be dropped in. The implementation is composed
    from the mixin modules listed in the package docstring; this class
    only owns construction.
    """

    def __init__(self, board_path: str = None, directory: str = None,
                 stop_hook=None,
                 journal_mode: str = None, clock=None):
        self.board_path = board_path or BOARD_DB
        # Time seam (test-only in practice): the file-removal retry
        # backoff in :mod:`ralphman.board.db` goes through this clock.
        # ``None`` — the production default — keeps RealClock,
        # byte-identical to the former direct time.sleep call.
        self._clock = clock if clock is not None else RealClock()
        self.directory = directory or os.path.join(
            os.path.dirname(self.board_path), "goals")
        # Test-only seam (see tools/support/sqlite_conn.py): ``None`` — the
        # production default — keeps WAL everywhere. Tests may pass an
        # explicit journal mode (e.g. "OFF") so throwaway databases skip
        # the WAL close-time checkpoint. Production never passes it.
        self.journal_mode = journal_mode
        # Optional callable invoked before a feature deletion removes a
        # currently-running (wip) child card: it must signal the
        # scheduler's cancel event (``Scheduler.stop_current``) so the
        # loop observes the cancellation before its rows are removed.
        # ``paths`` wires it to the in-server scheduler; tests may pass
        # a fake. None means no scheduler is reachable (deletion still
        # proceeds — the wip card is simply removed).
        self.stop_hook = stop_hook
        os.makedirs(os.path.dirname(self.board_path), exist_ok=True)
        os.makedirs(self.directory, exist_ok=True)
        self._migrate_board()
        self._bootstrap_search_index()

# --------------------------------------------------------------------------
# Bare-import alias (both roots are on sys.path: ``src/`` and ``src/ralphman/``).
# --------------------------------------------------------------------------
#
# ``ralphman.board`` and a bare ``import board`` are otherwise two
# distinct module objects, and the exception classes each copy re-exports
# (``CardNotFoundError``, ``FeatureNotFoundError``) diverge with them:
# production code (``board_api``) catches the qualified identity while a
# test constructing a store from the bare one raises the other's class,
# and the ``except`` never matches. Alias the two package names to the
# same module object so every re-exported name — and every ``except``
# — stays single per process, mirroring the ``events``/``events_log``/
# ``migrations`` packages' aliasing.
import sys as _sys

_self = _sys.modules[__name__]
if _self.__name__ == "ralphman.board":
    # Loaded as ``ralphman.board``: alias the bare name to the same object.
    # ``setdefault`` so a bare ``board`` module already loaded first is
    # never replaced (the reverse direction aliases below).
    _sys.modules.setdefault("board", _self)
elif _self.__name__ == "board":
    # Loaded bare (``ralphman/`` on sys.path; the package directory wins
    # over the legacy ``board.py`` shim only when the parent package was
    # not imported first — see the shim's own hand-off logic). The
    # import machinery has already registered ``ralphman.board`` in
    # ``sys.modules`` before this module's code runs (the parent
    # attribute import happens first), so a plain ``not in`` guard can
    # never fire; check whether the registered entry is *this* module
    # instead. It is not (the parent import executed this same file
    # under the qualified name and stored that separate object), so
    # replace it with the bare module — every later
    # ``from ralphman import board`` binds this object, keeping the
    # exception classes and ``BoardStore`` single.
    _sys.modules["ralphman.board"] = _self
    _pkg = _sys.modules.get("ralphman")
    if _pkg is not None and getattr(_pkg, "board", None) is not _self:
        _pkg.board = _self
