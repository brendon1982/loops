#!/usr/bin/env python3
"""Predicted run order for a feature's goal cards (BoardStore mixin).

The board's feature cards render their nested ``cards`` list in payload
order (the client never sorts), so the payload must mirror what the
scheduler will actually do — not the board's column order. This module
computes that order (:meth:`RunOrderMixin.run_order_for_feature`):

1. the wip card first (it is running right now);
2. ready todo cards (todo, not blocked) in ascending position, id
   tiebreak — the scheduler's own pick order;
3. blocked todo chains, sunk as a unit: a blocked goal (any
   ``depends_on`` target not ``done``) plus its unmet-prerequisite
   subtree, ordered topologically (dependency before dependent — a
   prerequisite never sorts after the goal that needs it) and placed
   after all ready goals;
4. unlinked backlog goals sink to the very end (they cannot run
   without a manual move); a backlog goal a todo goal depends on is
   part of that todo chain and keeps its chain position;
5. done and failed cards last, in current board order.

The blocked rule is the scheduler's rule: a ``depends_on`` link whose
target card is missing or not ``done`` (the same semantics as
:meth:`~ralphman.board.links.LinksMixin.blocked_cards` and
:meth:`~ralphman.board.cards.CardsMixin.todo_pick_snapshot`). Display
and scheduler must not drift. A failed goal halts the whole queue via
the feature's ``needs_attention`` flag — conveyed by the existing
attention flag, not by special ordering.

Dependency cycles should not exist (the store cycle-checks
``depends_on`` inserts), but the ordering must never crash or loop:
cards left in a cycle fall back to position order inside their chain.
"""

from __future__ import annotations

from ._common import _CARD_FIELDS

#: Group ranks for the predicted run order (lower runs sooner). The
#: wip card leads, ready todo goals follow in pick order, blocked todo
#: chains sink as a unit, done/failed land last among the live groups,
#: and unlinked backlog goals sink past them.
_RUN_GROUP_WIP = 0
_RUN_GROUP_READY = 1
_RUN_GROUP_CHAIN = 2
_RUN_GROUP_DONE = 3
_RUN_GROUP_BACKLOG = 4

#: The board's column order. Mirrors
#: :data:`~ralphman.board._common.COLUMNS`; re-declared here so this
#: module's input sort never depends on the tuple's shape.
_COLUMN_ORDER = ("backlog", "todo", "wip", "done", "failed")


