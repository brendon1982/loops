"""Normalisation of tool results and tool calls.

This is the shared canonical copy (seeded from the v2 loop's former
vendored ``normalization.py``);
every consumer except the frozen v1 loop uses this version.

Tool results are normalised before duplicate detection so that cosmetic
differences (line endings, timing lines) do not hide a repeated result.
Tool calls coming from the API are normalised into a canonical shape with
stable ids.
"""

from __future__ import annotations

import json

from .constants import DURATION_LINE_RE


def normalize_tool_result(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = DURATION_LINE_RE.sub("", text, count=1)
    return text.strip()


def normalize_tool_calls(tool_calls: list[dict], step: int) -> list[dict]:
    normalized = []
    for index, call in enumerate(tool_calls):
        function = call.get("function") or {}
        arguments = function.get("arguments", "{}")
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments)
        normalized.append(
            {
                "id": call.get("id") or f"call_{step}_{index}",
                "type": "function",
                "function": {
                    "name": function.get("name", ""),
                    "arguments": arguments,
                },
            }
        )
    return normalized
