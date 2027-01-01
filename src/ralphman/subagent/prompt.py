"""The subagent system prompt: the parent-authored brief plus guidance.

The subagent's system prompt is NOT the chat system prompt and NOT the
board loop's: it is the brief the parent chat authored (the run record's
``brief`` column, stored verbatim at spawn time) followed by the
standard workspace guidance sections — the same ``prompt_files``
mechanism the loop gets (``shared/prompt_files.py``), injected under the
loop's project-guidance preamble; each file's content is rendered inside
an XML-style file tag (:func:`~shared.prompt_files.wrap_guidance_file`).
The task portion of the brief travels as the first user message, not
here; the prompt only carries the
standing instructions.

The prompt is accumulated as a list of named sections through
:class:`shared.prompt_composer.PromptComposer` (the same seam the chat
and loop builders use); the render wraps every section in its ``<name>``
tags and joins those with ``"\\n\\n"``, so wrapping each recipe
section's text the same way reproduces the composed prompt
byte-identically.
"""

from __future__ import annotations

from ralphman.shared.prompt_composer import PromptComposer
from ralphman.shared.prompt_files import guidance_sections, wrap_guidance_file


def split_brief(brief: str) -> tuple[str, str]:
    """Split a brief into ``(context, task)`` for the message list.

    The split convention (documented for the wiring goal that authors
    the briefs): a ``## Task`` heading starts the task section — the
    heading and everything below it becomes the first user message;
    everything above it is standing context that stays in the system
    prompt. A brief with no ``## Task`` heading is all task: the system
    prompt carries only the guidance sections, so the whole brief
    reaches the model as the user turn (nothing is dropped).
    """
    text = brief or ""
    heading = "## Task"
    index = text.find(heading)
    if index < 0:
        return "", text.strip()
    context = text[:index].strip()
    # The heading line itself is dropped: the user message is the task.
    task = text[index + len(heading):].strip()
    return context, task


def build_subagent_prompt(brief: str, workspace=None, settings=None,
                          skills_listing: str | None = None,
                          collect_sections: bool = False):
    """Build one subagent run's system prompt (and optionally its
    sections).

    ``brief`` is the parent-authored text; the ``## Task`` portion is
    left out here (it rides as the first user message — see
    :func:`split_brief`). ``settings`` is a
    :class:`~ralphman.subagent.settings.SubagentSettings` (or ``None``
    for the defaults); ``workspace`` is where the guidance files are
    read from. ``skills_listing`` is the pre-built level-1 skills
    listing (the runner builds it from the run's settings with the
    ``subagent`` consumer so the prompt builder stays pure); ``None``
    omits the block.

    The sections, in append order (each appended only when its
    condition holds):

    1. ``subagent_intro`` - the standing "You are a subagent..."
       paragraph (always).
    2. ``compact_guidance_note`` - the compaction-guidance note
       (always).
    3. ``project_guidance_hint`` - the settings' guidance preamble
       (when the guidance sections are present and the hint is set).
    4. ``guidance:<file-header>`` - one section per guidance file
       (when the configured prompt files resolve).
    5. ``skills_listing`` - the pre-built listing (when supplied).
    6. ``brief_context`` - the brief's context half, above the
       ``## Task`` heading (when the brief carries one).

    The stable boilerplate leads and the per-run ``brief_context``
    trails deliberately: within a run the prompt prefix is identical
    across iterations, and across runs in the same workspace the
    leading block is byte-identical, so the inference engine's
    implicit prefix cache can hit. The brief's context half is unique
    per spawn and must not invalidate the prefix from byte zero.

    ``collect_sections`` False (the default) returns the composed
    string; True returns ``(string, sections)`` where ``sections`` is
    the composer's :class:`~shared.prompt_composer.PromptSection` list
    in append order. Existing callers keep the plain string return.
    """
    settings = settings or _default_settings()
    context, _task = split_brief(brief)
    composer = PromptComposer()
    composer.append(
        "subagent_intro", _SUBAGENT_INTRO,
        provenance="the standing subagent paragraph "
                   "(ralphman.subagent.prompt)",
        condition="always")
    # The compaction guidance rides on every run (same append pattern
    # as the loop's compact-tool note): the run's context is finite and
    # the model must know compact exists as a survival tool even when
    # the brief text steers otherwise.
    composer.append(
        "compact_guidance_note", COMPACT_GUIDANCE_NOTE,
        provenance="ralphman.subagent.prompt (subagent constant)",
        condition="always")
    guidance = guidance_sections(
        workspace, settings.prompt_files,
        per_file_cap=settings.prompt_file_limit)
    if guidance:
        if settings.project_guidance_hint:
            composer.append(
                "project_guidance_hint", settings.project_guidance_hint,
                provenance="SubagentSettings.project_guidance_hint",
                condition="only when the guidance sections are "
                          "present and the hint is set")
        for header, content in guidance:
            composer.append(
                "guidance:%s" % header, wrap_guidance_file(header, content),
                provenance="shared.prompt_files.guidance_sections",
                condition="when the configured prompt files resolve")
    composer.append(
        "skills_listing", skills_listing,
        provenance="caller-supplied level-1 skills listing (subagent "
                   "consumer)",
        condition="when the runner supplies a skills listing")
    composer.append(
        "brief_context", context,
        provenance="the brief's context half (split_brief)",
        condition="when the brief carries context above the "
                  "``## Task`` heading")
    if collect_sections:
        return composer.render(), composer.sections()
    return composer.render()



#: The compaction-guidance note for the subagent system prompt: the
#: run's compaction is store-backed (``record_subagent_compaction``),
#: so the mechanics sentence describes the durable record and the
#: mode-shaped view - NOT the loop's in-memory keep-recent collapse.
COMPACT_GUIDANCE_NOTE = (
    "A compact tool is available for managing context: this run's "
    "context is finite, so on a long run call it early - or whenever "
    "older tool results no longer matter, or a context-pressure "
    "nudge arrives - with a summary that is fully self-contained "
    "(file paths, decisions, test results, current state): anything "
    "you may need later must be in the summary, because dropped "
    "material is otherwise gone. The summary survives once in this "
    "tool call's own arguments; compaction reshapes what you see in "
    "later calls per the run's mode."
)


#: The standing paragraph that tells the model it is a scoped worker
#: and what its required final act is. A module constant so the recipe
#: metadata can reference the same text the builder appends.
_SUBAGENT_INTRO = (
    "You are a subagent: a scoped worker spawned by a parent chat "
    "to complete one task. Work autonomously with the tools. When "
    "you are done — or when you cannot finish — file your outcome "
    "with the ``subagent_report`` tool. That is the REQUIRED final "
    "act of the run: a run that ends without filing one is treated "
    "as failed. Do not stop on intermediate results; keep going "
    "until the task is done or genuinely blocked, then report."
)


def _default_settings():
    """A default settings instance (the guidance knobs only)."""
    from .settings import SubagentSettings
    return SubagentSettings()
