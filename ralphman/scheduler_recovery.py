#!/usr/bin/env python3
"""Liveness-aware crash recovery for the scheduler thread.

Extracted from :mod:`scheduler` so the module stays under the 500-line
limit (AGENTS.md). ``Scheduler.recover`` and the deferred re-check
sweep live here; the scheduler delegates to them and re-exports the
public names.

The problem with blanket failure
--------------------------------
A card left in ``wip`` at startup *usually* means its loop died with
the previous server process — but "usually" is not "always", and
failing a card whose loop is still reporting life destroys work in
flight. Recovery therefore classifies each wip card instead of failing
all of them.

Two independent liveness signals
--------------------------------
1. **Scheduler heartbeat freshness** — the scheduler publishes a
   heartbeat every loop pass (see :mod:`scheduler_health`); the
   payload carries ``current_card_id``, so a heartbeat naming the card
   within the staleness window proves the card's loop is live.
2. **Goal event-stream freshness** — the per-goal database's
   ``events`` table receives a row every time the loop engine makes
   progress. ``MAX(created)`` within the staleness window is proof of
   life even when the heartbeat is stale.

Deliberate failure modes
------------------------
* **False-alive** (must NOT fail): a loop mid long tool call goes
  quiet on the heartbeat while the goal event stream stays fresh —
  the second signal covers it, and the window is sized generously so
  a slow pass never looks dead.
* **False-dead** (must eventually fail): the heartbeat stays fresh
  but the owning loop is wedged. The bounded staleness window is what
  guarantees eventual failure: a card whose evidence has been absent
  for longer than the window is failed on the next sweep tick,
  whatever keeps the heartbeat publishing.

The window default
------------------
:data:`LIVENESS_STALENESS_WINDOW` defaults to 300 seconds (5
minutes). Rationale: a healthy loop refreshes its evidence every poll
cycle (seconds), so the window only has to absorb one pathological
pass (a long model call plus a tool chain) plus one missed heartbeat
cycle — while failing a truly orphaned card on the order of minutes,
not hours. When *no* evidence exists at all, the absence is measured
from the card's ``started_at`` (or, when the loop never stamped it,
from the moment recovery first saw the card): a card that never
reported life cannot prove recent aliveness and fails immediately.
"""

from __future__ import annotations

import logging
import os
import sys

try:  # package-qualified import (parent dir on sys.path)
    from ralphman import board as board_module
except ImportError:  # running with ralphman/ itself on sys.path (server)
    import board as board_module

try:
    from shared.clock import get_clock
except ImportError:  # running with ralphman/ itself on sys.path (server)
    _repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    from shared.clock import get_clock

try:
    from tools import sqlite_conn
except ImportError:  # server layout: add the repo root so ``tools`` resolves
    _repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    from tools import sqlite_conn

from scheduler_health import SCHEDULER_SUBSYSTEM  # noqa: E402

logger = logging.getLogger("ralphman.scheduler")

#: How long liveness evidence may be absent before a wip card is
#: considered dead and failed by the recovery sweep. See the module
#: docstring for the rationale behind 300 seconds.
LIVENESS_STALENESS_WINDOW = 300.0

#: Error text used by :meth:`Scheduler.recover` for stale wip cards.
#: Defined here (re-exported by :mod:`scheduler`) so the startup pass
#: and the deferred sweep share one canned string.
RECOVERY_ERROR = "loop died with server shutdown"


def _now() -> float:
    """Wall-clock seconds through the injectable clock seam.

    Goes through :mod:`shared.clock` (``get_clock()``) so tests can
    inject a ``FakeClock`` and never depend on real wall-clock reads.
    """
    return get_clock().now()


