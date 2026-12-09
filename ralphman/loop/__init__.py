"""ralphman.loop: the v2 loop engine with a SQLite event sink.

This package is the v2 loop (Phase 2 of the Kanban scheduler plan,
``investigations/kanban-scheduler-plan.md``), a loop-concerns-only
package under RalphMan. Unlike the frozen ``ralph/`` disaster-recovery
loop, it never writes to the filesystem for logging: every event goes
to an :class:`~ralphman.loop.sinks.EventSink`, with
:class:`~ralphman.loop.sinks.SqliteEventSink` writing into the goal
database's ``events`` table.

Public surface::

    from ralphman.loop import run_loop, LoopResult, Settings
    from ralphman.loop.sinks import EventSink, MemorySink, SqliteEventSink
"""

from .engine import LoopResult, run_loop
from .settings import Settings
from .sinks import EventSink, MemorySink, SqliteEventSink

__all__ = [
    "EventSink",
    "LoopResult",
    "MemorySink",
    "Settings",
    "SqliteEventSink",
    "run_loop",
]
