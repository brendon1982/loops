"""Drift guard and unit tests for ``tools/support/tool_icons.py``.

The point of deriving the key set from the registries is that adding a
tool without an icon fails here loudly: every name the registries
expose must be either deliberately mapped in ``TOOL_ICONS`` or
deliberately covered by ``DEFAULT_ICONS``.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from tools.support.tool_icons import (
    DEFAULT_ICON,
    DEFAULT_ICONS,
    TOOL_ICONS,
    icon_for,
    registered_tool_names,
    tool_icon_catalog,
)


class RegistryDriftGuardTests(unittest.TestCase):
    """Every registered tool is deliberately mapped or deliberately
    defaulted — no name may fall through by accident."""

    def test_every_registered_tool_has_a_deliberate_icon(self):
        names = registered_tool_names()
        self.assertTrue(names, "registries expose no tool names")
        unmapped = sorted(
            name for name in names
            if name not in TOOL_ICONS and not any(
                name.startswith(prefix) for prefix in DEFAULT_ICONS
                if prefix != ""))
        self.assertEqual(
            unmapped, [],
            "registered tool(s) have neither a deliberate icon nor a "
            "deliberate prefix default; add them to TOOL_ICONS: %s"
            % unmapped)

    def test_registered_names_cover_both_registries(self):
        # The key set is the union of the chat and v2-loop registries
        # at the full capability superset: registry-only tools from
        # either side must appear.
        names = registered_tool_names()
        for name in ("goal_create", "subagent", "chat_rename",
                     "set_workspace_scope"):
            self.assertIn(name, names)
        for name in ("progress_update", "read_image", "read_skill"):
            self.assertIn(name, names)

    def test_icon_map_has_no_stale_entries(self):
        # A TOOL_ICONS entry for a name no registry exposes is dead
        # weight: the catalog is keyed by the registry, so the entry
        # would never ship.
        stale = sorted(set(TOOL_ICONS) - registered_tool_names())
        self.assertEqual(stale, [], "stale icon entries: %s" % stale)


class IconLookupTests(unittest.TestCase):
    """``icon_for`` resolution: own entry first, prefix fallback next,
    wrench catch-all last."""

    def test_mapped_tool_returns_its_own_icon(self):
        self.assertEqual(icon_for("run_command"), "\U0001f4bb")
        self.assertNotEqual(icon_for("run_command"), DEFAULT_ICON)

    def test_prefix_default_applies_to_unmapped_prefix(self):
        # A name covered only by a prefix entry resolves to that
        # entry's icon, not the wrench.
        DEFAULT_ICONS["zzz_"] = "\u2b50"
        try:
            self.assertEqual(icon_for("zzz_experiment"), "\u2b50")
        finally:
            del DEFAULT_ICONS["zzz_"]

    def test_unknown_name_falls_back_to_wrench(self):
        self.assertEqual(icon_for("tool_that_does_not_exist"), DEFAULT_ICON)
        self.assertEqual(DEFAULT_ICON, "\U0001f527")

    def test_longest_matching_prefix_wins(self):
        DEFAULT_ICONS["aa_"] = "\U0001f34e"
        DEFAULT_ICONS["aa_bb_"] = "\U0001f352"
        try:
            self.assertEqual(icon_for("aa_bb_thing"), "\U0001f352")
            self.assertEqual(icon_for("aa_cc_thing"), "\U0001f34e")
        finally:
            del DEFAULT_ICONS["aa_"]
            del DEFAULT_ICONS["aa_bb_"]


class CatalogTests(unittest.TestCase):
    """``tool_icon_catalog`` is the endpoint payload: complete, sorted,
    registry-keyed."""

    def test_catalog_covers_every_registered_name(self):
        catalog = tool_icon_catalog()
        self.assertEqual(set(catalog), registered_tool_names())

    def test_catalog_entries_are_non_empty_strings(self):
        for name, icon in tool_icon_catalog().items():
            self.assertIsInstance(icon, str, name)
            self.assertTrue(icon, name)


if __name__ == "__main__":
    unittest.main()