class LivenessChecker:
    """Answers "is there evidence a loop is alive for this card?".

    Two independent evidence sources (see the module docstring): the
    scheduler heartbeat and the goal event stream. Both are
    injectable callables so tests run without a real health bus, real
    goal databases, or wall-clock time.

    ``heartbeat_evidence(card_id, now) -> float | None`` returns the
    timestamp of the newest heartbeat naming ``card_id`` as the loop
    in flight (None when there is none). ``goal_event_evidence(card_id,
    now) -> float | None`` returns ``MAX(created)`` of the card's goal
    events (None when there are none). ``clock`` is any object with a
    ``now()`` method (the :class:`shared.clock.Clock` protocol).
    """

    def __init__(self, store, clock=None, window: float = None,
                 heartbeat_evidence=None, goal_event_evidence=None,
                 health_bus=None):
        self.store = store
        # The health bus the default heartbeat evidence reads; the
        # scheduler passes its own (the board store has none).
        self.health_bus = health_bus
        self.clock = clock
        self.window = (LIVENESS_STALENESS_WINDOW if window is None
                       else float(window))
        self._heartbeat_evidence = heartbeat_evidence
        self._goal_event_evidence = goal_event_evidence

    def now(self) -> float:
        """Current time via the injected clock, else the shared seam."""
        if self.clock is not None:
            return self.clock.now()
        return _now()

    # -- evidence sources ----------------------------------------------------

    def heartbeat_evidence(self, card_id: str, now: float):
        """Newest scheduler-heartbeat timestamp naming ``card_id``.

        Reads the latest scheduler report from the scheduler's health
        bus (the payload carries ``current_card_id`` — see
        :mod:`scheduler_health`). A missing bus contributes no
        evidence; a broken read is best-effort and logs at debug.
        """
        if self._heartbeat_evidence is not None:
            return self._heartbeat_evidence(card_id, now)
        bus = self.health_bus
        if bus is None:
            return None
        try:
            report = bus.latest(SCHEDULER_SUBSYSTEM)
            if report is None:
                return None
            data = getattr(report, "data", None) or {}
            if data.get("current_card_id") != card_id:
                return None
            published = getattr(report, "published_at", None)
            return float(published) if published is not None else None
        except Exception:  # noqa: BLE001 - best-effort evidence
            logger.debug("recovery: heartbeat evidence lookup failed "
                         "for card %s", card_id, exc_info=True)
            return None

    def goal_event_evidence(self, card_id: str, now: float):
        """``MAX(created)`` from the card's per-goal ``events`` table.

        A missing goal database, a missing table, or any read failure
        contributes no evidence rather than raising: the card may
        predate the schema, or the file may be gone.
        """
        if self._goal_event_evidence is not None:
            return self._goal_event_evidence(card_id, now)
        try:
            card = self.store.get_card(card_id) or {}
        except Exception:  # noqa: BLE001 - best-effort evidence
            logger.debug("recovery: goal event evidence lookup failed "
                         "for card %s", card_id, exc_info=True)
            return None
        path = board_module.resolve_goal_db(
            card.get("goal_db"), card_id) or board_module.goal_db_path(card_id)
        if not path or not os.path.isfile(path):
            return None
        try:
            with sqlite_conn.connection(path, mode="reader") as conn:
                row = conn.execute(
                    "SELECT MAX(created) FROM events").fetchone()
            value = row[0] if row else None
        except Exception:  # noqa: BLE001 - best-effort evidence
            logger.debug("recovery: goal events read failed for card %s",
                         card_id, exc_info=True)
            return None
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    # -- verdict ----------------------------------------------------------------

    def evaluate(self, card_id: str) -> tuple:
        """Classify one wip card. Returns ``(alive, proven_dead, missing)``.

        ``alive`` — a heartbeat or a goal event is within the window:
        the loop shows life and the card stays in wip.

        ``proven_dead`` — evidence existed but has been absent for
        longer than the window (a stale heartbeat or a stale goal
        event), so failing is safe even without waiting for a new
        absence to be observed.

        ``missing`` — a human-readable description of the evidence
        that was absent, for the failure record and the log.
        """
        now = self.now()
        heartbeat = self.heartbeat_evidence(card_id, now)
        goal_events = self.goal_event_evidence(card_id, now)
        hb_age = None if heartbeat is None else now - float(heartbeat)
        ge_age = None if goal_events is None else now - float(goal_events)
        hb_fresh = hb_age is not None and hb_age <= self.window
        ge_fresh = ge_age is not None and ge_age <= self.window
        if hb_fresh or ge_fresh:
            return True, False, ""
        missing = []
        if heartbeat is None:
            missing.append("no scheduler heartbeat names the card")
        elif not hb_fresh:
            missing.append("scheduler heartbeat is %.0fs old" % hb_age)
        if goal_events is None:
            missing.append("no goal events recorded")
        else:
            missing.append("newest goal event is %.0fs old" % ge_age)
        proven = ((hb_age is not None and hb_age > self.window)
                  or (ge_age is not None and ge_age > self.window))
        return False, proven, "; ".join(missing)


