#!/usr/bin/env python3
"""Static-type drift guard: Literal aliases mirror the runtime constants.

The contract module carries two surfaces for each event kind: the
runtime constants tuples (:data:`events_log.contract.CARD_RECORD_EVENTS`
...) that ``decode_event`` validates against, and the static ``Literal``
aliases (``CardEventType``, ...) that type the payload TypedDicts and
the ``make_*`` constructors. Nothing structural links them — a rename on
one side is invisible to the other at runtime and mypy time alike.

These tests pin the two surfaces together: every Literal alias's args
must equal the corresponding runtime members exactly, so drift in
either direction fails loudly here.

Run with:  python -m unittest ralphman.tests.events.test_events_contract_static_types -v
"""

from __future__ import annotations

import os
import sys
import typing
import unittest

sys_path_hack = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path.insert(0, sys_path_hack)

from ralphman.events_log import contract  # noqa: E402

class LiteralAliasMirrorTests(unittest.TestCase):
    def test_card_event_literal_mirrors_card_record_events(self):
        self.assertEqual(
            typing.get_args(contract.CardEventType),
            contract.CARD_RECORD_EVENTS)

    def test_feature_event_literal_mirrors_feature_record_events(self):
        self.assertEqual(
            typing.get_args(contract.FeatureEventType),
            contract.FEATURE_RECORD_EVENTS)

    def test_card_id_literal_covers_card_id_and_card_record_events(self):
        """The card-id consumer decodes both shapes: the record event
        ``card_moved`` (full record) and the id events."""
        self.assertEqual(
            typing.get_args(contract.CardIdEventType),
            contract.CARD_RECORD_EVENTS + contract.CARD_ID_EVENTS)

    def test_feature_id_literal_covers_feature_id_and_record_events(self):
        self.assertEqual(
            typing.get_args(contract.FeatureIdEventType),
            contract.FEATURE_RECORD_EVENTS + contract.FEATURE_ID_EVENTS)

    def test_topic_literals_are_single_member(self):
        self.assertEqual(typing.get_args(contract.GoalTransitionEventType),
                         ("goal.transition",))
        self.assertEqual(
            typing.get_args(contract.GoalIterationEventType),
            ("goal.iteration",))
        self.assertEqual(
            typing.get_args(contract.FeatureTransitionEventType),
            ("feature.transition",))
        self.assertEqual(typing.get_args(contract.ChatClassifyEventType),
                         ("chat.classify",))
        self.assertEqual(typing.get_args(contract.SubagentJobEventType),
                         ("subagent.job",))

    def test_board_mirror_type_stays_str(self):
        """The mirror convention is the documented exemption: it
        forwards arbitrary inner event types, so its ``type`` is plain
        ``str``, not a Literal over the contract's taxonomy."""
        annotations = typing.get_type_hints(contract.BoardMirrorPayload)
        self.assertIs(annotations["type"], str)


if __name__ == "__main__":
    unittest.main()
