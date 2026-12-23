#!/usr/bin/env python3
"""The section-capturing prompt composer shared by the chat and loop
system-prompt builders.

Both builders assemble their system prompt from a sequence of named
sections with per-section conditions (compact notes, workspace note,
tool-precedence nudge, board/subagent notes, skills listing, guidance,
run-context block, ...). :class:`PromptComposer` accumulates those
sections and renders the final string, so the ordering contract lives
in one place and the section list is available as a durable recipe
(for the future prompt inventory) without re-implementing assembly in
the consumer.

Conditions are caller-provided strings (e.g. ``"only when the offered
tool set includes a board tool"``); the composer records them
verbatim and never evaluates them. Provenance is likewise a
caller-provided string naming where the section text comes from
(e.g. a constant's module path or a settings-driven builder).

Both builders join sections with ``"\\n\\n"`` (:meth:`render` matches
that join byte-for-byte against the pre-composer composition).
"""

from __future__ import annotations

from typing import NamedTuple


class PromptSection(NamedTuple):
    """One named system-prompt section, in append order.

    ``name`` identifies the section; ``text`` is its exact composed
    text; ``provenance`` and ``condition`` are free-form strings
    describing where the text comes from and when the section is
    present. Joining every section's ``text`` with ``"\\n\\n"``
    reproduces the composed prompt exactly.
    """

    name: str
    text: str
    provenance: str = ""
    condition: str = ""


class PromptComposer:
    """Accumulate named prompt sections and render the joined string.

    ``append`` accepts ``None`` text and skips it silently — the
    builders' "omitted when empty" sections (workspace note, nudge,
    skills listing, guidance, comments) keep their existing gating by
    passing the builder's own optional value straight through.
    """

    def __init__(self, joiner: str = "\n\n"):
        self._joiner = joiner
        self._sections: list[PromptSection] = []

    def append(self, name: str, text: str | None,
               provenance: str = "", condition: str = "") -> None:
        """Append one section; ``None`` (or empty) text is skipped."""
        if not text:
            return
        self._sections.append(PromptSection(
            name=name, text=text, provenance=provenance,
            condition=condition))

    def sections(self) -> list[PromptSection]:
        """The sections appended so far, in append order."""
        return list(self._sections)

    def render(self) -> str:
        """The composed prompt: every section's text joined in order."""
        return self._joiner.join(section.text for section in self._sections)

    def render_recipe(self, sections) -> str:
        """Join ``sections`` the same way :meth:`render` would.

        Lets a builder declare recipe metadata (section names, order)
        separately while proving its rendered output byte-identically
        matches joining those sections with this composer's joiner.
        """
        return self._joiner.join(section.text for section in sections)
