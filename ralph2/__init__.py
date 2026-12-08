"""ralph2: the new loop engine with a SQLite event sink.

This package is the Phase-2 loop engine from the Kanban scheduler plan
(``investigations/kanban-scheduler-plan.md``). Unlike the frozen
``ralph/`` disaster-recovery loop, it never writes to the filesystem for
logging: every event goes to an :class:`~ralph2.sinks.EventSink`, with
:class:`~ralph2.sinks.SqliteEventSink` writing into the goal database's
``events`` table.

Public surface::

    from ralph2 import run_loop, LoopResult, Settings
    from ralph2.sinks import EventSink, MemorySink, SqliteEventSink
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