class RecoverySweep:
    """Deferred re-check of wip cards that startup recovery could not clear.

    ``recover_wip_cards`` leaves cards with (possibly expiring)
    evidence in wip and registers them here. Each sweep tick — run on
    the scheduler's poll loop — re-evaluates the registered cards:

    * evidence regained: the card stays in wip and stays registered;
    * evidence proven absent beyond the window (stale heartbeat or
      stale goal event): the card fails on this tick;
    * nothing observed yet: the absence is timestamped and the
      failure deferred until the window elapses from that observation.

    A card that left ``wip`` (the user or the loop moved it) is
    dropped quietly.
    """

    def __init__(self, store, checker: LivenessChecker):
        self.store = store
        self.checker = checker
        self._deferred: dict = {}    # card id -> True (registered)
        self._dead_since: dict = {}  # card id -> first dead observation

    @property
    def deferred_ids(self) -> list:
        """The ids currently registered for deferred re-check."""
        return sorted(self._deferred)

    def register(self, card_id: str) -> None:
        """Register a card whose evidence may still expire."""
        self._deferred[card_id] = True

    def sweep(self) -> list:
        """Re-evaluate every deferred card; fail the ones still dead.

        Returns the ids failed on this tick.
        """
        window = self.checker.window
        now = self.checker.now()
        failed = []
        for card_id in list(self._deferred):
            card = None
            try:
                card = self.store.get_card(card_id)
            except Exception:  # noqa: BLE001 - never kill the sweep
                logger.warning("recovery sweep: could not read card %s",
                               card_id, exc_info=True)
            if card is None or card.get("column") != "wip":
                # Moved by the user or the loop: drop it quietly.
                self._deferred.pop(card_id, None)
                self._dead_since.pop(card_id, None)
                continue
            alive, proven_dead, missing = self.checker.evaluate(card_id)
            if alive:
                # Evidence regained: stays in wip and stays registered.
                self._dead_since.pop(card_id, None)
                continue
            if not proven_dead:
                first = self._dead_since.get(card_id)
                if first is None:
                    # First dead observation: start the absence clock.
                    self._dead_since[card_id] = now
                    continue
                if now - first < window:
                    continue
            _fail_dead_card(
                self.store, card_id,
                "%s (missing evidence: %s)" % (RECOVERY_ERROR,
                                               missing or "unknown"))
            self._deferred.pop(card_id, None)
            self._dead_since.pop(card_id, None)
            failed.append(card_id)
        return failed


def _fail_dead_card(store, card_id: str, error: str) -> None:
    """Move a card from ``wip`` to ``failed`` with the given error text.

    Logs the card id and the error (AGENTS.md failure-logging
    discipline: the card is named because the canned error text alone
    hides the real cause).
    """
    logger.warning(
        "recovery: card %s has no liveness evidence within the "
        "staleness window; moved to failed (%s)", card_id, error)
    store.move_card(card_id, "failed", reason="recovery",
                    exit_status="failed", error=error)
    from types import SimpleNamespace
    from scheduler_lifecycle import set_card_fields
    # ``set_card_fields`` takes the scheduler object (it reaches the
    # store through ``scheduler.store``); adapt the bare store.
    set_card_fields(SimpleNamespace(store=store), card_id,
                    finished_at=get_clock().now(),
                    exit_status="failed", error=error)
    from scheduler_publish import publish_card_moved
    publish_card_moved(store, card_id)


def _absence_deadline_passed(store, card_id: str, now: float,
                             window: float) -> bool:
    """Whether a card with no evidence has been absent long enough.

    Absence is measured from the card's ``started_at`` (the loop's
    own stamp, written when the scheduler moved it to wip). A card
    that never stamped ``started_at`` cannot prove recent aliveness:
    it counts as absent beyond any window.
    """
    card = store.get_card(card_id) or {}
    started_at = card.get("started_at")
    if started_at is None:
        return True
    return now - float(started_at) > window


def recover_wip_cards(scheduler, sweep: RecoverySweep) -> list:
    """Liveness-aware replacement for the blanket-fail startup pass.

    Classifies every wip card with the sweep's checker:

    * alive evidence: leave the card in wip and register it for a
      deferred re-check (the evidence may still expire);
    * proven dead (stale evidence beyond the window, or no evidence
      and the absence is already established): fail it now with the
      canned ``RECOVERY_ERROR`` text;
    * undecidable (no evidence, absence not yet established): defer.

    Returns the ids failed immediately.
    """
    checker = sweep.checker
    now = checker.now()
    failed = []
    for card in scheduler.store.list_cards_by_column().get("wip", []):
        card_id = card["id"]
        alive, proven_dead, missing = checker.evaluate(card_id)
        if alive:
            # Name the card in the log: it stays in wip, and the
            # deferred sweep will re-check it later.
            logger.info("recovery: card %s has liveness evidence; left "
                        "in wip for deferred re-check", card_id)
            sweep.register(card_id)
            continue
        if proven_dead or _absence_deadline_passed(scheduler.store,
                                                   card_id, now,
                                                   checker.window):
            # No evidence beyond the window: fail with the canned text
            # (the missing-evidence detail rides in the log above).
            _fail_dead_card(scheduler.store, card_id, RECOVERY_ERROR)
            failed.append(card_id)
            continue
        # No evidence, but the absence is not established yet: defer.
        logger.info("recovery: card %s has no liveness evidence yet; "
                    "left in wip for deferred re-check", card_id)
        sweep.register(card_id)
    return failed


def sweep_deferred(scheduler) -> list:
    """One deferred re-check tick on the scheduler's poll loop.

    No-op (no store reads) when nothing is registered, so the sweep
    costs nothing on a clean board. A broken sweep is logged and
    swallowed — it must never kill the scheduler loop.
    """
    sweep = getattr(scheduler, "_recovery_sweep", None)
    if sweep is None or not sweep.deferred_ids:
        return []
    try:
        return sweep.sweep()
    except Exception:  # noqa: BLE001 - the scheduler must stay alive
        logger.warning("recovery sweep failed", exc_info=True)
        return []
