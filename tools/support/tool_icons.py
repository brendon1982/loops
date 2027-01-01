"""Per-tool icon registry: tool name -> emoji, for the client's tool
bubbles.

The key set is derived programmatically from the registries (the union
of ``tools/chat_support/chat_registry.py`` and ``tools/feature_board/loop_registry_v2.py``, each
at the full capability superset so capability-gated slots like
``read_image`` are covered) — the same pattern
``tools/support/browser_tools.py`` uses to derive its name frozenset — so the
map cannot drift from the tools that exist. ``tools/tests/test_tool_icons.py``
fails loudly when a registered tool is neither deliberately mapped here
nor listed in :data:`DEFAULT_ICONS`.

Values are emoji strings, not SVG: the shared tool-call summary renders
as plain text (the tool bubble's summary is a text node), so routing
the SVG icon system through it would change that element's documented
contract.

Default policy: a registered tool with no icon of its own is resolved
through :data:`DEFAULT_ICONS`, a per-name-prefix table whose fallback
entry is the generic wrench. The wrench is also the client-side
fallback for a tool name the registry has never seen, so an unmapped
tool still renders something meaningful instead of nothing.
"""

from __future__ import annotations

#: The generic fallback icon: the wrench the tool bubble rendered before
#: per-tool icons existed. Doubles as the client's fallback for an
#: unknown name and as the prefix-table catch-all (empty prefix).
DEFAULT_ICON = "\U0001f527"  # wrench

#: The fallback table, resolved by longest matching name prefix; the
#: empty prefix is the catch-all (every name reaching it gets the
#: wrench). A registered tool with no deliberate icon of its own is
#: covered here or by a prefix entry — the guard test requires one or
#: the other.
DEFAULT_ICONS = {
    "": DEFAULT_ICON,
}

#: The deliberate per-tool icons. Every registered tool that is not
#: listed here falls back through :data:`DEFAULT_ICONS`.
TOOL_ICONS = {
    # core
    "run_command": "\U0001f4bb",         # computer
    "read_file": "\U0001f4c4",           # page facing up
    "write_file": "\U0001f4dd",          # memo
    "edit_file": "\u270f\ufe0f",         # pencil
    "search_file": "\U0001f50e",         # left-pointing magnifier
    # code (Tree-sitter)
    "code_outline": "\U0001f5fa\ufe0f",  # frame with picture
    "code_symbol_at": "\U0001f3af",      # bullseye
    "code_search_def": "\U0001f4cd",     # round pushpin
    "code_search_node": "\U0001f9ec",    # yarning
    "code_edit_node": "\U0001f528",      # hammer
    "code_wrap_node": "\U0001f359",      # wrapped gift
    # goal / board tools
    "goal_list": "\U0001f4cb",           # clipboard
    "goal_read": "\U0001f4d6",           # open book
    "goal_create": "\u2795",             # heavy plus sign
    "goal_update": "\U0001f58a\ufe0f",   # lower-left paintbrush
    "goal_delete": "\U0001f5d1\ufe0f",   # wastebasket
    "goal_move": "\U0001f4e6",           # package
    "goal_stop": "\U0001f6d1",           # stop sign
    "goal_events": "\U0001f4dc",         # scroll
    "goal_tag": "\U0001f3f7\ufe0f",      # label
    "goal_link": "\U0001f517",           # link
    "goal_comment": "\U0001f4ac",        # speech balloon
    "goal_watch": "\U0001f441\ufe0f",    # eye
    # board-wide tools
    "board_history": "\U0001f552",       # mantelpiece clock
    "board_query": "\U0001f9fe",         # abacus
    "board_search": "\U0001f50d",        # magnifying glass tilted right
    "board_stats": "\U0001f4ca",         # bar chart
    # feature tools
    "feature_create": "\U0001f305",      # sunrise over mountains
    "feature_list": "\U0001f5c2\ufe0f",  # card index dividers
    "feature_read": "\U0001f4d4",        # notebook
    "feature_update": "\U0001f6e0\ufe0f",  # hammer and wrench
    "feature_delete": "\U0001f4a5",      # collision
    "feature_stop": "\U0001f6d1",        # stop sign
    "feature_link": "\U0001f517",        # link
    "feature_watch": "\U0001f441\ufe0f",  # eye
    # browser tools
    "browser_navigate": "\U0001f9ed",    # compass
    "browser_click": "\U0001f446\ufe0f",  # index pointing up
    "browser_click_at": "\U0001f3af",      # bullseye (aim at coordinates)
    "browser_drag": "\U0001f91a",          # backhand index pointing left
    "browser_scroll": "\u2b07\ufe0f",      # downwards arrow (wheel down)
    "browser_resize": "\u2194\ufe0f",         # left-right arrow (viewport size)
    "browser_type": "\u2328\ufe0f",      # keyboard
    "browser_press_key": "\U0001f53c",   # input latin letters
    "browser_evaluate": "\U0001f9ea",    # test tube
    "browser_screenshot": "\U0001f4f8",  # camera with flash
    "browser_status": "\U0001f4df",      # compass
    "browser_release": "\U0001f513",     # open lock
    # chat / loop session tools
    "chat_rename": "\U0001f3f7\ufe0f",   # label
    "set_workspace_scope": "\U0001f5c3\ufe0f",  # card file box
    "subagent": "\U0001f916",            # robot
    "subagent_transcript": "\U0001f4dc",  # scroll
    "progress_update": "\U0001f4c8",     # chart increasing
    "compact": "\U0001f40e",             # horse (compact the record)
    "read_skill": "\U0001f4da",          # books
    "read_image": "\U0001f5bc\ufe0f",    # framed picture
}


def registered_tool_names() -> set[str]:
    """Every tool name any registry exposes, derived from the specs.

    The union of the chat and v2-loop registries at the full capability
    superset (``tools_for`` with every capability on), so a
    capability-gated slot is part of the key set the moment it lands in
    a registry.
    """
    from ralphman.shared.provider_capabilities import ProviderCapabilities
    from tools.chat_support.chat_registry import tools_for as chat_tools_for
    from tools.feature_board.loop_registry_v2 import tools_for as loop_tools_for

    everything = ProviderCapabilities(tool_result_images=True)
    names = set()
    for tools_for in (chat_tools_for, loop_tools_for):
        for spec in tools_for(everything):
            names.add(spec["function"]["name"])
    return names


def icon_for(name: str) -> str:
    """The icon for ``name``: its own entry, else the prefix fallback.

    Unknown names (registered or not) resolve to the generic wrench via
    the empty-prefix catch-all, so every lookup returns a usable icon.
    """
    icon = TOOL_ICONS.get(name)
    if icon is not None:
        return icon
    best = ""
    for prefix in DEFAULT_ICONS:
        if name.startswith(prefix) and len(prefix) > len(best):
            best = prefix
    return DEFAULT_ICONS[best]


def tool_icon_catalog() -> dict[str, str]:
    """The ``/api/tool-icons`` payload: every registered name -> icon.

    Values go through :func:`icon_for`, so the catalog is always
    complete for the registry's key set. The client merges it over its
    own fallback for names the registry has never seen.
    """
    return {name: icon_for(name) for name in sorted(registered_tool_names())}


__all__ = [
    "DEFAULT_ICON",
    "DEFAULT_ICONS",
    "TOOL_ICONS",
    "icon_for",
    "registered_tool_names",
    "tool_icon_catalog",
]
