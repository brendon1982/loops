#!/usr/bin/env python3
"""Predicted-run-order tests for the board store (``RunOrderMixin``).

``run_order_for_feature`` is the ordering the feature cards payload
mirrors: wip first, ready todo in scheduler pick order, blocked todo
chains sunk as a unit (dependency before dependent), done/failed last
in board order, and unlinked backlog goals after them. The blocked
rule is the scheduler's rule (an unmet ``depends_on`` target), shared
with ``blocked_cards`` / ``todo_pick_snapshot``.

Run with:  python -m unittest ralphman.tests.board.test_board_feature_run_order -v
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", "migrations"))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

# Import the migrations package the same way board.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports board_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

import board_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from db_template import BoardTemplateMixin  # noqa: E402
from board import BoardStore  # noqa: E402


def _fid(store):
    """Create a feature and return its id (every card needs a parent)."""
    return store.create_feature("Feature")["id"]


class RunOrderTest(BoardTemplateMixin, unittest.TestCase):
    # The shared harness (db_template.BoardTemplateMixin) builds one
    # pre-migrated template per class and copies it per test; setUp
    # provides self.tmpdir / self.board_path / self.store.

    def setUp(self):
        super().setUp()
        self.fid = _fid(self.store)

    def card(self, title, column="todo", position=None):
        # ``create_card`` snaps an explicit position to a slot (the
        # midpoint rule), so the position is set via ``reorder``
        # (which uses it as-is) for deterministic test fixtures.
        card = self.store.create_card(title, column=column,
                                      feature_id=self.fid)
        if position is not None:
            card = self.store.reorder(card["id"], position)
        return card

    def titles(self, feature_id=None):
        return [c["title"] for c in
                self.store.run_order_for_feature(feature_id or self.fid)]

    def blocked_titles(self, feature_id=None):
        return [(c["title"], c["blocked"]) for c in
                self.store.run_order_for_feature(feature_id or self.fid)]

    # -- basics ------------------------------------------------------------

    def test_unknown_feature_yields_empty(self):
        self.assertEqual(self.store.run_order_for_feature("no-such-id"),
                         [])

    def test_ready_todo_in_position_order(self):
        self.card("ready-a", position=2.0)
        self.card("ready-b", position=1.0)
        self.card("ready-c", position=3.0)
        self.assertEqual(self.titles(), ["ready-b", "ready-a", "ready-c"])

    def test_wip_first(self):
        self.card("ready", position=1.0)
        self.card("running", column="wip", position=0.5)
        self.assertEqual(self.titles(), ["running", "ready"])

    def test_done_failed_last_in_board_order(self):
        # Done before failed (the COLUMNS order), each in board order.
        self.card("failed-a", column="failed", position=1.0)
        self.card("done-a", column="done", position=1.0)
        self.card("ready", position=2.0)
        self.card("done-b", column="done", position=2.0)
        self.assertEqual(self.titles(),
                         ["ready", "done-a", "done-b", "failed-a"])

    # -- blocked chains ----------------------------------------------------

    def test_blocked_chain_sinks_as_unit_with_internal_topo_order(self):
        # Chain: blocked (pos 3) depends_on dep (pos 4) depends_on
        # backlogdep (pos 5). The chain sinks after all ready goals,
        # ordered dependency-first: backlogdep, dep, blocked.
        self.card("ready1", position=1.0)
        self.card("ready2", position=2.0)
        blocked = self.card("blocked", position=3.0)
        dep = self.card("dep", position=4.0)
        backlogdep = self.card("backlogdep", column="backlog",
                               position=5.0)
        self.store.add_link(blocked["id"], dep["id"], "depends_on")
        self.store.add_link(dep["id"], backlogdep["id"], "depends_on")
        self.assertEqual(self.titles(),
                         ["ready1", "ready2", "backlogdep", "dep",
                          "blocked"])
        self.assertEqual(self.blocked_titles(),
                         [("ready1", False), ("ready2", False),
                          ("backlogdep", False), ("dep", True),
                          ("blocked", True)])

    def test_blocked_goal_never_outranks_ready_goal(self):
        # A blocked goal at a lower position still sinks below every
        # ready goal.
        self.card("ready", position=1.0)
        blocked = self.card("blocked", position=2.0)
        dep = self.card("dep", position=3.0)
        self.store.add_link(blocked["id"], dep["id"], "depends_on")
        self.assertEqual(self.titles(), ["ready", "dep", "blocked"])

    def test_chain_sink_ordered_by_chain_position(self):
        # Two independent blocked chains: the one whose anchor sits
        # lower on the board sinks first. Each chain is [anchor,
        # prereq]: the anchor is blocked by its backlog prereq, and
        # the chain sinks at the anchor's position.
        a1 = self.card("a1", position=1.0)
        p1 = self.card("p1", column="backlog", position=2.0)
        a2 = self.card("a2", position=3.0)
        p2 = self.card("p2", column="backlog", position=4.0)
        self.store.add_link(a1["id"], p1["id"], "depends_on")
        self.store.add_link(a2["id"], p2["id"], "depends_on")
        # Chain sinks at the anchor's position, dependency first:
        # chain 1 [p1, a1] before chain 2 [p2, a2].
        self.assertEqual(self.titles(), ["p1", "a1", "p2", "a2"])

    def test_backlog_prerequisite_stays_in_chain_not_double_sunk(self):
        # A backlog goal that a todo goal depends on is part of that
        # todo chain (it stays in the chain's position).
        blocked = self.card("blocked", position=1.0)
        backlogdep = self.card("backlogdep", column="backlog",
                               position=2.0)
        self.store.add_link(blocked["id"], backlogdep["id"], "depends_on")
        self.assertEqual(self.titles(), ["backlogdep", "blocked"])

    def test_unlinked_backlog_sinks_after_all_chains(self):
        # An unlinked backlog goal cannot run without a manual move; it
        # sinks alone, after all sunk chains.
        blocked = self.card("blocked", position=1.0)
        dep = self.card("dep", position=2.0)
        self.store.add_link(blocked["id"], dep["id"], "depends_on")
        self.card("lonely", column="backlog", position=3.0)
        self.assertEqual(self.titles(), ["dep", "blocked", "lonely"])

    def test_done_dependency_does_not_block(self):
        # A dependency whose target is done is met: the goal is ready.
        dep = self.card("dep", position=1.0)
        blocked = self.card("blocked", position=2.0)
        self.store.add_link(blocked["id"], dep["id"], "depends_on")
        self.store.move_card(dep["id"], "done", reason="user")
        self.assertEqual(self.titles(), ["blocked", "dep"])
        self.assertEqual(self.blocked_titles(),
                         [("blocked", False), ("dep", False)])

    def test_related_to_does_not_block(self):
        other = self.card("other", position=1.0)
        card = self.card("card", position=2.0)
        self.store.add_link(card["id"], other["id"], "related_to")
        self.assertEqual(self.titles(), ["other", "card"])
        self.assertEqual(self.blocked_titles(),
                         [("other", False), ("card", False)])

    def test_blocked_flag_marks_only_todo_cards_with_unmet_deps(self):
        self.card("ready", position=1.0)
        blocked = self.card("blocked", position=2.0)
        dep = self.card("dep", position=3.0)
        wip_blocked = self.card("wip-blocked", column="wip",
                                position=0.5)
        self.store.add_link(blocked["id"], dep["id"], "depends_on")
        # A wip card with an unmet dep is running, not blocked: only
        # todo cards carry the flag.
        self.store.add_link(wip_blocked["id"], dep["id"], "depends_on")
        self.assertEqual(
            self.blocked_titles(),
            [("wip-blocked", False), ("ready", False),
             ("dep", False), ("blocked", True)])

    # -- cycle fallback ----------------------------------------------------

    def test_cycle_falls_back_to_position_order_deterministically(self):
        # The store cycle-checks depends_on inserts, so a cycle can
        # only exist via a raw link insert. The ordering must not
        # crash or loop: the cyclic cards keep position order inside
        # their chain.
        a = self.card("a", position=1.0)
        b = self.card("b", position=2.0)
        with self.store._board() as conn:
            conn.execute(
                "INSERT INTO card_links (from_id, to_id, kind, created) "
                "VALUES (?, ?, 'depends_on', 0)", (a["id"], b["id"]))
            conn.execute(
                "INSERT INTO card_links (from_id, to_id, kind, created) "
                "VALUES (?, ?, 'depends_on', 0)", (b["id"], a["id"]))
        order = self.titles()
        self.assertEqual(sorted(order), ["a", "b"])
        # Deterministic across calls: the same store, same result.
        self.assertEqual(order, self.titles())
        # Both cards are blocked (each has an unmet depends_on target).
        self.assertEqual(self.blocked_titles(),
                         [("a", True), ("b", True)])

    def test_blocked_chain_with_backlog_dep_sinks_together(self):
        # A blocked todo goal whose only unmet prerequisite is a
        # backlog card: the chain is [backlogdep, blocked].
        blocked = self.card("blocked", position=1.0)
        backlogdep = self.card("backlogdep", column="backlog",
                               position=2.0)
        self.store.add_link(blocked["id"], backlogdep["id"], "depends_on")
        self.card("ready", position=3.0)
        self.assertEqual(self.titles(),
                         ["ready", "backlogdep", "blocked"])

    # -- chain-claim join ----------------------------------------------------

    def test_blocked_goal_that_is_prerequisite_joins_first_chain(self):
        # A blocked goal (A, pos 1) depends_on a shared prerequisite (P,
        # pos 2). Another blocked goal (B, pos 3) also depends_on P.
        # In board order, A's chain claims P first; B joins that chain
        # rather than seeding its own (first-claim-wins). Both chains
        # sink together with P at the position of the anchor that
        # claimed it (A).
        a = self.card("a", position=1.0)
        p = self.card("p", position=2.0)
        b = self.card("b", position=3.0)
        self.store.add_link(a["id"], p["id"], "depends_on")
        self.store.add_link(b["id"], p["id"], "depends_on")
        # Chain: A at pos 1 claims P (pos 2). B at pos 3 also depends
        # on P but joins the chain (doesn't seed its own). Order:
        # dependency (P) before dependents (A, B), with A before B
        # (their board order).
        self.assertEqual(self.titles(), ["p", "a", "b"])
        # All three are blocked (A, B by P, P by ... nothing, but P
        # itself is not blocked).
        self.assertEqual(self.blocked_titles(),
                         [("p", False), ("a", True), ("b", True)])

    # -- out-of-feature dependency -------------------------------------------

    def test_dependency_on_vanished_card_counts_as_unmet(self):
        # A card depends on a card id that does not exist in the store
        # (a vanished card). The dependency is unmet: the card is
        # blocked and sinks.
        card = self.card("card", position=1.0)
        # Insert a link to a nonexistent card id (the store cycle-check
        # allows this because the target doesn't exist).
        with self.store._board() as conn:
            conn.execute(
                "INSERT INTO card_links (from_id, to_id, kind, created) "
                "VALUES (?, ?, 'depends_on', 0)",
                (card["id"], "vanished-card-id"))
        self.assertEqual(self.titles(), ["card"])
        self.assertEqual(self.blocked_titles(), [("card", True)])

    def test_dependency_on_out_of_feature_card_counts_as_unmet(self):
        # A card in feature A depends on a card in feature B. The
        # dependency is unmet from feature A's perspective: the card
        # is blocked and sinks. (The ordering is scoped by feature_id,
        # so feature B's cards don't appear in the list.)
        other_fid = _fid(self.store)
        other_card = self.store.create_card("other", column="todo",
                                            feature_id=other_fid)
        # Create a card in the test feature that depends on the
        # out-of-feature card.
        card = self.card("card", position=1.0)
        self.store.add_link(card["id"], other_card["id"], "depends_on")
        # The ordering is scoped to the test feature, so only "card"
        # appears, and it is blocked.
        self.assertEqual(self.titles(), ["card"])
        self.assertEqual(self.blocked_titles(), [("card", True)])
