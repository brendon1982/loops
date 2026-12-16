"""The review tool registry: the tool set offered to review agents.

``ralphman/agent/runner.py`` (the bounded single-shot agent runner)
binds this registry into its runs: the review steps inspect and verify
the change with the read-only tool set — the core tools minus the
workspace writers (run_command, read_file, search_file) plus the four
read-only Tree-sitter code tools (code_outline, code_symbol_at,
code_search_def, code_search_node) — plus ``progress_update`` (the
reviewer's write path to the per-feature progress record), plus the
eight browser tools (the reviewer may view the running system through
the browser under its session lease), and nothing else: no board
tools, no ``write_file``/``edit_file``. (``run_command``
stays, so workspace mutation is still technically possible via shell —
that is accepted for now.) The ``propose_goal`` tool for consolidation
lands with the coordinator and is deliberately NOT here: this registry
stays pure.

The progress record is NOT board.db: the coordinator opens a
per-feature ``ProgressStore`` (``data/review-progress/<feature_id>.db``)
and wires its ``read``/``replace`` callables into ``execute_tool`` the
same way the v2 loop registry does. Without a wired store the
dispatch branch reports an error instead of writing.

The compact tool (``tools/compact.py``'s loop variant) rides along too:
the agent runner collapses its run's in-memory message list with it
(keep-recent via ``shared.context_pressure.collapse_tool_results``), the
same wiring the v2 loop uses. The consolidation registry inherits it.

The dispatch logic and tool implementations stay shared with the other
registries via ``tools/core.py``; this module only decides which tools
the review agent sees.
"""

from __future__ import annotations

from tools.browser_tools import BROWSER_TOOL_SPECS
from tools.compact import LOOP_COMPACT_TOOL_SPEC
from tools.core import (
    READONLY_CODE_TOOL_SPECS,
    ToolOutcome,
    make_execute_tool,
    make_tool_metadata,
)
from tools.progress_update import TOOL_SPEC as PROGRESS_UPDATE_SPEC
from tools.read_file import TOOL_SPEC as READ_FILE_SPEC
from tools.run_command import TOOL_SPEC as RUN_COMMAND_SPEC
from tools.search_file import TOOL_SPEC as SEARCH_FILE_SPEC

#: The tools the review agent offers to the model: the read-only core
#: tools (no ``write_file``/``edit_file``), the four read-only
#: Tree-sitter code tools, ``progress_update`` (the reviewer's write
#: path to the per-feature progress record), and the in-memory
#: ``compact`` tool (the runner collapses its message list with it).
TOOLS = [RUN_COMMAND_SPEC, READ_FILE_SPEC, SEARCH_FILE_SPEC] \
    + list(READONLY_CODE_TOOL_SPECS) + [PROGRESS_UPDATE_SPEC,
                                        LOOP_COMPACT_TOOL_SPEC] \
    + list(BROWSER_TOOL_SPECS)

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
