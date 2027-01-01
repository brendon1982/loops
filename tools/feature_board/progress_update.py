"""The `progress_update` tool: update the loop's progress record.

The v2 loop keeps its progress record in the card's goal database
(``ralphman/loop/progress_store.py``), not in a ``PROGRESS.md`` file. This tool
is the model's write path to that record:

* ``mode="append"`` (default): append ``content`` as a new section
  (blank-line-joined, mirroring the old file-append semantics);
* ``mode="replace"``: rewrite the record — either wholesale with
  ``content``, or by applying exact-match ``{find, replace}`` hunks
  (mirroring :mod:`tools.file_tools.edit_file` discipline: each ``find`` must match
  exactly once; if any hunk fails, nothing is written);
* ``mode="read"``: return the full record text plus its character count
  (the self-recovery path the prompt truncation marker points at).

Size guard on ``read``
----------------------

The tool-result cap convention in this codebase is ``max_output``
(``read_file`` caps at ``max_output`` bytes by default; ``run_command``
no longer caps its own output — the tool-policy chain owns that cut).
``read`` mode follows
the same convention: ``max_read_size`` caps the tool's TOTAL rendered
output — the header line, the window, AND the resume pointer together
never exceed it. The window is sized by subtracting the overhead the
tool itself inserts; when it ends mid-section it snaps back to a
``## `` heading boundary so no section is sliced, and the resume
pointer names the omitted tail and how to fetch it (``mode="read"``
with ``offset``). ``offset`` pages through the record, so a very large
record is never truncated silently and never blows the tool-result
cap. When ``max_read_size`` is too small to carry the overhead, the
output is the bare resume pointer (no header, no window), keeping
paging alive. A ``None`` ``max_read_size`` disables the cap: the full
record is returned, uncapped (the "disabled" semantics the
``toolPolicy.progressRead.chars`` field documents).

Pure module: the tool function takes ``read``/``write`` callables
(``read() -> str``, ``write(text) -> None``) and the engine wires them
to the :class:`~ralphman.loop.progress_store.ProgressStore`. The tool module
never imports the store or touches SQLite itself.

Registry isolation
------------------

The spec is registered in the v2 loop registry
(:mod:`tools.feature_board.loop_registry_v2`) only — NOT in
``tools/loop_registry.py::TOOLS``, which the v1 loop reads. The
dispatch branch in ``tools/core.py`` is additive and shared, but a tool
whose spec is not in a registry's ``TOOLS`` list is reported as unknown
there, so v1's view of the tools never changes.

"""

from __future__ import annotations

from tools.file_tools.edit_file import DEFAULT_MAX_HUNKS
from tools.file_tools.write_file import DEFAULT_MAX_WRITE_SIZE

TOOL_NAME = "progress_update"

TOOL_SPEC = {
    "type": "function",
    "short_description": "record iteration progress against the "
                         "current goal",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Update the loop's progress record (stored in the goal "
            "database, not a file). mode 'append' (default) adds "
            "'content' as a new section; mode 'replace' rewrites the "
            "record — either wholesale with 'content', or by applying "
            "exact-match {find, replace} hunks in 'edits' (each find "
            "must match exactly once; if any hunk fails, nothing is "
            "written); mode 'read' returns the full record text plus "
            "its character count (use it to fetch the record the "
            "prompt truncated, then condense it with mode 'replace')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["append", "replace", "read"],
                    "description": (
                        "'append' (default), 'replace', or 'read' "
                        "(fetch the full record)."
                    ),
                },
                "offset": {
                    "type": "integer",
                    "description": (
                        "Character offset for 'read' mode (paging); "
                        "defaults to 0."
                    ),
                    "minimum": 0,
                },
                "content": {
                    "type": "string",
                    "description": (
                        "Text to append (append mode), or the full new "
                        "text (replace mode without hunks)."
                    ),
                },
                "edits": {
                    "type": "array",
                    "description": (
                        "Exact-match {find, replace} hunks for replace "
                        "mode; each find must match exactly once."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "find": {"type": "string"},
                            "replace": {"type": "string"},
                        },
                        "required": ["find", "replace"],
                        "additionalProperties": False,
                    },
                    "minItems": 1,
                },
            },
            "additionalProperties": False,
        },
    },
}


#: Default character cap for ``read`` mode output, for callers that
#: pass no budget at all. In production the feed side always resolves
#: one (``toolPolicy.progressRead.chars``, falling back to the
#: cross-tool result ceiling — see
#: ``tools/core/tool_policy.py::resolve_effective_progress_read``) and
#: passes it here; the chain's ceiling carries the SAME number as the
#: tool's override, so a within-budget result passes through untouched.
DEFAULT_MAX_READ_SIZE = 8000

