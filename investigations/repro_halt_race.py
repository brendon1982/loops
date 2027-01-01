#!/usr/bin/env python3
"""Instrumented reproduction of the halt-lift race in
``test_coordinator_scheduling.SchedulerIntegrationTest::
test_failed_goal_halts_queue_until_flag_clears``.

Runs the exact test scenario N times in-process, timestamping every
gate of the chain:

    t0        move_card(card1, "todo") returns (halt-lift trigger)
    t_flag    needs_attention cleared (coordinator refresh pass)
    t_pick    scheduler picks card2 (loop_runner called for card2)
    t_done    card2 column == "done" (the test's wait_for predicate)

and reports the per-phase latency distribution plus the total t_done-t0.
Run with ``--load N`` to spawn N CPU-burner processes first, simulating
the 32-worker parallel-suite contention.

Usage:
    python investigations/repro_halt_race.py [--runs N] [--load N]
"""

import argparse
import multiprocessing
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# nosemgrep: no-sys-path-mutation -- throwaway investigation harness predating the src-layout conversion; not worth churn on a dead script.
sys.path.insert(0, os.path.join(ROOT, "src"))  # nosemgrep: no-sys-path-mutation

import unittest  # noqa: E402

from ralphman.tests import coordinator_helpers  # noqa: E402,F401
from ralphman.tests.coordinator_helpers import FakeResult, Scheduler  # noqa: E402


def _burn(seconds: float) -> None:
    """Pure-CPU burn loop (no I/O) for the requested duration."""
    end = time.time() + seconds
    x = 0
    while time.time() < end:
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF


