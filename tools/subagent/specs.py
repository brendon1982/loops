"""Tool specs for the subagent-only tools: report and transcript."""

from __future__ import annotations

from tools.subagent.report import STATUSES, TOOL_NAME as REPORT_NAME
from tools.subagent.transcript import ROLES as TRANSCRIPT_ROLES

TOOL_SPEC_REPORT = {
    "type": "function",
    "function": {
        "name": REPORT_NAME,
        "description": (
            "File the outcome of this subagent run. This is the "
            "REQUIRED final act of a subagent run: file the report "
            "before ending, because a run that ends without filing "
            "one is treated as failed. 'summary' (required) says "
            "what was done; optionally report the status, the files "
            "touched, the test results, and open questions."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": list(STATUSES),
                    "description": "How the run ended.",
                },
                "summary": {
                    "type": "string",
                    "description": (
                        "What was done during the run (required)."
                    ),
                },
                "files_touched": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files created or modified.",
                },
                "test_results": {
                    "type": "string",
                    "description": "How the tests went, if run.",
                },
                "open_questions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Unresolved questions for the caller."
                    ),
                },
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
    },
}

TOOL_SPEC_SUBAGENT_TRANSCRIPT = {
    "type": "function",
    "function": {
        "name": "subagent_transcript",
        "description": (
            "Read a subagent run's persisted transcript. Rows are "
            "returned in seq order with seq, role (user/assistant/"
            "tool), the tool name for tool rows, content (truncated "
            "with an explicit marker), and created timestamp. "
            "Optionally filter by role, tool name, and/or a seq "
            "high-water mark (after). Set tail to return the newest "
            "limit rows instead of the oldest."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "run_id": {
                    "type": "string",
                    "description": "The run whose transcript to read.",
                },
                "role": {
                    "type": "string",
                    "enum": list(TRANSCRIPT_ROLES),
                    "description": "Only rows with this role.",
                },
                "tool_name": {
                    "type": "string",
                    "description": (
                        "Only rows carrying this tool name "
                        "(tool-call rows)."
                    ),
                },
                "after": {
                    "type": "integer",
                    "description": (
                        "Only rows with seq greater than this value "
                        "(resume marker)."
                    ),
                },
                "limit": {
                    "type": "integer",
                    "description": (
                        "Maximum rows to return (default 100, "
                        "max 500)."
                    ),
                },
                "tail": {
                    "type": "boolean",
                    "description": (
                        "Return the newest limit matching rows "
                        "instead of the oldest (cannot be combined "
                        "with after)."
                    ),
                },
            },
            "required": ["run_id"],
            "additionalProperties": False,
        },
    },
}

#: The subagent registry's own tool specs (everything else it offers is
#: composed from the shared groups).
SUBAGENT_OWN_TOOL_SPECS = [TOOL_SPEC_REPORT, TOOL_SPEC_SUBAGENT_TRANSCRIPT]
