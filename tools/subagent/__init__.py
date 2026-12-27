"""The subagent tools: spawn and transcript read (chat registry) and
the report tool the subagent runs with.

The ``subagent`` spawn tool and the ``subagent_transcript`` reader are
chat-only (dispatched from ``tools/subagent/spawn.py`` and
``tools/subagent/transcript.py`` through the chat registry): the
coherent reader of a run's transcript is the parent that spawned the
run (it knows the run id) or a human; sibling runs are ignorant of
each other and must not cross-talk. The subagent registry
(``tools/chat_support/subagent_registry.py``) offers the core and code tools, the
browser tools, a read-only board subset, the board insight/query/
search tools, and one tool of its own:

* ``subagent_report`` (``tools/subagent/report.py``) — the REQUIRED
  final act of a subagent run: the run files its outcome here, and a
  run that ends without filing one is treated as failed. The v1
  implementation is a thin recorder — the runner consumes the filed
  report; the spec contract (parameters, required fields) is the
  stable part.

The chat-only transcript reader:

* ``subagent_transcript`` (``tools/subagent/transcript.py``) — reads a
  subagent run's persisted transcript through an injectable store seam
  (``run_transcripts``); the persistence layer wires the real binding.
  Output is modelled on ``goal_events``: seq order, filters
  (``after``/``limit``/``tail`` plus role/tool-name filters), explicit
  truncation markers, ``error: ...`` strings.

The specs live in ``tools/subagent/specs.py``; dispatch and labelling
branches live in ``tools/core/dispatch.py`` and
``tools/core/metadata.py`` (the chat registry is the only registry
that registers the spawn and transcript names, so they are unknown
elsewhere).
"""

from __future__ import annotations

from tools.subagent.report import TOOL_NAME as SUBAGENT_REPORT_TOOL_NAME
from tools.subagent.report import subagent_report
from tools.subagent.spawn import TOOL_NAME as SUBAGENT_TOOL_NAME
from tools.subagent.spawn import spawn_subagent
from tools.subagent.specs import (
    SUBAGENT_OWN_TOOL_SPECS,
    TOOL_SPEC_SUBAGENT,
    TOOL_SPEC_SUBAGENT_TRANSCRIPT,
)
from tools.subagent.transcript import subagent_transcript

__all__ = [
    "SUBAGENT_OWN_TOOL_SPECS",
    "SUBAGENT_REPORT_TOOL_NAME",
    "SUBAGENT_TOOL_NAME",
    "TOOL_SPEC_SUBAGENT",
    "TOOL_SPEC_SUBAGENT_TRANSCRIPT",
    "spawn_subagent",
    "subagent_report",
    "subagent_transcript",
]