def run_once(index: int, marks: dict) -> bool:
    """One iteration of the failing test's scenario, with timestamps.

    Returns True when the scenario completed within the test's default
    5s wait_for window (i.e. the test would pass), False otherwise.
    """
    class _Case(coordinator_helpers.CoordinatorTestBase):
        def run_once(self):
            pass

    _Case.setUpClass()
    case = _Case("run_once")
    case.setUp()
    ok = True
    try:
        feature = case.make_feature()
        card1 = case.make_card(feature["id"], title="first card")
        card2 = case.make_card(feature["id"], title="second card")
        case.start_coordinator()
        calls = []
        picks = []  # every loop_runner entry: (t, card_id)

        def loop_runner(card, cancel_event):
            t = time.time()
            calls.append(card["id"])
            picks.append((t, card["id"]))
            if card["id"] == card1["id"]:
                marks.setdefault("t_pick1", t)
                return FakeResult("failed", error="boom")
            marks.setdefault("t_pick2", t)
            return FakeResult("complete")

        # Wrap the failure hook so its entry/exit is timestamped: the
        # hook-vs-user-move ordering is the prime suspect.
        orig_failed = case.coordinator.on_card_failed

        def traced_on_card_failed(card):
            marks.setdefault("hook_enter", []).append(time.time())
            orig_failed(card)
            marks.setdefault("hook_exit", []).append(time.time())

        case.coordinator.on_card_failed = traced_on_card_failed

        # Wrap the store's flag writes so every needs_attention
        # transition is timestamped with its caller.
        orig_update_feature = case.store.update_feature

        def traced_update_feature(feature_id, **kwargs):
            if "needs_attention" in kwargs:
                marks.setdefault("flag_writes", []).append(
                    (time.time(), kwargs["needs_attention"],
                     threading.current_thread().name))
            return orig_update_feature(feature_id, **kwargs)

        case.store.update_feature = traced_update_feature

        # Wrap move_card so every card move is timestamped with its
        # caller thread.
        orig_move_card = case.store.move_card

        def traced_move_card(card_id, column, **kwargs):
            marks.setdefault("moves", []).append(
                (time.time(), card_id[:8], column,
                 kwargs.get("reason"),
                 threading.current_thread().name))
            return orig_move_card(card_id, column, **kwargs)

        case.store.move_card = traced_move_card

        scheduler = Scheduler(
            case.store, loop_runner, poll_interval=0.01,
            eligibility=case.coordinator.card_eligible,
            order_key=case.coordinator.feature_order_key,
            on_card_done=case.coordinator.on_card_done,
            on_card_failed=case.coordinator.on_card_failed)
        # Wrap the scheduler's pick so the full observed state at
        # pick instant is captured: todo column (positions), flag,
        # and the order keys the min() actually compared.
        orig_next_todo = scheduler._next_todo_card

        def traced_next_todo():
            # Replicate the pick decision with the *same* snapshot the
            # real _next_todo_card used: read the todo column once,
            # then compute eligibility + order keys from that snapshot
            # (mirroring the real code's per-card hook calls).
            todo = case.store.list_cards_by_column().get("todo", [])
            card = orig_next_todo()
            if card is not None:
                marks.setdefault("picks", []).append((
                    time.time(), card["id"][:8], card["position"],
                    case.store.get_feature(feature["id"])[
                        "needs_attention"],
                    [(c["id"][:8], c["position"]) for c in todo],
                    [case.coordinator.feature_order_key(c)
                     for c in todo],
                    [case.coordinator.card_eligible(c) for c in todo],
                    [c["id"][:8] for c in
                     case.store.blocked_cards()],
                    # The real min() over the eligible list, with the
                    # keys the real _order_key wrapper computed:
                    [(c["id"][:8], scheduler._order_key(c))
                     for c in todo
                     if c["id"] not in {b["id"] for b in
                                        case.store.blocked_cards()}],
                    # The card dict the real min() saw (its position
                    # as read inside the pick, not re-read here):
                    [(c["id"][:8], c["position"], c["column"])
                     for c in todo],
                    # The card dict the real min() actually returned
                    # (full record, to catch a stale-position pick):
                    {"id": card["id"][:8], "position": card["position"],
                     "column": card["column"],
                     "updated": card["updated"]},
                    # The order_key hook's own view of the picked
                    # card (feature position re-read per card):
                    case.coordinator.feature_order_key(card),
                    # The feature row the hook saw:
                    case.store.get_feature(feature["id"])))
            return card

        scheduler._next_todo_card = traced_next_todo

        scheduler.start()
        try:
            assert case.wait_for(
                lambda: case.store.get_card(card1["id"])["column"]
                == "failed"), "card1 never failed"
            assert case.wait_for(
                lambda: case.store.get_feature(feature["id"])
                ["needs_attention"] == 1), "flag never set"
            time.sleep(0.2)
            assert calls == [card1["id"]], "halt did not hold"
            assert case.store.get_card(card2["id"])["column"] == "todo"

            t0 = time.time()
            case.store.move_card(card1["id"], "todo", reason="user")
            marks["t0"] = t0
            marks["t_move"] = time.time()

            # Poll the gates directly (not via wait_for) so every
            # transition is timestamped even when the window expires.
            # The window is widened far beyond the test's 5s so the
            # instrumentation can measure the tail instead of just
            # recording its expiry.
            deadline = t0 + 30.0
            while time.time() < deadline:
                if "t_flag" not in marks and not case.store.get_feature(
                        feature["id"])["needs_attention"]:
                    marks["t_flag"] = time.time()
                if "t_pick2" not in marks and card2["id"] in calls[1:]:
                    pass  # t_pick2 stamped inside loop_runner
                col = case.store.get_card(card2["id"])["column"]
                if "t_done" not in marks and col == "done":
                    marks["t_done"] = time.time()
                if "t_done" in marks:
                    break
                if "t_stall" not in marks and time.time() - t0 > 5.0:
                    marks["t_stall"] = (
                        time.time(), col, list(calls),
                        case.store.get_card(card1["id"])["column"],
                        case.store.get_feature(feature["id"])[
                            "needs_attention"],
                        scheduler.current_card_id,
                        scheduler.is_running,
                        case.store.get_card(card1["id"])["position"],
                        case.store.get_card(card2["id"])["position"],
                        case.store.list_cards_by_column().get("todo", []),
                        case.store.list_features(),
                        case.store.list_pipeline_runs(feature["id"]),
                        case.store.get_card(card1["id"])["updated"],
                        case.store.get_feature(feature["id"])["updated"],
                        list(picks),
                        list(marks.get("hook_enter", [])),
                        list(marks.get("hook_exit", [])),
                        marks.get("t_move"),
                        list(marks.get("flag_writes", [])),
                        list(marks.get("moves", [])),
                        list(marks.get("picks", [])))
                time.sleep(0.005)
            ok = "t_done" in marks and marks.get("t_done", 0) - t0 < 5.0
        finally:
            scheduler.stop()
        if calls[:2] != [card1["id"], card2["id"]]:
            print("run %d: call order wrong: calls=%r marks=%r" % (
                index, calls, marks))
            ok = False
        if "t_stall" in marks:
            stall = marks["t_stall"]
            print("run %d: STALL >5s: elapsed=%.1f card2col=%r calls=%r "
                  "card1col=%r flag=%r cur_card=%r sched_running=%r "
                  "pos1=%r pos2=%r" % (
                      index, stall[0] - t0, stall[1], stall[2], stall[3],
                      stall[4], stall[5], stall[6], stall[7], stall[8]))
            print("   todo column at stall: %r" % (
                [(c["id"][:8], c["position"]) for c in stall[9]],))
            print("   features at stall: %r" % (
                [(f["id"][:8], f["status"], f["needs_attention"],
                  f["position"]) for f in stall[10]],))
            print("   pipeline runs at stall: %r" % (
                [(r["status"], r["id"][:8]) for r in stall[11]],))
            print("   card1.updated=%r feature.updated=%r (t0=%.3f)" % (
                stall[12], stall[13], t0))
            print("   picks (t, card): %r" % (
                [(round(t - t0, 3), c[:8]) for t, c in stall[14]],))
            print("   hook_enter: %r" % (
                [round(t - t0, 3) for t in stall[15]],))
            print("   hook_exit:  %r" % (
                [round(t - t0, 3) for t in stall[16]],))
            print("   t_move=%.3f" % (stall[17] - t0,))
            print("   flag_writes (t, val, thread): %r" % (
                [(round(t - t0, 3), v, th) for t, v, th in stall[18]],))
            print("   moves (t, card, col, reason, thread): %r" % (
                [(round(t - t0, 3), c, col, r, th)
                 for t, c, col, r, th in stall[19]],))
            print("   picks (t, picked_id, picked_pos, flag, todo, "
                  "order_keys):")
            for (t, pid, ppos, flag, todo, keys, elig, blocked, realmin,
                 snap, picked_rec, hook_key, feat) in stall[20]:
                print("     t=%.3f picked=%s pos=%s flag=%s todo=%r "
                      "keys=%r elig=%r blocked=%r realmin=%r snap=%r "
                      "picked_rec=%r hook_key=%r feat=%r" % (
                          t - t0, pid, ppos, flag, todo, keys, elig,
                          blocked, realmin, snap, picked_rec, hook_key,
                          (feat["position"], feat["needs_attention"],
                           feat["updated"])))
    except AssertionError as exc:
        print("run %d: ASSERTION FAILED: %s" % (index, exc))
        ok = False
    finally:
        case.tearDown()
        _Case.tearDownClass()
    return ok


