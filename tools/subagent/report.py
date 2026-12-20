"""The ``subagent_report`` tool: file the outcome of a subagent run.

Filing the report is the REQUIRED final act of a subagent run — a run
that ends without one is treated as failed (the tool description says
this explicitly so the model cannot miss it).

The v1 implementation is a thin recorder: it validates the filed
fields and returns a confirmation string. The subagent runner owns the
record — it consumes the call's arguments and persists them; this tool
exists so the contract is stable and the runner has a single, named
dispatch point to read from. The module never touches the board, the
chat, or any store.
"""

from __future__ import annotations

TOOL_NAME = "subagent_report"

#: The run outcomes a subagent may report.
STATUSES = ("complete", "failed", "blocked")


def subagent_report(arguments: dict) -> str:
    """Validate one filed report; return a confirmation string.

    ``summary`` is required (a run that reports nothing about what was
    done has not reported); ``files_touched`` and ``open_questions``
    must be arrays; ``test_results`` must be text. Errors are always
    ``error: ...`` strings — no exception escapes.
    """
    summary = str(arguments.get("summary") or "").strip()
    if not summary:
        return "error: summary is required"
    status = str(arguments.get("status") or "").strip()
    if status and status not in STATUSES:
        return ("error: status must be one of %s"
                % ", ".join(STATUSES))
    files = arguments.get("files_touched")
    if files is not None and not isinstance(files, list):
        return "error: files_touched must be an array"
    questions = arguments.get("open_questions")
    if questions is not None and not isinstance(questions, list):
        return "error: open_questions must be an array"
    tests = arguments.get("test_results")
    if tests is not None and not isinstance(tests, str):
        return "error: test_results must be a string"
    reported = status or "unspecified"
    return ("subagent_report recorded (status=%s): %s"
            % (reported, summary))
