"""Shared newline helpers for the language plugins' structural
transforms.

The wrap transforms splice newly built text into the source bytes, so
they must respect the file's own line endings: building the inserted
text with a hard-coded ``\\n`` on a CRLF file leaves a stray CR at the
splice boundary and shifts the wrapped region by a line.

Every plugin's transforms must therefore:

* detect the file's line ending once, via ``line_ending``,
* build inserted text with ``eol_join`` / ``eol_line`` (which use it),
  never a literal ``\\n``,
* consume a whole terminator after a replaced region with
  ``consume_eol`` (consuming only ``\\n`` would leave the ``\\r`` of a
  CRLF terminator behind).

A file counts as CRLF when the first line ending found is ``\\r\\n``;
files with no line endings default to ``\\n``.
"""

LF = b"\n"
CRLF = b"\r\n"

#: Line ending used when a source has no line endings at all.
DEFAULT_EOL = LF


def line_ending(source: bytes) -> bytes:
    """Return the line ending the source uses.

    CRLF when the first line ending found is ``\\r\\n``, otherwise LF
    (including sources with no line endings).
    """
    lf = source.find(LF)
    if lf == -1:
        return DEFAULT_EOL
    cr = source.rfind(b"\r", 0, lf)
    if cr != -1 and lf - cr == 1:
        return CRLF
    return LF


def eol_join(lines: list, eol: bytes = LF) -> str:
    """Join text lines with the file's line ending (no trailing one)."""
    return eol.decode("ascii").join(lines)


def consume_eol(source: bytes, pos: int) -> int:
    """Return the offset just past the line terminator at ``pos``.

    If a ``\\r\\n`` or ``\\n`` starts at ``pos``, return the offset after
    it; otherwise return ``pos`` unchanged. Tree-sitter end points sit
    at the last character of a node (the terminator is excluded), so
    a replaced region must consume the whole terminator or the next
    splice leaves a stray CR behind on CRLF files.
    """
    if source[pos:pos + 2] == CRLF:
        return pos + 2
    if source[pos:pos + 1] == LF:
        return pos + 1
    return pos