#: Offsets below this never name the offset position in the header
#: (a sub-20 position is noise; the header stays plain).
_MIN_POSITIONED_OFFSET = 20


def progress_update(
    arguments: dict,
    read,
    write,
    max_write_size: int = DEFAULT_MAX_WRITE_SIZE,
    max_hunks: int = DEFAULT_MAX_HUNKS,
    max_read_size: int | None = DEFAULT_MAX_READ_SIZE,
) -> str:
    """Apply one ``progress_update`` call; return a model-visible string.

    ``read`` is a zero-argument callable returning the current record
    text; ``write`` takes the new full text. ``max_write_size`` caps the
    content of a single call in bytes (``maxWriteSize``-style);
    ``max_hunks`` caps the number of hunks (``maxEditHunks``-style);
    ``max_read_size`` caps the TOTAL characters ``read`` mode renders
    per call — header, window, and resume pointer together stay at or
    under it (larger records are paged via ``offset``). ``None``
    disables the cap: the full record is returned uncapped.
    """
    mode = arguments.get("mode") or "append"
    if mode not in ("append", "replace", "read"):
        return f"error: mode must be 'append', 'replace' or 'read', got {mode!r}"
    if max_write_size < 1:
        return "error: max_write_size must be at least 1"
    if max_hunks < 1:
        return "error: max_hunks must be at least 1"
    if max_read_size is not None and max_read_size < 1:
        return "error: max_read_size must be at least 1"

    if mode == "read":
        return _read_mode(arguments, read, max_read_size)

    content = arguments.get("content")
    if content is not None and not isinstance(content, str):
        return "error: content must be a string"
    content = content or ""

    edits = arguments.get("edits")
    if edits is not None and (not isinstance(edits, list) or not edits):
        return ("error: edits must be a non-empty list of "
                "{find, replace} objects")

    if mode == "append":
        if not content.strip():
            return "error: append mode requires non-empty content"
        data = content.encode("utf-8")
        if len(data) > max_write_size:
            return (
                f"error: content is {len(data)} bytes, which exceeds "
                f"max_write_size ({max_write_size} bytes); split the "
                f"update into smaller calls"
            )
        current = read()
        body = current.rstrip()
        if body:
            body += "\n\n"
        new_text = body + content.strip() + "\n"
        write(new_text)
        return f"progress appended ({len(content)} characters)"

    # mode == "replace"
    if edits is not None:
        if len(edits) > max_hunks:
            return (
                f"error: {len(edits)} hunks exceeds max_hunks "
                f"({max_hunks}); split the edit into smaller calls"
            )
        text = read()
        for index, edit in enumerate(edits):
            if not isinstance(edit, dict):
                return f"error: edit {index} is not an object"
            find = edit.get("find")
            replace = edit.get("replace")
            if not isinstance(find, str) or not isinstance(replace, str):
                return (
                    f"error: edit {index} must have string 'find' and "
                    f"'replace' fields"
                )
            count = text.count(find)
            if count == 0:
                return (
                    f"error: edit {index} find text not found in the "
                    f"progress record:\n{find!r}"
                )
            if count > 1:
                return (
                    f"error: edit {index} find text matches {count} times "
                    f"in the progress record (must be unique):\n{find!r}"
                )
            text = text.replace(find, replace, 1)
        write(text)
        return f"progress replaced ({len(edits)} edit(s) applied)"

    if not content.strip():
        return ("error: replace mode requires 'content' (full new text) "
                "or 'edits' (exact-match hunks)")
    data = content.encode("utf-8")
    if len(data) > max_write_size:
        return (
            f"error: content is {len(data)} bytes, which exceeds "
            f"max_write_size ({max_write_size} bytes); split the "
            f"update into smaller calls"
        )
    write(content)
    return f"progress replaced ({len(content)} characters)"


def _pointer_template(total: int) -> str:
    """The resume pointer's fixed template: shortest stable shape.

    Every number is rendered at its upper-bound digit count, so the
    template's length never changes as the real end shrinks — the
    tiny-limit path measures it once and the paging walk's offset can
    only advance within the limit.
    """
    width = len(str(total - 1))
    return (f"... [{total - 1} characters omitted — continue with mode "
            f"\"read\" and offset={total - 1:<{width}} to fetch the "
            f"rest.] ...")


