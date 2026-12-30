"""Prompt-file injection helper (shared by the v2 loop and the chat).

Reads "prompt files" (workspace-relative paths such as ``AGENTS.md``)
from a workspace and returns them as injectable ``(header, content)``
sections. Wiring into the loop's system prompt and the chat engine is
handled elsewhere; this module provides the backend helper (reading)
plus the shared presentation helper :func:`wrap_guidance_file` that
every builder uses to render one file inside an XML-style tag.

The truncation pattern mirrors ``read_text()`` in
``ralphman/loop/context.py``: read one character past the cap, and when
the file is longer, cut at the cap and append a truncation marker.
"""

from __future__ import annotations

import os
import re

#: Marker appended when a file's content exceeds the per-file cap.
TRUNCATION_MARKER = "\n\n... [truncated]"


def _is_safe_relative(path) -> bool:
    """Return True when ``path`` is a safe workspace-relative path.

    Rejects absolute paths (POSIX and Windows), drive-letter paths, and
    any path containing a ``..`` component.
    """
    if not isinstance(path, str) or not path.strip():
        return False
    if os.path.isabs(path):
        return False
    # Windows drive-letter / UNC forms that ``os.path.isabs`` may miss
    # on a different host OS.
    if len(path) >= 2 and path[1] == ":":
        return False
    if path.startswith("\\\\") or path.startswith("//"):
        return False
    parts = path.replace("\\", "/").split("/")
    return ".." not in parts


def wrap_guidance_file(header, content) -> str:
    """Render one guidance file inside its XML-style tag.

    The tag name is derived from the file path with every non-
    alphanumeric character replaced by ``_`` (``AGENTS.md`` ->
    ``AGENTS_md``), so it is always a valid tag name; a path starting
    with a digit gets an ``f_`` prefix. The original path is kept
    verbatim in the ``name="..."`` attribute, with ``"`` and ``<``
    escaped so a path cannot break out of the tag.

    The file's content passes through verbatim (stripped) between the
    tags, so markdown inside the file — including its own headings —
    cannot be confused with the prompt's structure.
    """
    tag = re.sub(r"[^0-9A-Za-z]", "_", str(header))
    if tag[:1].isdigit():
        tag = "f_" + tag
    safe_name = str(header).replace('"', "&quot;").replace("<", "&lt;")
    return '<%s name="%s">\n%s\n</%s>' % (
        tag, safe_name, str(content).strip(), tag)


def guidance_sections(workspace, prompt_files, per_file_cap=8000):
    """Return ``[(header, content), ...]`` for existing, readable files.

    * ``header`` is the file name as given in ``prompt_files``
      (e.g. ``"AGENTS.md"``).
    * Missing or unreadable files are skipped silently.
    * Absolute paths and any path containing a ``..`` component are
      rejected (skipped silently, like missing files).
    * Each file's content is capped at ``per_file_cap`` characters;
      when cut, ``TRUNCATION_MARKER`` is appended.
    * The order of ``prompt_files`` is preserved.
    """
    sections = []
    for rel_path in prompt_files or []:
        if not _is_safe_relative(rel_path):
            continue
        full_path = os.path.join(str(workspace), rel_path)
        try:
            with open(full_path, encoding="utf-8",
                      errors="replace") as handle:
                text = handle.read(per_file_cap + 1)
        except (OSError, ValueError):
            continue
        if len(text) > per_file_cap:
            text = text[:per_file_cap] + TRUNCATION_MARKER
        sections.append((rel_path, text))
    return sections
