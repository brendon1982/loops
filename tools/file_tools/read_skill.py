"""The `read_skill` tool: read a skill's SKILL.md by name (level 2).

Skills are folders holding ``SKILL.md`` (YAML frontmatter +
instructions). Level 1 is the always-in-context listing injected
``shared.skills.build_skill_listing``; this tool is level 2 — the
model reads the full body on demand, by NAME only. Resolution
((``skillsDir`` folder first, then built-ins) lives entirely in
:mod:`shared.skills`; this module is the pure tool function and spec.

Name validation rejects path traversal (absolute paths, ``..``,
drive letters, separators) — a skill name is a single folder name,
never a path (the ``shared.prompt_files`` discipline, enforced by
:func:`shared.skills.is_safe_skill_name`).

The result header (shared with the loop/subagent seams via
:func:`shared.skills.read_skill_header`) names the skill's absolute
directory, so bundled resources beside the markdown are reachable.

Registry isolation
------------------

The spec is registered in the chat registry (:mod:`tools.chat_support.chat_registry`)
and the v2 loop registry (:mod:`tools.feature_board.loop_registry_v2`). Each host
wires the tool with its own consumer's enable map (``chat`` for chats,
``loop`` for loop iterations) and the run's workspace root.
"""

from __future__ import annotations

from ralphman.shared.skills import (DEFAULT_MAX_SKILL_CHARS,
                                    read_skill_header, read_skill_text)

TOOL_NAME = "read_skill"

TOOL_SPEC = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Read the full instructions of a skill by name. The "
            "available skills (name + description) are listed in the "
            "system message; call this before applying a skill whose "
            "instructions you need. Pass the skill's name only — not "
            "a path."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": (
                        "The skill's name, exactly as listed "
                        "(a single folder name, never a path)."
                    ),
                },
            },
            "required": ["name"],
        },
    },
}


def read_skill_tool(arguments: dict, workspace=None, settings: dict = None,
                    max_chars: int = DEFAULT_MAX_SKILL_CHARS,
                    consumer: str = "chat") -> str:
    """Resolve ``name`` from ``arguments`` and return its SKILL.md text.

    ``workspace`` is the turn's effective workspace root (the chat's
    scope when set; the loop run's workspace when the loop calls it);
    ``settings`` carries the optional ``skills`` enable-flag seam;
    ``consumer`` selects the per-consumer enable map (``"chat"`` by
    default; loop hosts pass ``"loop"``). Returns the skill body
    prefixed with a short header naming the origin, the name, and the
    skill's absolute directory (``read_skill_header``), or an
    ``error:`` string — an invalid name, a disabled skill, or one that
    does not resolve. Never raises: a tool failure is a result, not an
    exception.
    """
    name = str(arguments.get("name") or "").strip()
    try:
        content, origin, directory = read_skill_text(name, workspace,
                                          settings=settings,
                                          max_chars=max_chars,
                                          consumer=consumer)
    except ValueError as exc:
        return "error: %s" % exc
    return read_skill_header(origin, name, directory) + content
