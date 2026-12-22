"""The subagent system prompt: the parent-authored brief plus guidance.

The subagent's system prompt is NOT the chat system prompt and NOT the
board loop's: it is the brief the parent chat authored (the run record's
``brief`` column, stored verbatim at spawn time) followed by the
standard workspace guidance sections — the same ``prompt_files``
mechanism the loop gets (``shared/prompt_files.py``), injected under the
loop's project-guidance preamble. The task portion of the brief travels
as the first user message, not here; the prompt only carries the
standing instructions.
"""

from __future__ import annotations

from shared.prompt_files import guidance_sections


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
                          iteration: int = 1,
                          skills_listing: str | None = None) -> str:
    """Build one subagent run's system prompt.

    ``brief`` is the parent-authored text; the ``## Task`` portion is
    left out here (it rides as the first user message — see
    :func:`split_brief`). ``settings`` is a
    :class:`~ralphman.subagent.settings.SubagentSettings` (or ``None``
    for the defaults); ``workspace`` is where the guidance files are
    read from. ``iteration`` is only used for a status line.
    ``skills_listing`` is the pre-built level-1 skills listing (the
    runner builds it from the run's settings with the ``subagent``
    consumer so the prompt builder stays pure); ``None`` omits the
    block.
    """
    settings = settings or _default_settings()
    context, _task = split_brief(brief)
    sections = [context] if context else []
    sections.append(
        "You are a subagent: a scoped worker spawned by a parent chat "
        "to complete one task. Work autonomously with the tools. When "
        "you are done — or when you cannot finish — file your outcome "
        "with the ``subagent_report`` tool. That is the REQUIRED final "
        "act of the run: a run that ends without filing one is treated "
        "as failed. Do not stop on intermediate results; keep going "
        "until the task is done or genuinely blocked, then report."
    )
    guidance = guidance_sections(
        workspace, settings.prompt_files,
        per_file_cap=settings.prompt_file_limit)
    if guidance:
        if settings.project_guidance_hint:
            sections.append(settings.project_guidance_hint)
        for header, content in guidance:
            sections.append("### %s\n\n%s" % (header, content))
    if skills_listing:
        sections.append(skills_listing)
    sections.append("Current iteration: %d." % iteration)
    return "\n\n".join(section for section in sections if section)


def _default_settings():
    """A default settings instance (the guidance knobs only)."""
    from .settings import SubagentSettings
    return SubagentSettings()
