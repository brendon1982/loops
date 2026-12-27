"""The read-only insight board tools: history, events, stats.

Each tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

* ``board_history`` — the append-only ``card_history`` movement log
  (per goal oldest-first, or board-wide newest-first with paging).
  Goal ids are resolved to titles so the log stays readable even after
  a goal is deleted.
* ``goal_events`` — a goal's loop event stream, read straight from the
  ``events`` table of the goal's goal database (SQLite is the source of
  truth; the filesystem archive is derived and never read here).
* ``board_stats`` — canned aggregates over the board: per-column counts,
  completion vs failure rate, iteration-count statistics for done goals,
  oldest backlog age, and started/finished counts in a window.

Read-only contract
------------------

None of these tools ever mutates a database. The board catalogue is
opened through ``tools.sqlite_conn.connect(path, mode="readonly")``
(which builds the ``file:...?mode=ro`` URI and opens with ``uri=True``)
so a write attempt fails at the connection level, and the per-card goal
databases are opened the same way.

Registration
------------

The ``TOOL_SPEC``s are appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Board tools are chat-only and never registered for
the loops.

The implementation lives in focused sibling modules:

- ``tools/board_insight/specs.py`` — the three ``TOOL_SPEC`` dicts and
  ``BOARD_INSIGHT_TOOL_SPECS``.
- ``tools/board_insight/support.py`` — shared read-only connection
  helpers and argument validators.
- ``tools/board_insight/history.py`` — ``board_history``.
- ``tools/board_insight/events.py`` — ``goal_events``.
- ``tools/board_insight/stats.py`` — ``board_stats``.

This package re-exports the public names so ``from tools.board_insight
import ...`` keeps working unchanged.
"""

from __future__ import annotations

from tools.board_insight.events import goal_events
from tools.board_insight.history import board_history
from tools.board_insight.specs import BOARD_INSIGHT_TOOL_SPECS
from tools.board_insight.specs import TOOL_SPEC_EVENTS
from tools.board_insight.specs import TOOL_SPEC_HISTORY
from tools.board_insight.specs import TOOL_SPEC_STATS
from tools.board_insight.stats import board_stats

__all__ = [
    "BOARD_INSIGHT_TOOL_SPECS",
    "TOOL_SPEC_EVENTS",
    "TOOL_SPEC_HISTORY",
    "TOOL_SPEC_STATS",
    "board_history",
    "board_stats",
    "goal_events",
]