class RunOrderMixin:
    """The feature-scoped predicted-run-order listing."""

    def run_order_for_feature(self, feature_id: str) -> list[dict]:
        """Return the feature's cards in predicted run order.

        Each entry is the card record plus a ``blocked`` boolean (the
        scheduler's blocked rule: a todo card with at least one
        ``depends_on`` link whose target is missing or not ``done``).
        The ordering implements the spec in the module docstring: wip
        first, ready todo in pick order, blocked todo chains sunk as a
        unit (topological, position order inside the chain), done and
        failed last in board order, unlinked backlog goals after them.
        An unknown feature id yields ``[]`` (the cards payload is
        scoped by feature id; nothing else to check).
        """
        cards = self._feature_run_order_cards(feature_id)
        if not cards:
            return []
        card_ids = [card["id"] for card in cards]
        adjacency = self._feature_run_order_adjacency(card_ids)
        by_id = {card["id"]: card for card in cards}
        # The blocked set is the scheduler's rule: a todo card with at
        # least one depends_on target missing or not done. Computed
        # once; it drives both the group assignment and the flag.
        blocked = {
            card["id"] for card in cards
            if card["column"] == "todo"
            and any(dep not in by_id or by_id[dep]["column"] != "done"
                    for dep in adjacency.get(card["id"], ()))
        }
        ordered = self._feature_run_order(cards, blocked, adjacency,
                                          by_id)
        for card in ordered:
            card["blocked"] = card["id"] in blocked
        return ordered

    def _feature_run_order_cards(self, feature_id: str) -> list[dict]:
        """The feature's cards in board order (the ordering input)."""
        with self._board() as conn:
            rows = conn.execute(
                "SELECT %s FROM cards WHERE feature_id = ?"
                % ", ".join(_CARD_FIELDS),
                (feature_id,),
            ).fetchall()
        cards = [dict(row) for row in rows]
        order = {name: i for i, name in enumerate(_COLUMN_ORDER)}
        cards.sort(key=lambda c: (order[c["column"]], c["position"], c["id"]))
        return cards

    def _feature_run_order_adjacency(self, card_ids: list[str]) -> dict:
        """``depends_on`` edges from the given cards, as adjacency lists.

        Only outbound edges (``from_id`` in ``card_ids``) are returned;
        the ordering walks dependencies, so inbound edges never matter.
        Targets outside the feature are kept: a dependency on a card of
        another feature (or a vanished card) is an unmet prerequisite
        like any other — the scheduler's blocked rule treats them the
        same way.
        """
        if not card_ids:
            return {}
        with self._board() as conn:
            rows = conn.execute(
                "SELECT cl.from_id, cl.to_id FROM card_links AS cl "
                "WHERE cl.kind = 'depends_on' AND cl.from_id IN (%s)"
                % ",".join("?" for _ in card_ids),
                tuple(card_ids),
            ).fetchall()
        adjacency: dict = {}
        for from_id, to_id in rows:
            adjacency.setdefault(from_id, []).append(to_id)
        return adjacency

    def _feature_run_order(self, cards: list[dict], blocked: set,
                           adjacency: dict, by_id: dict) -> list[dict]:
        """Sort ``cards`` into the predicted run order (the spec).

        ``blocked`` is the precomputed blocked-id set, ``adjacency``
        maps a card id to its ``depends_on`` target ids, and ``by_id``
        indexes ``cards`` by id. Every card appears exactly once in the
        result; the walk is cycle-proof (cards stuck in a dependency
        cycle fall back to position order inside their chain).
        """
        chain_of, topo_of, sink_of = self._feature_run_order_chains(
            cards, blocked, adjacency, by_id)
        col_rank = {name: i for i, name in enumerate(_COLUMN_ORDER)}

        def sort_key(card):
            card_id = card["id"]
            column = card["column"]
            if column == "wip":
                group = _RUN_GROUP_WIP
            elif column == "todo":
                group = (_RUN_GROUP_CHAIN if card_id in blocked
                         else _RUN_GROUP_READY)
            elif column in ("done", "failed"):
                group = _RUN_GROUP_DONE
            elif card_id in chain_of:
                # A backlog card inside a todo chain: part of that
                # chain's sunk unit, never double-sunk on its own.
                group = _RUN_GROUP_CHAIN
            else:
                group = _RUN_GROUP_BACKLOG
            if group == _RUN_GROUP_CHAIN:
                # Chains sink together at the anchor's position, in
                # topological order inside the chain (the DFS numbers
                # a dependency before the goal that needs it, so the
                # ascending topo number is the dependency-before-
                # dependent order). A card left in a cycle keeps no
                # topo number and falls back to the position/id
                # tiebreak within the chain (deterministic, no loop).
                return (group, sink_of[card_id],
                        topo_of.get(card_id, float("inf")),
                        card["position"], card_id)
            # Column rank leads so done lands before failed (the
            # COLUMNS order) regardless of position; each column
            # group keeps board order inside itself.
            return (group, col_rank[column],
                    card["position"], card_id)

        # Stable sort: cards with an identical key keep their board
        # order — the deterministic fallback inside a dependency cycle.
        return sorted(cards, key=sort_key)

    def _feature_run_order_chains(self, cards: list[dict], blocked: set,
                                  adjacency: dict, by_id: dict) -> tuple:
        """Split the cards into chains and number them for the sort.

        Returns ``(chain_of, topo_of, sink_of)``:

        * ``chain_of`` — maps every chained card id to the position of
          its chain's anchor (the first blocked goal of the chain in
          board order, i.e. its lowest position), so the chain sinks
          as one unit at the anchor's place on the board;
        * ``topo_of`` — the in-chain topological number (dependency
          before dependent; equal numbers mean the cards are in a
          cycle and fall back to position order);
        * ``sink_of`` — the chain's sink position (the anchor's
          position) per chained card.

        A chain is a blocked todo goal plus its unmet-prerequisite
        subtree: the walk claims each blocked goal as its own chain
        first (board order over blocked goals decides which chain wins
        a shared prerequisite, so it is never duplicated or
        double-sunk), then pulls in each member's unmet prerequisites.
        Cards outside the feature (a dependency on another feature's
        card, or a vanished card) are never listed and never claim a
        chain slot.
        """
        chain_of: dict = {}
        blocked_in_board_order = [card["id"] for card in cards
                                  if card["id"] in blocked]
        # Seed and pull in one pass, in board order over blocked goals:
        # a goal already claimed as a prerequisite by an earlier chain
        # joins that chain instead of seeding its own (otherwise a
        # blocked goal with a lower position would sink its
        # prerequisite's chain below the goal that needs it).
        for card_id in blocked_in_board_order:
            if card_id in chain_of:
                continue  # claimed by an earlier chain
            chain_of[card_id] = by_id[card_id]["position"]
            queue = [card_id]
            enqueued = {card_id}
            while queue:
                current = queue.pop(0)
                for dep in self._unmet_deps(current, adjacency, by_id):
                    if dep not in by_id:
                        continue  # vanished card: nothing to order
                    # First claim wins (a shared prerequisite joins
                    # the first chain that pulls it in, in board
                    # order).
                    chain_of.setdefault(dep, chain_of[current])
                    if dep in blocked and dep not in enqueued:
                        # Enqueue guard: a blocked prerequisite already
                        # queued (or a dependency cycle) must not
                        # re-enter the walk — the claim is idempotent.
                        queue.append(dep)
                        enqueued.add(dep)
        # Topological numbering per chain: a DFS pre-order from each
        # chain's anchors (the blocked goals), with an explicit stack
        # so a dependency cycle cannot recurse or loop. The stack holds
        # ``(card_id, visited)``; a card is numbered when it is popped
        # the second time (all of its in-chain dependencies were
        # pushed and numbered first), so a dependency always gets a
        # lower number than the goal that needs it. A card already
        # numbered is skipped (shared prerequisite).
        #
        # Cycle handling: ``on_stack`` is the current DFS path; an
        # unmet in-chain dependency already on the path is a back
        # edge, so every stack entry from that dependency up is in a
        # cycle. Those cards are marked cyclic and keep no topo
        # number — they fall back to the position tiebreak inside
        # their chain (deterministic, no loop).
        topo_of: dict = {}
        cyclic: set = set()
        counter = 0
        for anchor in blocked_in_board_order:
            if anchor not in chain_of:
                continue
            on_stack: set = set()
            stack = [(anchor, False)]
            while stack:
                card_id, visited = stack.pop()
                if visited:
                    on_stack.discard(card_id)
                    if (card_id not in topo_of and card_id not in cyclic):
                        topo_of[card_id] = counter
                        counter += 1
                    continue
                if (card_id in topo_of or card_id in on_stack
                        or card_id in cyclic):
                    continue  # numbered, mid-cycle, or in a cycle
                on_stack.add(card_id)
                stack.append((card_id, True))
                # Push the dependencies in reverse so the first one
                # pops first: the DFS numbers dependencies before the
                # goal that needs them (dependency-before-dependent).
                for dep in reversed(self._unmet_deps(card_id, adjacency,
                                                     by_id)):
                    if (dep in chain_of and dep not in topo_of
                            and dep not in on_stack):
                        stack.append((dep, False))
                    elif dep in on_stack:
                        # Back edge: the stack from ``dep`` up is the
                        # cycle; mark every member cyclic so none gets
                        # a topo number (position fallback applies).
                        idx = next(i for i, (cid, _) in enumerate(stack)
                                   if cid == dep)
                        cyclic.update(cid for cid, _ in stack[idx:])
        sink_of = {card_id: chain_of[card_id] for card_id in chain_of}
        return chain_of, topo_of, sink_of

    @staticmethod
    def _unmet_deps(card_id: str, adjacency: dict, by_id: dict) -> list:
        """The card's dependencies that are not done in-scope.

        A target outside ``by_id`` (another feature's card, or a
        vanished card) counts as unmet — the scheduler's blocked rule.
        """
        return [dep for dep in adjacency.get(card_id, ())
                if dep not in by_id or by_id[dep]["column"] != "done"]
