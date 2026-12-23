#!/usr/bin/env python3
"""The section-capture renders behind the prompt inventory endpoints.

Every render calls the REAL section-capturing builders — the chat
engine's :func:`~ralphman.chat_engine.system_prompt.compose_system_prompt`,
the loop engine's
:func:`~ralphman.loop.context.build_system_prompt`,
:func:`~ralphman.subagent.prompt.build_subagent_prompt`, and the
classifier's message builder — through their ``collect_sections``
recipes, so joining the section texts with ``"\\n\\n"`` reproduces
each composed prompt byte-identically. Nothing is re-implemented here.

Two variants per kind (``current`` / ``default``):

* ``current`` resolves the live settings exactly as production does
  (``paths.get_settings_store().load()``) and fills in the dynamic
  inputs the builders take as arguments (the workspace directory, the
  chat tool registry's provider-gated specs, the most recent card's
  goal/progress text for the loop run-context, the subagent's sample
  brief).
* ``default`` passes the built-in default settings
  (``settings.defaults.default_settings()``) instead of the live ones
  and omits the per-run dynamic inputs (no goal/progress text, no
  comments, no sample-brief context beyond what the default ships —
  the default ``promptFiles`` value still resolves against the
  workspace, exactly like a fresh install).

Read-only: nothing is written anywhere. The progress record is read
through :class:`~ralphman.loop.progress_store.ProgressStore`, whose
constructor runs the goal-schema migration on a writer connection
before its reader-mode read (production-parity behavior, not a
strictly read-only open).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

logger = logging.getLogger("ralphman.prompts_render")

#: The joiner every composer uses; joining the section texts with it
#: reproduces the composed prompt (the recipe contract).
JOINER = "\n\n"

#: The inventory renders against the server's workspace directory.
def _workspace() -> Path:
    import paths
    return Path(paths.ROOT_DIR)


def _variant_settings(variant: str) -> dict:
    """The settings dict the variant renders against."""
    if variant == "default":
        from ralphman.settings.defaults import default_settings
        return default_settings()
    import paths
    return paths.get_settings_store().load()


# ---------------------------------------------------------------------------
# Per-kind builders (each returns (messages, sections))
# ---------------------------------------------------------------------------

def _chat_sections(settings: dict, tool_specs: bool = True):
    """The chat system-prompt sections via the real composer."""
    from ralphman.chat_engine.system_prompt import compose_system_prompt
    specs = None
    if tool_specs:
        # Production offers the provider-gated chat registry list
        # (the turn's tool_specs argument); the inventory resolves the
        # gate from the settings' provider exactly like the turn.
        from shared.provider_capabilities import capabilities_for
        from tools.chat_registry import tools_for
        specs = tools_for(capabilities_for(settings.get("provider")))
    return compose_system_prompt(
        settings=settings, workspace=_workspace(), tool_specs=specs,
        collect_sections=True)


def _loop_sections(settings: dict, variant: str):
    """The loop system-prompt sections via the real builder.

    The instructions resolve through the production cascade
    (``scheduler_service.loop_runner.resolve_loop_instructions``) so a
    customized ``loopPrompt`` setting is what the ``current`` render
    shows; the ``default`` variant pins ``shared.prompts.DEFAULT_PROMPT``.
    """
    from ralphman.loop.context import build_system_prompt
    if variant == "default":
        from shared.prompts import DEFAULT_PROMPT
        instructions = DEFAULT_PROMPT
    else:
        from scheduler_service.loop_runner import resolve_loop_instructions
        instructions = resolve_loop_instructions()
    workspace = _workspace()
    goal_override, progress_text = _loop_run_context(variant)
    return build_system_prompt(
        workspace, workspace / "GOAL.md", workspace / "PROGRESS.md",
        goal_override, instructions,
        progress_text=progress_text,
        prompt_files=settings.get("promptFiles"),
        prompt_file_limit=settings.get("promptFileLimit"),
        project_guidance_hint=str(
            settings.get("projectGuidanceHint") or ""),
        iteration=1,
        started=None, now=time.time(),
        comments=None,
        skills=settings.get("skills"),
        skills_dir=settings.get("skillsDir"),
        collect_sections=True,
    )


def _loop_run_context(variant: str):
    """The loop's per-run goal/progress text (best-effort).

    The ``current`` variant shows the most recent card's goal and
    progress record — the dynamic inputs a real iteration renders
    "right now". The ``default`` variant ships no run data. A missing
    board store, card, or goal database degrades to ``None`` (the
    builder's own placeholders) with the failure logged: the inventory
    must never 500 over an absent run.
    """
    if variant != "current":
        return None, None
    try:
        import os
        import paths
        board_store = paths.get_board_store()
        cards = board_store.list_cards() or []
        card = max(cards, key=lambda c: c.get("created") or 0,
                   default=None)
        if not card:
            return None, None
        # The stored ``goal_db`` column is a hint, not the authority:
        # resolve it exactly like the scheduler does (the canonical
        # path wins when the hint is stale).
        from ralphman.board import resolve_goal_db
        resolved = resolve_goal_db(card.get("goal_db"), card.get("id"))
        if not resolved or not os.path.isfile(resolved):
            return None, None
        goal = _read_goal_text(resolved)
        # Production parity (scheduler_service.loop_runner): the
        # settings store's validated value is trusted directly.
        limit = int(paths.get_settings_store().load()[
            "progressPromptLimit"])
        from ralphman.loop.progress_store import ProgressStore
        progress = ProgressStore(resolved).read_for_prompt(limit=limit)
        return goal or None, progress
    except Exception:  # noqa: BLE001 - the run data is optional
        logger.debug(
            "loop run-context unavailable; rendering placeholders",
            exc_info=True)
        return None, None


def _read_goal_text(goal_db: str) -> str:
    """The card's goal text from the goal database (reader mode)."""
    try:
        from tools import sqlite_conn
    except ImportError:
        import os
        import sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        from tools import sqlite_conn
    conn = sqlite_conn.connect(goal_db, mode="reader")
    try:
        row = conn.execute(
            "SELECT title, body FROM goal WHERE id = 1").fetchone()
    finally:
        conn.close()
    if not row:
        return ""
    return "\n\n".join(part for part in row if part)


def _subagent_sections(settings: dict, brief: str):
    """The subagent system-prompt sections via the real builder."""
    from ralphman.subagent.prompt import build_subagent_prompt
    from ralphman.subagent.settings import SubagentSettings
    subagent_settings = SubagentSettings.from_user_settings(settings)
    return build_subagent_prompt(
        brief, workspace=_workspace(), settings=subagent_settings,
        iteration=1, skills_listing=None, collect_sections=True)


#: The sample exchange the classifier renders against: the builder
#: reuses the chat recipe on a trimmed history, so the inventory shows
#: the standing structure over a minimal sample history.
CLASSIFIER_SAMPLE_HISTORY = [
    {"role": "user", "content": "Sample user message"},
    {"role": "assistant", "content": "Sample assistant reply"},
]


def _classifier_messages(settings: dict):
    """The classifier's message list via the real builder."""
    import chat_classifier
    return chat_classifier.build_classify_messages(
        CLASSIFIER_SAMPLE_HISTORY, settings=settings)


def _ask_agent_sections():
    """The ask-agent construction pattern (declarative recipe).

    The seeded message is one option template filled from the card
    record; the inventory shows the standing pattern, so it renders
    the ``ask-question`` option of the first state of each card kind,
    filled with sample card values through the real ``fill_template``.
    """
    from ralphman.ask_agent_templates import (
        GOAL_OPTIONS, FEATURE_OPTIONS, fill_template)
    sections = []
    for kind, options_by_state in (("goal", GOAL_OPTIONS),
                                   ("feature", FEATURE_OPTIONS)):
        for state, options in options_by_state.items():
            ask_option = next(
                (option for option in options
                 if option["id"] == "ask-question"), None)
            if ask_option is None:
                continue
            text = fill_template(ask_option["template"],
                                 title="Sample card title", card_id="42")
            sections.append({
                "name": "seeded_message:%s/%s" % (kind, state),
                "text": text,
                "provenance": "ralphman.ask_agent_templates option "
                              "template (fill_template)",
                "condition": "when a card of this kind is in the %s "
                             "state" % state,
            })
    return sections


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

#: The sample brief the subagent kind renders against (the parent-
#: authored brief is per-run data; the inventory shows the standing
#: structure). Re-exported here so the render module owns its inputs.
SUBAGENT_SAMPLE_BRIEF = (
    "Sample brief shown by the prompt inventory; a real run carries "
    "the parent-authored brief.\n\n"
    "## Task\n\nSample task: describe what a subagent run renders."
)


def kind_sections(kind: str, settings: dict) -> list[dict]:
    """The kind's section metadata for the ``current`` variant.

    Each entry is ``{"name", "text", "provenance", "condition"}`` —
    the composer's :class:`~shared.prompt_composer.PromptSection`
    shape as plain dicts (JSON-ready).
    """
    if kind in ("chat", "classifier"):
        sections = (_chat_sections(settings) if kind == "chat"
                    else _chat_sections(settings, tool_specs=False))[1]
        views = [_section_view(section) for section in sections]
        if kind == "classifier":
            views.append({
                "name": "classify_instruction",
                "text": _classify_instruction_text(),
                "provenance": "ralphman.chat_classifier.CLASSIFY_PROMPT",
                "condition": "always; appended after the trimmed "
                             "history as a user message",
                "included": True,
            })
        return views
    if kind == "loop":
        return [_section_view(section)
                for section in _loop_sections(settings, "current")[1]]
    if kind == "subagent":
        return [_section_view(section) for section
                in _subagent_sections(settings,
                                      SUBAGENT_SAMPLE_BRIEF)[1]]
    if kind == "ask_agent":
        return _ask_agent_sections()
    raise ValueError("Unknown prompt kind: %s" % kind)


def _classify_instruction_text() -> str:
    import chat_classifier
    return chat_classifier.CLASSIFY_PROMPT


def _section_view(section) -> dict:
    return {
        "name": section.name,
        "text": section.text,
        "provenance": section.provenance,
        "condition": section.condition,
        "included": True,
    }


def render_kind(kind: str, variant: str) -> dict:
    """The full render of one kind under one variant.

    Returns ``{"kind", "variant", "messages": [...]}`` where each
    message carries ``role``, ``name``, ``text`` (and ``provenance``
    / ``condition`` where the builder supplies them). ``messages``
    holds the complete composed texts — the catalog endpoint stays
    light (previews only) and points here for the full text.
    """
    settings = _variant_settings(variant)
    if kind == "chat":
        text, sections = _chat_sections(settings)
        return {
            "kind": kind, "variant": variant,
            "messages": _system_message_views(text, sections),
        }
    if kind == "loop":
        text, sections = _loop_sections(settings, variant)
        return {
            "kind": kind, "variant": variant,
            "messages": _system_message_views(text, sections),
        }
    if kind == "subagent":
        text, sections = _subagent_sections(settings,
                                            SUBAGENT_SAMPLE_BRIEF)
        return {
            "kind": kind, "variant": variant,
            "messages": _system_message_views(text, sections),
        }
    if kind == "classifier":
        messages = _classifier_messages(settings)
        _, sections = _chat_sections(settings, tool_specs=False)
        views = []
        for index, message in enumerate(messages):
            if index == 0:
                views.append(_system_message_views(message["content"],
                                                  sections)[0])
                continue
            views.append({
                "role": message["role"], "name": "history_or_tail",
                "text": message["content"],
                "provenance": "the trimmed chat history (classifier)",
                "condition": "always",
                "included": True,
            })
        # The trailing title instruction is the classifier's own
        # addition; name it for the screen.
        if views:
            views[-1]["name"] = "classify_instruction"
            views[-1]["provenance"] = (
                "ralphman.chat_classifier.CLASSIFY_PROMPT")
        return {"kind": kind, "variant": variant, "messages": views}
    if kind == "ask_agent":
        sections = _ask_agent_sections()
        return {
            "kind": kind, "variant": variant,
            "messages": [{
                "role": "user", "name": section["name"],
                "text": section["text"],
                "provenance": section["provenance"],
                "condition": section["condition"],
                "included": section.get("included", True),
            } for section in sections],
        }
    raise ValueError("Unknown prompt kind: %s" % kind)


def _system_message_views(text: str, sections) -> list[dict]:
    """The system-message view: full text plus its section metadata.

    Each section entry carries ``included`` (always true here — the
    builder only appends sections whose condition holds, so every
    captured section is part of the composed text).
    """
    return [{
        "role": "system", "name": "system_prompt",
        "text": text,
        "provenance": "composed by the builder's section recipe "
                      "(joined with %r)" % JOINER,
        "condition": "always",
        "included": True,
        "sections": [_section_view(section) for section in sections],
    }]
