#!/usr/bin/env python3
"""Validation tests over the ask-agent option template maps.

The maps (``GOAL_OPTIONS`` keyed by column, ``FEATURE_OPTIONS`` keyed
by status) are declarative data the endpoint indexes; these tests keep
them from rotting when edited: every state present, every state carries
the question option, no duplicate or unknown option ids, and templates
carry only the ``{title}`` / ``{id}`` placeholders.

Run with:  python -m unittest ralphman.tests.test_ask_agent_templates -v
"""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

import ask_agent_templates  # noqa: E402

try:
    from ralphman import board as board_module
except ImportError:  # pragma: no cover - fallback for flat sys.path
    import board as board_module


#: ``{name}``-shaped substrings of a template (str.format's field
#: syntax is lenient; this regex catches the intended forms).
_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")


class AskAgentTemplatesTest(unittest.TestCase):

    def test_goal_options_cover_every_column(self):
        self.assertEqual(set(ask_agent_templates.GOAL_OPTIONS),
                         set(board_module.COLUMNS))

    def test_feature_options_cover_every_status(self):
        self.assertEqual(set(ask_agent_templates.FEATURE_OPTIONS),
                         set(board_module.FEATURE_STATUSES))

    def test_every_state_has_question_option(self):
        for name, options_by_state in ask_agent_templates.OPTION_MAPS.items():
            for state, options in options_by_state.items():
                ids = [option["id"] for option in options]
                self.assertIn(
                    "ask-question", ids,
                    "%s/%s must carry the question option" % (name, state))

    def test_no_duplicate_option_ids(self):
        for name, options_by_state in ask_agent_templates.OPTION_MAPS.items():
            for state, options in options_by_state.items():
                ids = [option["id"] for option in options]
                self.assertEqual(len(ids), len(set(ids)),
                                 "duplicate option ids in %s/%s"
                                 % (name, state))

    def test_known_option_ids_only(self):
        # The endpoint validates the requested option against the map;
        # the map itself must only use the agreed vocabulary so a typo
        # cannot silently mint a new option id.
        known = {"refine", "start-work", "delete", "ask-question",
                 "stop-loop", "steer", "verify", "follow-up",
                 "remediate", "retry", "decompose", "start-feature",
                 "start-feature-no-merge",
                 "stop", "failed-goals", "review-progress",
                 "retrospective", "follow-ups", "diagnose-round-cap",
                 "review"}
        for name, options_by_state in ask_agent_templates.OPTION_MAPS.items():
            for state, options in options_by_state.items():
                for option in options:
                    self.assertIn(
                        option["id"], known,
                        "unknown option id %r in %s/%s"
                        % (option["id"], name, state))

    def test_option_dicts_have_exactly_id_label_template(self):
        for options_by_state in ask_agent_templates.OPTION_MAPS.values():
            for state, options in options_by_state.items():
                for option in options:
                    self.assertEqual(set(option),
                                     {"id", "label", "template"},
                                     "option %r in state %r"
                                     % (option.get("id"), state))
                    self.assertTrue(option["label"].strip())

    def test_templates_only_use_title_and_id_placeholders(self):
        for options_by_state in ask_agent_templates.OPTION_MAPS.values():
            for state, options in options_by_state.items():
                for option in options:
                    template = option["template"]
                    for field in _PLACEHOLDER_RE.findall(template):
                        self.assertIn(
                            "{%s}" % field,
                            ask_agent_templates.PLACEHOLDERS,
                            "template for %s/%s/%s carries {%%s}"
                            % (state, option["id"], field))

    def test_templates_render_with_only_title_and_id(self):
        # Filling every template with sample values must succeed and
        # leave no unfilled placeholders behind.
        for options_by_state in ask_agent_templates.OPTION_MAPS.values():
            for options in options_by_state.values():
                for option in options:
                    filled = ask_agent_templates.fill_template(
                        option["template"], "Some Title", "abc123")
                    self.assertIn("Some Title", filled)
                    self.assertIn("abc123", filled)
                    self.assertNotIn("{", filled)

    def test_complete_feature_has_review_option(self):
        # A completed feature must offer a review option that asks for
        # code-review-style feedback in chat, explicitly without board
        # mutation.
        ids = [option["id"] for option in
               ask_agent_templates.FEATURE_OPTIONS["complete"]]
        self.assertIn("review", ids)
        review = next(option for option in
                      ask_agent_templates.FEATURE_OPTIONS["complete"]
                      if option["id"] == "review")
        template = review["template"]
        self.assertIn("code-review", template)
        self.assertIn("do NOT modify the board", template)

    def test_get_options_maps_by_kind(self):
        self.assertEqual(
            ask_agent_templates.get_options("goal", "todo"),
            ask_agent_templates.GOAL_OPTIONS["todo"])
        self.assertEqual(
            ask_agent_templates.get_options("feature", "complete"),
            ask_agent_templates.FEATURE_OPTIONS["complete"])

    def test_get_options_rejects_unknown_kind_and_state(self):
        with self.assertRaises(ValueError):
            ask_agent_templates.get_options("goal", "nope")
        with self.assertRaises(ValueError):
            ask_agent_templates.get_options("card", "todo")

    def test_recipe_metadata_matches_the_option_maps(self):
        # The declared card kinds/states match the maps the endpoint
        # actually indexes.
        recipe = ask_agent_templates.ASK_AGENT_RECIPE
        self.assertEqual(
            set(recipe["card_kinds"]), set(ask_agent_templates.OPTION_MAPS))
        for kind, declared in recipe["card_kinds"].items():
            self.assertEqual(
                declared["states"],
                tuple(ask_agent_templates.OPTION_MAPS[kind]),
                "declared states drifted for card kind %r" % kind)

    def test_recipe_placeholders_match_what_the_templates_carry(self):
        recipe = ask_agent_templates.ASK_AGENT_RECIPE
        self.assertEqual(recipe["placeholders"],
                         ask_agent_templates.PLACEHOLDERS)
        carried = set()
        for options_by_state in ask_agent_templates.OPTION_MAPS.values():
            for options in options_by_state.values():
                for option in options:
                    for field in _PLACEHOLDER_RE.findall(option["template"]):
                        carried.add("{%s}" % field)
        self.assertEqual(set(recipe["placeholders"]), carried)

    def test_recipe_fill_step_describes_the_real_fill(self):
        # The declared fill step is the function that fills the
        # declared placeholders with the declared keys.
        recipe = ask_agent_templates.ASK_AGENT_RECIPE
        fn = recipe["fill"]["fn"]
        module_name, func_name = fn.rsplit(".", 1)
        module = sys.modules["ask_agent_templates"]
        self.assertIs(getattr(module, func_name),
                      ask_agent_templates.fill_template)
        filled = ask_agent_templates.fill_template(
            "title {title} id {id}", "T", "1")
        self.assertEqual(filled, "title T id 1")


if __name__ == "__main__":
    unittest.main()
