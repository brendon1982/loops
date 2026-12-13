"""The `progress_update` tool: update the loop's progress record.

The v2 loop keeps its progress record in the card's goal database
(``ralphman/loop/progress_store.py``), not in a ``PROGRESS.md`` file. This tool
is the model's write path to that record:

* ``mode="append"`` (default): append ``content`` as a new section
  (blank-line-joined, mirroring the old file-append semantics);
* ``mode="replace"``: rewrite the record — either wholesale with
  ``content``, or by applying exact-match ``{find, replace}`` hunks
  (mirroring :mod:`tools.edit_file` discipline: each ``find`` must match
  exactly once; if any hunk fails, nothing is written);
* ``mode="read"``: return the full record text plus its character count
  (the self-recovery path the prompt truncation marker points at).

Size guard on ``read``
----------------------

The tool-result cap convention in this codebase is ``max_output``
(``run_command`` head+tail-caps its output at ``max_output`` bytes;
``read_file`` caps at ``max_output`` by default). ``read`` mode follows
the same convention: when the record exceeds ``max_read_size``
characters, it is returned **sectioned** — the first ``max_read_size``
characters, snapped back to a ``## `` heading boundary so no section is
sliced, with a marker naming the omitted tail and how to fetch it
(``mode="read"`` with ``offset``). ``offset`` pages through the record
in ``max_read_size``-character windows, so a very large record is never
truncated silently and never blows the tool-result cap.

Pure module: the tool function takes ``read``/``write`` callables
(``read() -> str``, ``write(text) -> None``) and the engine wires them
to the :class:`~ralphman.loop.progress_store.ProgressStore`. The tool module
never imports the store or touches SQLite itself.

Registry isolation
------------------

The spec is registered in the v2 loop registry
(:mod:`tools.loop_registry_v2`) only — NOT in
``tools/loop_registry.py::TOOLS``, which the v1 loop reads. The
dispatch branch in ``tools/core.py`` is additive and shared, but a tool
whose spec is not in a registry's ``TOOLS`` list is reported as unknown
there, so v1's view of the tools never changes.

Duplicate detection
-------------------

``tools/intent.py::operation_key`` hashes non-``run_command`` tools by
exact arguments, so an identical repeated ``progress_update`` would trip
the duplicate ladder. This tool is deliberately EXEMPT from the ladder:
``operation_key`` returns ``None`` for ``progress_update``, and the
engine skips duplicate bookkeeping for ``None`` keys. Rationale: the
progress record is expected to be updated once per iteration with
similar (sometimes identical) content — e.g. a stuck iteration that
appends the same "no progress" section twice is not a duplicate loop,
it is the loop working as designed. Keying by mode alone would be
worse: it would collapse every append into one intent and fire the
ladder on legitimate per-iteration updates.
"""

from __future__ import annotations

from tools.edit_file import DEFAULT_MAX_HUNKS
from tools.write_file import DEFAULT_MAX_WRITE_SIZE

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


#: Default character cap for ``read`` mode output (the tool-result cap
#: convention: ``max_output``-style, see the module docstring).
DEFAULT_MAX_READ_SIZE = 8000


def progress_update(
    arguments: dict,
    read,
    write,
    max_write_size: int = DEFAULT_MAX_WRITE_SIZE,
    max_hunks: int = DEFAULT_MAX_HUNKS,
    max_read_size: int = DEFAULT_MAX_READ_SIZE,
) -> str:
    """Apply one ``progress_update`` call; return a model-visible string.

    ``read`` is a zero-argument callable returning the current record
    text; ``write`` takes the new full text. ``max_write_size`` caps the
    content of a single call in bytes (``maxWriteSize``-style);
    ``max_hunks`` caps the number of hunks (``maxEditHunks``-style);
    ``max_read_size`` caps the characters ``read`` mode returns per call
    (``max_output``-style; larger records are paged via ``offset``).
    """
    mode = arguments.get("mode") or "append"
    if mode not in ("append", "replace", "read"):
        return f"error: mode must be 'append', 'replace' or 'read', got {mode!r}"
    if max_write_size < 1:
        return "error: max_write_size must be at least 1"
    if max_hunks < 1:
        return "error: max_hunks must be at least 1"
    if max_read_size < 1:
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


def _read_mode(arguments: dict, read, max_read_size: int) -> str:
    """``read`` mode: the record text plus its character count.

    The record is returned in ``max_read_size``-character windows
    (sectioned at ``## `` heading boundaries when a window ends
    mid-section); ``offset`` pages through the record. The header always
    names the full character count so the model knows the total size.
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
    end = min(offset + max_read_size, total)
    # Section the window: when it ends mid-section, snap back to the
    # nearest preceding ``## `` heading so no heading is sliced.
    if end < total:
        heading = text.rfind("\n## ", offset, end)
        if heading != -1 and heading + 1 > offset:
            end = heading + 1
    chunk = text[offset:end]
    header = f"progress record: {total} characters total"
    if offset:
        header += f" (showing characters {offset}-{end})"
    if end < total:
        return (
            f"{header}\n\n{chunk}\n\n... [{total - end} characters "
            f"omitted — continue with mode \"read\" and "
            f"offset={end} to fetch the rest.] ..."
        )
    return f"{header}\n\n{chunk}"
