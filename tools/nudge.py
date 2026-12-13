"""The tool-precedence nudge: a prompt block generated from a registry's
actual tool specs.

The block is appended to every system prompt at build time (the loops,
the review/consolidation agent, the chat) so the model always sees an
accurate, registry-driven list of the tools it really has — stale stored
prompt text cannot hide it, and the list never drifts from what the
registry offers.

The generator is pure data: it takes the registry's tool specs (callers
read their own registry) and never imports a registry itself, so there
are no circular-import constraints. Names and one-line capability
descriptions come from the specs themselves (``short_description``);
section membership comes from each spec's ``nudge_section`` key, with
the legacy name tuples as fallback for specs that do not declare it.
A spec without a ``short_description`` still renders (with a generic
line), and tools the registry does not contain are never mentioned.
"""

from __future__ import annotations

#: Fallback section membership for specs that do not declare a
#: ``nudge_section`` key: the code tools, in listing order. Membership
#: decides which specs land in section 1.
_CODE_TOOLS = (
    "code_outline",
    "code_symbol_at",
    "code_search_def",
    "code_search_node",
    "code_edit_node",
    "code_wrap_node",
)

#: Fallback section membership for specs that do not declare a
#: ``nudge_section`` key: the file tools, in listing order (section 2).
_FILE_TOOLS = (
    "read_file",
    "write_file",
    "edit_file",
    "search_file",
)


def _section_of(spec: dict) -> str | None:
    """Return the spec's nudge section (``"code"``/``"file"``) or None.

    The spec's own ``nudge_section`` key wins; specs without it fall
    back to the legacy name tuples. Tools outside both (run_command,
    progress_update, board tools, ...) return None and never render.
    """
    name = spec["function"]["name"]
    section = spec.get("nudge_section")
    if section in ("code", "file"):
        return section
    if name in _CODE_TOOLS:
        return "code"
    if name in _FILE_TOOLS:
        return "file"
    return None


def _tool_line(spec: dict) -> str:
    """Return the ``- <name>: <capability>`` line for one tool spec."""
    name = spec["function"]["name"]
    description = spec.get(
        "short_description", "run the %s tool" % name.replace("_", " "))
    return "- %s: %s" % (name, description)


def tool_precedence_nudge(specs: list[dict],
                          languages_text: str = "") -> str:
    """Return the tool-precedence block for the tools in ``specs``.

    ``specs`` is the list of tool specs present in the registry; names
    and one-line descriptions are read from the specs themselves.
    ``languages_text`` is the comma-joined language list (e.g. "Python,
    JavaScript, Go") from the language registry; when empty, the code
    tools section omits the language list.

    The block has three sections (code tools, file tools, run_command),
    each listing only the tools present in ``specs``. Sections with
    no tools are omitted. run_command is always section 3 when present.
    Returns an empty string when ``specs`` contains no code tools, no
    file tools, and no run_command.
    """
    specs = specs or []
    code = [spec for spec in specs if _section_of(spec) == "code"]
    files = [spec for spec in specs if _section_of(spec) == "file"]
    has_run = any(spec["function"]["name"] == "run_command"
                  for spec in specs)
    if not code and not files and not has_run:
        return ""

    sections = ["## Tool precedence\n\n"
                "Use the most efficient tool for the job:"]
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
        sections.extend(_tool_line(spec) for spec in code)

    if files:
        number += 1
        sections.append(
            "%d. File tools — the most efficient way to work with "
            "files:" % number)
        sections.extend(_tool_line(spec) for spec in files)
        if any(spec["function"]["name"] == "read_file" for spec in files):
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
        sections.append(
            "PROTOCOL — when you call run_command, the same assistant "
            "message that carries the tool call must also carry its "
            "rationale in that message's content field. Do not send the "
            "tool call alone, and do not send the rationale as a "
            "separate message before it.")
        sections.append(
            "Format the content as: "
            "'Doing: <what you are about to run and why>. Expecting: "
            "<the result>.'")
        sections.append(
            "A run_command tool call whose message content is empty or "
            "does not state the expected outcome is a protocol "
            "violation. If your previous run_command result did not "
            "match what you expected, do not call run_command again — "
            "re-read the last result first.")

    return "\n".join(sections)


__all__ = ["tool_precedence_nudge"]