def _read_mode(arguments: dict, read, max_read_size: int | None) -> str:
    """``read`` mode: the record text plus its character count.

    ``max_read_size`` caps the TOTAL rendered output — header, window,
    and resume pointer together stay at or under it (the window is
    sized by subtracting the overhead; see the module docstring).
    ``None`` disables the cap: the full record is returned with the
    header only. ``offset`` pages through the record; the header names
    the position when ``offset`` is meaningfully non-zero (at
    ``offset=0`` the window starts at the record head, so the position
    adds nothing).
    """
    offset = arguments.get("offset", 0)
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return "error: offset must be a non-negative integer"
    text = read()
    total = len(text)
    if offset >= total:
        return (f"progress record: {total} characters total; "
                f"offset {offset} is past the end — nothing to read")

    def header() -> str:
        out = f"progress record: {total} characters total"
        if offset >= _MIN_POSITIONED_OFFSET:
            out += f" (showing characters {offset}-PLACEHOLDER)"
        return out

    if max_read_size is None:
        # Cap disabled: the full record, no resume pointer.
        return f"{header()}\n\n{text[offset:]}"

    separator = "\n\n"

    # The whole record fits under the limit INCLUDING the header (the
    # tool's own text counts against the cap): no resume pointer.
    fits_whole = (offset == 0
                  and max_read_size >= len(header()) + len(separator)
                  + total)
    if fits_whole:
        return f"{header()}{separator}{text}"

    def pointer(end: int) -> str:
        return (f"... [{total - end} characters omitted — continue with "
                f"mode \"read\" and offset={end} "
                f"to fetch the rest.] ...")

    def shown_header(end: int) -> str:
        return header().replace("PLACEHOLDER", str(end))

    # The overhead is measured at the WORST-CASE shapes so it is a
    # true bound for every render: the header carries the positioned
    # suffix (longest) with its end at the upper bound, and the
    # pointer with both of its numbers at their upper-bound digit
    # counts — the omitted count shrinks by a digit exactly when the
    # end drops a digit below the upper bound (end 99 -> 10), and the
    # end's own digits never grow past ``len(str(total - 1))``. The
    # rendered pointer uses natural digit counts, so the real render
    # is never wider than the measured overhead.
    end_width = len(str(total - 1))
    pointer_upper = (f"... [{total - 1} characters omitted — continue "
                     f"with mode \"read\" and "
                     f"offset={total - 1:<{end_width}} "
                     f"to fetch the rest.] ...")
    overhead = (len(shown_header(total - 1)) + 2 * len(separator)
                + len(pointer_upper))
    budget = max_read_size - overhead
    if budget < 1:
        # No window fits under the limit: emit a bare pointer (no
        # header, no record text) in progressively shorter shapes,
        # each still carrying an ``offset=`` marker so paging keeps
        # advancing and terminates. The shortest shape is
        # ``... offset=N ...``; even that may exceed the limit only
        # for pathological budgets, where the fixed template is
        # hard-cut — the one sanctioned cut of the tool's own text.
        def tiny_width(end: int, w: int) -> str:
            return f"... offset={end:<{w}} ..."

        def short_width(end: int, w: int) -> str:
            ow = len(str(total))
            return (f"... [{total - end:<{ow}} omitted — "
                    f"read offset={end:<{w}} ...")

        template = _pointer_template(total)
        terminal = "... end of record ..."
        for shape in (tiny_width, short_width):
            if len(shape(0, end_width)) <= max_read_size:
                end = offset
                while end + 1 < total \
                        and len(shape(min(end + 1, total), end_width)) \
                        <= max_read_size:
                    end += 1
                # Termination: once the offset cannot advance (or has
                # reached the end) emit the terminal note — no
                # continuation marker, the walk stops here.
                if end <= offset or end >= total:
                    if len(terminal) <= max_read_size:
                        return terminal
                return shape(min(end, total), end_width)
        # Even the shortest shape exceeds the limit: hard cut.
        return template[:max_read_size]

    end = min(offset + budget, total)
    # Section the window: when it ends mid-section, snap back to the
    # nearest preceding ``## `` heading so no heading is sliced. The
    # heading must leave a non-empty window (never snap to zero); a
    # record with no ``## `` seam inside the budget keeps the raw end.
    if end < total:
        heading = text.rfind("\n## ", offset, end)
        if heading != -1 and heading + 1 > offset:
            end = heading + 1
    chunk = text[offset:end]
    if end < total:
        return (f"{shown_header(end)}{separator}{chunk}{separator}"
                f"{pointer(end)}")
    return f"{shown_header(end)}{separator}{chunk}"