def pct(values, p):
    if not values:
        return float("nan")
    values = sorted(values)
    k = min(len(values) - 1, int(p / 100.0 * (len(values) - 1)))
    return values[k]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--load", type=int, default=0,
                        help="number of CPU-burner processes to run "
                             "alongside (simulated suite contention)")
    args = parser.parse_args()

    burners = []
    if args.load:
        for _ in range(args.load):
            p = multiprocessing.Process(target=_burn,
                                        args=(args.runs * 60.0,),
                                        daemon=True)
            p.start()
            burners.append(p)

    results = []
    for i in range(args.runs):
        marks = {}
        ok = run_once(i, marks)
        results.append((ok, marks))
        total = (marks.get("t_done", float("nan"))
                 - marks.get("t0", float("nan")))
        print("run %2d: %s  total=%.3fs  flag=%.3fs  pick2=%.3fs" % (
            i, "PASS" if ok else "FAIL", total,
            marks.get("t_flag", float("nan")) - marks.get("t0", float("nan")),
            marks.get("t_pick2", float("nan")) - marks.get("t0",
                                                           float("nan"))))

    totals = [m["t_done"] - m["t0"] for ok, m in results if ok]
    flags = [m["t_flag"] - m["t0"] for ok, m in results if "t_flag" in m]
    picks = [m["t_pick2"] - m["t0"] for ok, m in results
             if "t_pick2" in m]
    fails = sum(1 for ok, _ in results if not ok)
    print("\n== summary ==")
    print("runs=%d failures=%d" % (args.runs, fails))
    for name, vals in (("total", totals), ("flag-clear", flags),
                       ("pick2", picks)):
        if vals:
            print("%-10s n=%d  p50=%.3f  p90=%.3f  max=%.3f" % (
                name, len(vals), pct(vals, 50), pct(vals, 90), max(vals)))

    for p in burners:
        p.terminate()


if __name__ == "__main__":
    main()
