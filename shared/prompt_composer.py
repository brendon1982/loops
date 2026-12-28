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

Rendering wraps every section in XML-style tags named after its
section (``<{name}>`` ... ``</{name}>``) and joins the wrapped
sections with the joiner (``"\\n\\n"`` by default). The tags give the
model an explicit boundary around each section, so injected file
content (a guidance file, the goal text, user comments) is no longer
indistinguishable from the structural markdown inside it. The section
text itself passes through verbatim between its tags, and the recipe
captured by :meth:`sections` keeps the raw (untagged) text: joining
``wrap_section(section.name, section.text)`` for every section with the
joiner reproduces the rendered prompt exactly.
"""

from __future__ import annotations

from typing import NamedTuple


class PromptSection(NamedTuple):
    """One named system-prompt section, in append order.

    ``name`` identifies the section (and names its render tag); ``text``
    is its exact composed text, untagged; ``provenance`` and
    ``condition`` are free-form strings describing where the text comes
    from and when the section is present. Wrapping every section's text
    with :func:`wrap_section` and joining those with the composer's
    joiner reproduces the rendered prompt exactly.
    """

    name: str
    text: str
    provenance: str = ""
    condition: str = ""


def wrap_section(name: str, text: str) -> str:
    """``name``'s section text inside its ``<name>`` ... ``</name>`` tags.

    The text passes through verbatim between the tags; only the
    boundary markup is added. ``name`` is expected to already be a valid
    XML-ish tag name (every section name is lowercase snake_case).
    """
    return "<%s>\n%s\n</%s>" % (name, text, name)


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
        """The composed prompt: every section tag-wrapped, then joined.

        Every section's raw text goes between its ``<name>`` tags
        (:func:`wrap_section`) and the wrapped sections are joined in
        append order with the joiner — no extra preamble: the section
        names already say what each block is.
        """
        return self._joiner.join(
            wrap_section(section.name, section.text)
            for section in self._sections)

