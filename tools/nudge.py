"""The tool-precedence nudge: a prompt block generated from a registry's
actual tool specs.

The block is appended to every system prompt at build time (the loops,
the review/consolidation agent, the chat) so the model always sees an
accurate, registry-driven list of the tools it really has — stale stored
prompt text cannot hide it, and the list never drifts from what the
registry offers.

The generator is pure data: it takes the tool names present in the
registry (callers read their own registry's specs) and never imports a
registry itself, so there are no circular-import constraints. Tool
names are never hardcoded here beyond the per-tool description table:
a name absent from the table still renders (with a generic line), and
names the registry does not contain are never mentioned.
"""

from __future__ import annotations

#: One-line capability descriptions keyed by tool name. Capability
#: framing only: each line describes what the tool does, never
#: references other tools by name.
TOOL_DESCRIPTIONS = {
    "code_outline": "structural map of a file (classes, functions, "
                    "methods with line ranges)",
    "code_symbol_at": "which definition contains a given line",
    "code_search_def": "find where a symbol is defined by exact name "
                     "(workspace-wide)",
    "code_search_node": "find code by shape (long functions, bare "
                      "excepts, TODOs)",
    "code_edit_node": "replace a whole function/class by its handle",
    "code_wrap_node": "wrap a function body in the language's "
                      "error-handling idiom or add a decorator",
    "read_file": "read a file, optionally by line range, with a byte cap",
    "write_file": "create or append to a file in one call",
    "edit_file": "apply exact-match find/replace hunks to a file",
    "search_file": "find a pattern in a file or directory, with context "
                   "lines",
    "run_command": "run one non-interactive shell command in the "
                   "workspace",
}

#: The code tools, in listing order. Membership decides which names
#: land in section 1; the descriptions come from ``TOOL_DESCRIPTIONS``.
_CODE_TOOLS = (
    "code_outline",
    "code_symbol_at",
    "code_search_def",
    "code_search_node",
    "code_edit_node",
    "code_wrap_node",
)

#: The file tools, in listing order (section 2).
_FILE_TOOLS = (
    "read_file",
    "write_file",
    "edit_file",
    "search_file",
)


def _tool_line(name: str) -> str:
    """Return the ``- <name>: <capability>`` line for one tool."""
    description = TOOL_DESCRIPTIONS.get(
        name, "run the %s tool" % name.replace("_", " "))
    return "- %s: %s" % (name, description)


def tool_precedence_nudge(tool_names: list[str],
                          languages_text: str = "") -> str:
    """Return the tool-precedence block for the tools in ``tool_names``.

    ``tool_names`` is the list of tool names present in the registry.
    ``languages_text`` is the comma-joined language list (e.g. "Python,
    JavaScript, Go") from the language registry; when empty, the code
    tools section omits the language list.

    The block has three sections (code tools, file tools, run_command),
    each listing only the tools present in ``tool_names``. Sections with
    no tools are omitted. run_command is always section 3 when present.
    Returns an empty string when ``tool_names`` contains no code tools,
    no file tools, and no run_command.
    """
    present = set(tool_names or [])
    code = [name for name in _CODE_TOOLS if name in present]
    files = [name for name in _FILE_TOOLS if name in present]
    has_run = "run_command" in present
    if not code and not files and not has_run:
        return ""

    sections = ["Tool precedence — use the most efficient tool for "
                "the job:"]
    number = 0

    if code:
        number += 1
        header = "%d. Code tools" % number
        if languages_text:
            header += " (Tree-sitter; supports %s)" % languages_text
        else:
            header += " (Tree-sitter)"
        header += " — the most efficient way to work with code:"
        sections.append(header)
        sections.extend(_tool_line(name) for name in code)

    if files:
        number += 1
        sections.append(
            "%d. File tools — the most efficient way to work with "
            "files:" % number)
        sections.extend(_tool_line(name) for name in files)
        if "read_file" in files:
            sections.append(
                "Read whole regions, not fragments: when you have read "
                "fragments of the same file or region more than once, "
                "read the whole region in one "
                "`read_file(path, start_line, end_line)` call instead "
                "of slicing it with repeated partial reads.")

    if has_run:
        number += 1
        sections.append(
            "%d. run_command — last resort for file work: use it only "
            "when the file and code tools cannot do the job. It remains "
            "the right tool for tests, git, builds, and other shell "
            "operations." % number)

    return "\n".join(sections)


__all__ = ["TOOL_DESCRIPTIONS", "tool_precedence_nudge"]