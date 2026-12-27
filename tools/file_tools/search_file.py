"""The `search_file` tool: find where a pattern is and show the code around it.

Fuses the "grep -n then sed -n" shell chain into one call: locate matches for
a literal (or regex) pattern and return each match plus surrounding context
lines, so the model sees whole function bodies instead of bare signature
lines. Output is bounded by construction: matches are capped at
`max_matches`, the header reports the true total so the model knows to
narrow the search, and a total byte budget (`max_bytes`, default
`DEFAULT_MAX_BYTES`) stops accumulation before the result can blow up the
context window.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

TOOL_NAME = "search_file"

TOOL_SPEC = {
    "type": "function",
    "short_description": "find a pattern in a file or directory, "
                         "with context lines",
    "nudge_section": "file",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Search a file or directory in the workspace for a pattern and "
            "return each match with surrounding context lines. Literal "
            "substring match by default; set regex=True to treat the pattern "
            "as a regular expression. Results are capped at max_matches and "
            "the header reports the true total when truncated. Total output "
            "is also bounded by a byte budget; when it is exceeded the "
            "result is truncated and a marker reports the true totals. "
            "Individual very long lines are centered-truncated (head + "
            "marker + tail) so minified or JSONL content stays scannable."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "The text (or regex) to find.",
                },
                "path": {
                    "type": "string",
                    "description": (
                        "File or directory relative to the workspace. When "
                        "omitted, search the whole workspace. When a "
                        "directory, recurse into it."
                    ),
                },
                "context_lines": {
                    "type": "integer",
                    "description": (
                        "Lines of surrounding code to return around each "
                        "match (default 5)."
                    ),
                },
                "max_matches": {
                    "type": "integer",
                    "description": (
                        "Cap on the number of matches returned (default 20)."
                    ),
                },
                "regex": {
                    "type": "boolean",
                    "description": (
                        "When true, treat pattern as a regular expression; "
                        "when false (default), match it as a literal "
                        "substring."
                    ),
                },
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
}

DEFAULT_CONTEXT_LINES = 5
DEFAULT_MAX_MATCHES = 20
#: Total byte budget for the accumulated result when no budget is supplied
#: (same convention as `read_file`'s default; the `max_output` setting is
#: threaded in by `tools/core.py` as the default budget).
DEFAULT_MAX_BYTES = 8000

#: Bytes reserved from the budget for the truncation marker, so the final
#: result (sections + marker) never exceeds the budget.
MARKER_RESERVE = 128

#: Maximum characters of any single line printed in the output. Longer
#: lines are centered-truncated (head + marker + tail), mirroring the
#: head/tail style of `run_command`'s output truncation. Matching still
#: happens on the full line; only printing is truncated. The
#: ``searchLineMaxChars`` setting is threaded in by `tools/core.py` as the
#: effective threshold; this constant is the no-setting fallback.
MAX_LINE_CHARS = 500

# Directories skipped during recursion: heavy or irrelevant to source
# search. The ``searchSkipDirs`` setting is threaded in by `tools/core.py`;
# this constant is the no-setting fallback.
SKIP_DIRS = {".git", "__pycache__", "node_modules"}


def _is_binary(data: bytes) -> bool:
    """Heuristic matching common practice: NUL byte means binary."""
    return b"\x00" in data


def _truncate_line(line: str, max_chars: int = MAX_LINE_CHARS) -> str:
    """Centered truncation of one line: head + marker + tail.

    Lines longer than `max_chars` keep a head portion (roughly a
    third, like `run_command`'s output truncation) and a tail portion,
    joined by a marker naming the line's true length. Short lines are
    returned untouched.
    """
    if len(line) <= max_chars:
        return line
    head = line[: max_chars // 3]
    tail = line[-(max_chars // 3) :]
    marker = f"... [line truncated: {len(line)} chars] ..."
    return head + marker + tail


def _match_lines(lines: list[str], pattern: str, regex: bool):
    """Return the 0-based indices of lines matching `pattern`.

    Raises `re.error` when `regex` is True and the pattern is invalid.
    """
    if regex:
        compiled = re.compile(pattern)
        return [i for i, line in enumerate(lines) if compiled.search(line)]
    return [i for i, line in enumerate(lines) if pattern in line]


def _merge_windows(indices: list[int], total_lines: int, context: int):
    """Merge match indices into (start, end) 0-based inclusive windows.

    Overlapping (or adjacent) context windows are merged so no line is
    printed twice.
    """
    windows: list[list[int]] = []
    for idx in indices:
        start = max(0, idx - context)
        end = min(total_lines - 1, idx + context)
        if windows and start <= windows[-1][1] + 1:
            windows[-1][1] = max(windows[-1][1], end)
        else:
            windows.append([start, end])
    return windows


def _count_matches_in_file(target: Path, pattern: str, regex: bool) -> int:
    """Count matching lines in one file without building output.

    Used after byte-budget truncation to report the true number of matches
    still not shown. Skips unreadable and binary files like the search does.
    """
    try:
        data = target.read_bytes()
    except OSError:
        return 0
    if _is_binary(data):
        return 0
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
    try:
        return len(_match_lines(text.splitlines(), pattern, regex))
    except re.error:
        return 0


def _search_one_file(
    target: Path,
    display_path: str,
    pattern: str,
    regex: bool,
    context: int,
    remaining: int,
    line_max_chars: int = MAX_LINE_CHARS,
):
    """Search one file. Returns (header, body, matches_used) or None if skipped."""
    try:
        data = target.read_bytes()
    except OSError:
        return None
    if _is_binary(data):
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")

    lines = text.splitlines()
    try:
        indices = _match_lines(lines, pattern, regex)
    except re.error as exc:
        return f"error: invalid regex: {exc}"

    total = len(indices)
    if total == 0:
        return None

    take = indices[:remaining]
    # Merge only the windows of the matches actually returned, so the
    # output stays bounded by max_matches.
    windows = _merge_windows(take, len(lines), context)

    header = f"path: {display_path}, matches: {len(take)} of {total}"
    if len(take) < total:
        header += " (truncated)"

    body_parts = []
    for start, end in windows:
        for lineno in range(start, end + 1):
            body_parts.append(
                f"{lineno + 1}: {_truncate_line(lines[lineno], line_max_chars)}")
        body_parts.append("--")
    if body_parts and body_parts[-1] == "--":
        body_parts.pop()

    return header, "\n".join(body_parts), len(take)


def search_file(
    pattern: str,
    workspace: Path,
    path: str | None = None,
    context_lines: int | None = None,
    max_matches: int | None = None,
    regex: bool = False,
    max_bytes: int | None = None,
    default_max_bytes: int | None = None,
    default_context_lines: int | None = None,
    default_max_matches: int | None = None,
    skip_dirs: list[str] | None = None,
    line_max_chars: int | None = None,
) -> str:
    """Search `path` (file or directory) under `workspace` for `pattern`.

    Returns a model-visible result string: a header per file with the match
    count, then the matched regions with context lines.

    The accumulated output is bounded by a total byte budget: `max_bytes`
    when supplied, otherwise `default_max_bytes` (the `max_output` setting,
    threaded in by `tools/core.py`), otherwise `DEFAULT_MAX_BYTES`. When the
    next section would exceed the budget, accumulation stops and a marker
    reports the true totals so the model can narrow the search.

    The per-call `context_lines` / `max_matches` arguments always win; the
    `default_*` parameters (the settings threaded in by `tools/core.py`)
    only replace the module constants when the model omits the arguments.
    `skip_dirs` replaces `SKIP_DIRS` for directory recursion, and
    `line_max_chars` replaces `MAX_LINE_CHARS` for per-line truncation.
    """
    if pattern is None or not pattern:
        return "error: pattern must not be empty"
    if context_lines is None:
        context_lines = default_context_lines
    if context_lines is None:
        context_lines = DEFAULT_CONTEXT_LINES
    if max_matches is None:
        max_matches = default_max_matches
    if max_matches is None:
        max_matches = DEFAULT_MAX_MATCHES
    if max_bytes is None:
        max_bytes = default_max_bytes
    if max_bytes is None:
        max_bytes = DEFAULT_MAX_BYTES
    if line_max_chars is None:
        line_max_chars = MAX_LINE_CHARS
    if context_lines < 0:
        return "error: context_lines must be at least 0"
    if max_matches < 1:
        return "error: max_matches must be at least 1"
    if max_bytes < 1:
        return "error: max_bytes must be at least 1"
    if line_max_chars < 50:
        return "error: line_max_chars must be at least 50"
    if skip_dirs is None:
        skip_dirs = sorted(SKIP_DIRS)
    skip_set = set(skip_dirs)

    if regex:
        try:
            re.compile(pattern)
        except re.error as exc:
            return f"error: invalid regex: {exc}"

    workspace = workspace.resolve()
    if path is None or not path.strip():
        target = workspace
    else:
        target = (workspace / path).resolve()
        try:
            target.relative_to(workspace)
        except ValueError:
            return f"error: path escapes the workspace: {path}"
    if not target.exists():
        return f"error: no such file or directory: {path}"

    if target.is_file():
        candidates = [target]
    else:
        candidates = []
        for root, dirs, files in os.walk(target):
            root_path = Path(root)
            dirs[:] = sorted(d for d in dirs if d not in skip_set)
            for name in sorted(files):
                candidates.append(root_path / name)

    sections = []
    remaining = max_matches
    bytes_used = 0
    byte_truncated = False
    stop_index = len(candidates)
    # Reserve room for the truncation marker so the final result (sections
    # plus marker) never exceeds the byte budget.
    section_budget = max(0, max_bytes - MARKER_RESERVE)
    for idx, candidate in enumerate(candidates):
        if remaining <= 0:
            stop_index = idx
            break
        try:
            display = str(candidate.relative_to(workspace))
        except ValueError:
            display = str(candidate)
        result = _search_one_file(
            candidate, display, pattern, regex, context_lines, remaining,
            line_max_chars=line_max_chars,
        )
        if result is None:
            continue
        if isinstance(result, str):
            return result
        header, body, used = result
        section = header + "\n" + body
        section_bytes = len(section.encode("utf-8")) + (2 if sections else 0)
        if bytes_used + section_bytes > section_budget:
            byte_truncated = True
            stop_index = idx
            break
        remaining -= used
        bytes_used += section_bytes
        sections.append(section)

    if not byte_truncated:
        if not sections:
            return f"no matches for pattern: {pattern}"
        return "\n\n".join(sections)

    # Count the true totals of what is not shown so the model knows how
    # much it is missing and can narrow the search.
    extra_matches = 0
    extra_files = 0
    for candidate in candidates[stop_index:]:
        count = _count_matches_in_file(candidate, pattern, regex)
        if count:
            extra_matches += count
            extra_files += 1
    marker = (
        f"... [output truncated at {max_bytes} bytes; "
        f"{extra_matches} more matches in {extra_files} files not shown]"
    )
    if not sections:
        return marker
    return "\n\n".join(sections) + "\n" + marker
