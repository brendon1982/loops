#!/usr/bin/env python3
"""The section composer's render contract: tag-wrapped sections.

:meth:`PromptComposer.render` wraps every section's text in
``<name>`` / ``</name>`` tags and joins the wrapped sections with the
joiner (blank line by default), while :meth:`sections` keeps exposing
the raw (untagged) text. These tests pin that pairing, the empty-text
skip, and a custom joiner.

Run with:  python -m unittest shared.tests.test_prompt_composer -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from shared import network_guard  # noqa: E402


def setUpModule():
    """Install the per-module network guard."""
    network_guard.setUpModule()


def tearDownModule():
    """Uninstall the per-module network guard."""
    network_guard.tearDownModule()

from shared.prompt_composer import (  # noqa: E402
    PromptComposer,
    wrap_section,
)


class WrapSectionTest(unittest.TestCase):
    def test_tags_surround_the_text_verbatim(self):
        text = "# Conventions\n\nKeep it short.\n"
        self.assertEqual(wrap_section("project_guidance", text),
                         "<project_guidance>\n%s\n</project_guidance>"
                         % text)


class RenderWrappingTest(unittest.TestCase):
    def _composer(self, joiner="\n\n"):
        composer = PromptComposer(joiner=joiner)
        composer.append("base", "BASE TEXT", provenance="p", condition="c")
        composer.append("project_guidance", "# Conventions\nRule one.",
                        provenance="AGENTS.md", condition="when present")
        return composer

    def test_every_section_renders_inside_its_tags(self):
        rendered = self._composer().render()
        self.assertEqual(
            rendered,
            "<base>\nBASE TEXT\n</base>\n\n"
            "<project_guidance>\n# Conventions\nRule one.\n"
            "</project_guidance>")

    def test_render_matches_the_wrapped_sections_recipe(self):
        composer = self._composer()
        sections = composer.sections()
        self.assertEqual(
            "\n\n".join(wrap_section(section.name, section.text)
                        for section in sections),
            composer.render())

    def test_section_text_stays_untagged_in_the_recipe(self):
        by_name = {section.name: section
                   for section in self._composer().sections()}
        self.assertEqual(by_name["base"].text, "BASE TEXT")
        self.assertNotIn("<base>", by_name["base"].text)

    def test_custom_joiner_separates_the_wrapped_sections(self):
        rendered = self._composer(joiner="\n").render()
        self.assertEqual(
            rendered,
            "<base>\nBASE TEXT\n</base>\n"
            "<project_guidance>\n# Conventions\nRule one.\n"
            "</project_guidance>")

    def test_empty_and_none_text_sections_are_skipped(self):
        composer = PromptComposer()
        composer.append("workspace_note", None)
        composer.append("skills_listing", "")
        composer.append("base", "BASE TEXT")
        self.assertEqual([section.name for section in composer.sections()],
                         ["base"])
        self.assertEqual(composer.render(),
                         "<base>\nBASE TEXT\n</base>")

    def test_no_sections_renders_empty(self):
        self.assertEqual(PromptComposer().render(), "")


if __name__ == "__main__":
    unittest.main()
