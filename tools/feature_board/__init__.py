"""The board tool surface: goal tools, feature tools, board tools.

One family package for the tools the board registries expose — the
card-scoped ``goal_*`` tools, the ``feature_*`` tools, the board-wide
query/search/history tools, the loop registry (``loop_registry_v2``),
and the shared support layer they route through:

- ``goal_tools.py`` — the ``goal_*`` implementations (list/read/create/
  update/delete/move/stop) and their ``TOOL_SPEC`` aliases.
- ``goal_specs.py`` — the goal tool specs shared by the registries.
- ``goal_support.py`` — shared goal plumbing (store access, lookups).
- ``goal_tools_helpers.py`` — helpers for the goal tools.
- ``goal_comment.py`` — ``goal_comment``.
- ``goal_link.py`` — ``goal_link``.
- ``goal_stop_support.py`` — stop-hazard checks shared by the stop tools.
- ``goal_tag.py`` — ``goal_tag``.
- ``goal_watch.py`` — ``goal_watch``.
- ``feature_tools.py`` — the ``feature_*`` implementations.
- ``feature_link.py`` — ``feature_link``.
- ``feature_stop_support.py`` — feature-side stop-hazard support.
- ``feature_watch.py`` — ``feature_watch``.
- ``board_query.py`` — ``board_query``.
- ``board_search.py`` — ``board_search``.
- ``board_support.py`` — shared board plumbing (store access, path
  resolution) used by the dispatch core and this family.
- ``loop_registry_v2.py`` — builds the Ralph loop's ``TOOLS`` list.
- ``watch_support.py`` — shared watch plumbing (goal/feature watch).
- ``progress_update.py`` — the ``progress_update`` tool.
- ``scheduler_slot.py`` — the canonical in-server scheduler resolver.

``tools/board_insight/`` holds the read-only board-insight tools
(``board_history``, ``board_stats``, ``goal_events``); this package
holds the write surface and its registries.
"""
