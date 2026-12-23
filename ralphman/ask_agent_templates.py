#!/usr/bin/env python3
"""Declarative option templates for the ask-agent endpoint.

One map per card kind, keyed by state:

* :data:`GOAL_OPTIONS` keyed by board column (``backlog``, ``todo``,
  ``wip``, ``done``, ``failed``).
* :data:`FEATURE_OPTIONS` keyed by feature status (``draft``,
  ``running``, ``complete``, ``attention``).

Each option is one dict — ``{id, label, template}`` — and each
template is a pure string carrying ONLY the ``{title}`` and ``{id}``
placeholders (no conditionals: the endpoint fills them from the card
record and nothing else). Every state ends with the ``ask-question``
option; adding or removing an option is a one-list-entry edit.

Templates deliberately do not encode board logic: the seeded message
tells the agent what the user wants, and the agent's existing board
tools (``goal_stop``, ``goal_delete``, ``goal_move``,
``feature_update``, ...) do the work.
"""

from __future__ import annotations

#: Placeholders a template may carry — nothing else.
PLACEHOLDERS = ("{title}", "{id}")

GOAL_OPTIONS: dict[str, list[dict]] = {
    "backlog": [
        {"id": "start-work", "label": "Start work",
         "template": "Start working on goal {title} ({id}) now: move it to "
                     "the todo column."},
        {"id": "delete", "label": "Delete",
         "template": "Delete goal {title} ({id}) from the board."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about goal {title} ({id})."},
    ],
    "todo": [
        {"id": "start-work", "label": "Start work now",
         "template": "Start working on goal {title} ({id}) now: move it to "
                     "the wip column."},
        {"id": "delete", "label": "Delete",
         "template": "Delete goal {title} ({id}) from the board."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about goal {title} ({id})."},
    ],
    "wip": [
        {"id": "stop-loop", "label": "Stop the loop",
         "template": "Stop the loop running on goal {title} ({id})."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about goal {title} ({id})."},
    ],
    "done": [
        {"id": "verify", "label": "Verify the work",
         "template": "Verify the work done on goal {title} ({id}): check "
                     "the result against the description and its acceptance "
                     "criteria, then report your findings in this chat. "
                     "This is verification only — do NOT create any cards "
                     "or goals and do NOT modify the board."},
        {"id": "follow-up", "label": "Propose a follow-up goal",
         "template": "Propose a follow-up goal for goal {title} ({id}): "
                     "what should happen next, now that it is done? List "
                     "the proposals in this chat for the user to decide "
                     "on — do NOT create the goal or any card and do NOT "
                     "modify the board."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about goal {title} ({id})."},
    ],
    "failed": [
        {"id": "remediate", "label": "Remediate",
         "template": "Goal {title} ({id}) has failed. Remediate it: "
                     "inspect what went wrong and fix the goal or its "
                     "setup so the work can succeed."},
        {"id": "retry", "label": "Retry as-is",
         "template": "Retry goal {title} ({id}) exactly as it is: move it "
                     "back to the todo column and start the work again "
                     "unchanged."},
        {"id": "delete", "label": "Delete",
         "template": "Delete goal {title} ({id}) from the board."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about goal {title} ({id})."},
    ],
}

FEATURE_OPTIONS: dict[str, list[dict]] = {
    "draft": [
        {"id": "start-feature", "label": "Start and manage feature",
         "template": "Start and manage feature {title} ({id}): move the "
                     "feature to running and manage its full life cycle — "
                     "including sub-agent reviews of the work appropriate to "
                     "the feature (code, UX, or architectural — the agent "
                     "decides what fits) — and follow the merge "
                     "choreography to get the work back "
                     "onto trunk when done."},
        {"id": "start-feature-no-merge",
         "label": "Start feature, do not manage",
         "template": "Start work on feature {title} ({id}): move the "
                     "feature to running and no more — just kick it off. "
                     "Do NOT manage its life cycle, do NOT run reviews, "
                     "and do NOT merge the feature branch into main."},
        {"id": "delete", "label": "Delete",
         "template": "Delete feature {title} ({id}) from the board."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about feature {title} ({id})."},
    ],
    "running": [
        {"id": "stop", "label": "Stop",
         "template": "Stop the work running on feature {title} ({id})."},
        {"id": "failed-goals", "label": "Ask about failed goals",
         "template": "Summarise the goals that have failed for feature "
                     "{title} ({id}) and why they failed."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about feature {title} ({id})."},
    ],
    "complete": [
        {"id": "review", "label": "Review this feature",
         "template": "Review the work done on feature {title} ({id}): "
                     "read its goals, their iterations/events, and the "
                     "resulting code changes, then give code-review "
                     "feedback in this chat. Do NOT create any features or "
                     "goals and do NOT modify the board — feedback only."},
        {"id": "retrospective", "label": "Retrospective",
         "template": "Hold a retrospective on feature {title} ({id}): what "
                     "went well, what did not, and what would be done "
                     "differently. Discuss and give feedback in this chat "
                     "only — do NOT create any cards or goals and do NOT "
                     "modify the board."},
        {"id": "follow-ups", "label": "Propose follow-up goals",
         "template": "Propose follow-up goals for feature {title} ({id}) "
                     "now that it is complete. List the proposals in this "
                     "chat for the user to decide on — do NOT create the "
                     "goals or any card and do NOT modify the board."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about feature {title} ({id})."},
    ],
    "attention": [
        {"id": "remediate", "label": "Remediate",
         "template": "Feature {title} ({id}) needs attention. Remediate "
                     "it: find out what went wrong and fix whatever put "
                     "it into the attention state."},
        {"id": "failed-goals", "label": "Ask about failed goals",
         "template": "Diagnose what failed for feature {title} ({id}): "
                     "read the failed goals and explain what went wrong "
                     "and what to fix before retrying."},
        {"id": "ask-question", "label": "Ask a custom question",
         "template": "I have a question about feature {title} ({id})."},
    ],
}

#: Declarative recipe metadata for the ask-agent kind (the inventory
#: screen consumes it; nothing in the request path does). The screen
#: shows the construction pattern, not one rendered instance: the
#: seeded message is built from the card kind's state-keyed option
#: list (one ``{id, label, template}`` dict per option), and the
#: template is a pure string carrying only the ``{title}``/``{id}``
#: placeholders, which ``fill_template`` replaces from the card record.
ASK_AGENT_RECIPE: dict = {
    "card_kinds": {
        "goal": {
            "option_map": "ralphman.ask_agent_templates.GOAL_OPTIONS",
            "states": tuple(GOAL_OPTIONS),
        },
        "feature": {
            "option_map": "ralphman.ask_agent_templates.FEATURE_OPTIONS",
            "states": tuple(FEATURE_OPTIONS),
        },
    },
    "placeholders": PLACEHOLDERS,
    "fill": {
        "fn": "ralphman.ask_agent_templates.fill_template",
        "note": "str.format_map with exact keys only; any other "
                "placeholder raises",
    },
    "seeded_message": {
        "name": "seeded_ask_agent_message",
        "role": "user",
        "note": "the selected option's template, filled with the "
                "card's title and id",
        "condition": "always; the endpoint seeds one such message per "
                     "selected option",
    },
}

#: The maps by card kind — the endpoint indexes this by ``card_kind``.
OPTION_MAPS = {"goal": GOAL_OPTIONS, "feature": FEATURE_OPTIONS}


def get_options(card_kind: str, state: str) -> list[dict]:
    """Return the option list for a card kind and state.

    Raises :class:`ValueError` for an unknown card kind or state, so
    the route handler can map it to a 400.
    """
    options_by_state = OPTION_MAPS.get(card_kind)
    if options_by_state is None:
        raise ValueError("Unknown card kind: %s" % card_kind)
    options = options_by_state.get(state)
    if options is None:
        raise ValueError("Unknown %s state: %s" % (card_kind, state))
    return options


class _StrictMap(dict):
    """A mapping whose ``__missing__`` raises instead of returning ''."""

    def __missing__(self, key):
        raise KeyError(key)


def fill_template(template: str, title: str, card_id: str) -> str:
    """Fill a template with the card's title and id (exact keys only).

    Uses :meth:`str.format_map` with a mapping that raises on any
    other placeholder, so a template carrying a stray ``{name}``
    fails loudly instead of silently rendering an empty string.
    """
    return template.format_map(_StrictMap({"title": title, "id": card_id}))
