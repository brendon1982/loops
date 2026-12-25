"""Truncated-response detection and nudge wording for the loop engine.

A model turn that ran out of tokens mid-response fails in two shapes:
the authoritative ``finish_reason == "length"`` path in
:func:`ralphman.loop.steps.run_iteration` covers truncation detected
from the response metadata, while the content helpers here stay for a
different failure mode — a ``stop`` turn whose text looks like an XML
tool call that never emitted a structured call, which the stop reason
cannot detect. Both shapes get a bounded retry nudge (the step budget
is the implicit cap).

Moved here from ``ralphman/loop/steps.py``: the iteration step loop and
the tool-call executor plus the context-recovery wiring kept that
module at the file-size limit; these helpers are a cohesive unit of
their own (detection + the wording they send back).
"""

from __future__ import annotations

import re

#: A model turn that opens an XML-style tool call but never closes it
#: is a response that ran out of tokens mid-tag.
XML_TOOL_CALL_RE = re.compile(r"<tool_call>\s*<function=(\w+)>", re.I)


def looks_truncated_tool_call(content: str) -> bool:
    """True when content opens an XML tool call that is never closed."""
    if "<tool_call>" not in content:
        return False
    return "</tool_call>" not in content


def truncated_tool_call_message(content: str) -> str:
    """The nudge sent back when a tool call was truncated mid-tag."""
    return (
        "Your previous response contained a tool call written as XML text "
        "that was cut off before it closed (the response hit the token "
        "limit). Do not write tool calls as XML text: use the structured "
        "tool-call interface instead. If the file you were writing is "
        "large, split it into smaller write_file/append calls."
    )


def length_truncated_message() -> str:
    """The nudge sent back when a turn was truncated at the token cap."""
    return (
        "Your previous response was cut off because it hit the maximum "
        "response length. Break the remaining work into smaller steps: "
        "emit the part you can finish now, then make tool calls to "
        "continue (e.g. append the rest of a large file in a separate "
        "call)."
    )
