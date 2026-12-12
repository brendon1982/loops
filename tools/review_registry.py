"""The review tool registry: the tool set offered to review agents.

``ralphman/agent/runner.py`` (the bounded single-shot agent runner)
binds this registry into its runs: the review steps inspect and verify
the change with the read-only tool set — the core tools minus the
workspace writers (run_command, read_file, search_file) plus the four
read-only Tree-sitter code tools (code_outline, code_symbol_at,
code_find_def, code_find_node) — and nothing else: no board tools, no
``progress_update``, no ``write_file``/``edit_file``. (``run_command``
stays, so workspace mutation is still technically possible via shell —
that is accepted for now.) The ``propose_goal`` tool for consolidation
lands with the coordinator and is deliberately NOT here: this registry
stays pure.

The dispatch logic and tool implementations stay shared with the other
registries via ``tools/core.py``; this module only decides which tools
the review agent sees.
"""

from __future__ import annotations

from tools.core import (
    READONLY_CODE_TOOL_SPECS,
    ToolOutcome,
    make_execute_tool,
    make_tool_metadata,
)
from tools.read_file import TOOL_SPEC as READ_FILE_SPEC
from tools.run_command import TOOL_SPEC as RUN_COMMAND_SPEC
from tools.search_file import TOOL_SPEC as SEARCH_FILE_SPEC

#: The tools the review agent offers to the model: the read-only core
#: tools (no ``write_file``/``edit_file``) plus the four read-only
#: Tree-sitter code tools.
TOOLS = [RUN_COMMAND_SPEC, READ_FILE_SPEC, SEARCH_FILE_SPEC] \
    + list(READONLY_CODE_TOOL_SPECS)

execute_tool = make_execute_tool(TOOLS)
tool_metadata = make_tool_metadata(TOOLS)

__all__ = ["TOOLS", "ToolOutcome", "execute_tool", "tool_metadata"]
