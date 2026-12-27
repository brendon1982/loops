"""Tool specs for the subagent-only tools: report and transcript."""

from __future__ import annotations

from tools.subagent.report import STATUSES, TOOL_NAME as REPORT_NAME
from tools.subagent.spawn import TOOL_NAME as SPAWN_NAME
from tools.subagent.transcript import ROLES as TRANSCRIPT_ROLES

TOOL_SPEC_SUBAGENT = {
    "type": "function",
    "function": {
        "name": SPAWN_NAME,
        "description": (
            "Spawn a subagent: an autonomous worker that completes "
            "one task in its own run and reports back. This call "
            "parks the conversation: the run starts in the "
            "background, the conversation waits, and when the run "
            "finishes a digest of its outcome is appended against "
            "this call and the conversation resumes. "
            "'brief' is the COMPLETE task description you write for "
            "the subagent, like a system prompt: goal, constraints, "
            "relevant context from the conversation, and the "
            "acceptance criteria. The subagent CANNOT ask questions "
            "and sees nothing of the conversation that is not in "
            "the brief — a guessed intent is the main failure mode, "
            "so leave nothing implied: include file paths, commands, "
            "and conventions it must follow. Convention: put "
            "standing context above a '## Task' heading and the task "
            "itself below it. The workspace scope ('workspace') is "
            "PER SPAWN — it does NOT inherit from the chat's own "
            "scope; pass the directory the run must work in on every "
            "call. The subagent files its outcome with "
            "the subagent_report tool. Use one call per "
            "independent task; batch several calls in one "
            "message: the batch runs, and when the runs have "
            "finished a digest of each outcome is appended "
            "against its call and the conversation resumes — "
            "park PAUSES the turn, it does not end it, so "
            "expect a result from the subagent following "
            "the call. Each digest identifies the task it answers "
            "and states how long the batch ran."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "brief": {
                    "type": "string",
                    "description": (
                        "The COMPLETE task brief (required): "
                        "goal, constraints, forwarded context, "
                        "acceptance criteria — everything the "
                        "subagent needs, with a '## Task' heading "
                        "marking the task itself."
                    ),
                },
                "label": {
                    "type": "string",
                    "description": (
                        "Short display name for the run "
                        "(optional)."
                    ),
                },
                "workspace": {
                    "type": "string",
                    "description": (
                        "The absolute path of the directory the "
                        "subagent works in (required): its file "
                        "tools and shell commands operate against "
                        "this directory. It must be a real, "
                        "existing directory; the scope is per "
                        "spawn and does NOT inherit from the "
                        "chat."
                    ),
                },
            },
            "required": ["brief", "workspace"],
            "additionalProperties": False,
        },
    },
}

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
#: composed from the shared groups). The ``subagent`` spawn tool is NOT
#: here — it is chat-only (appended by ``tools/chat_support/chat_registry.py``), as
#: is ``subagent_transcript``: the coherent reader of a run's transcript
#: is the parent that spawned the run (it knows the run id) or a human;
#: sibling runs are ignorant of each other and must not cross-talk.
SUBAGENT_OWN_TOOL_SPECS = [TOOL_SPEC_REPORT]
