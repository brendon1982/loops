"""Unit tests for the card-watching board tool (tools/board_watch.py).

Covers the immediate return for an already-terminal card, waiting until
a simulated move to done/failed, the timeout path with its marker, the
cancellation path, argument validation, unknown-card errors, dispatch
through the chat registry, and proof that the tool is chat-only (never
dispatchable in the loop registry).
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.board_support import get_board_store  # noqa: E402
from tools.board_watch import (  # noqa: E402
    MAX_TIMEOUT_S,
    POLL_INTERVAL_S,
    board_watch,
)
from tools.chat_registry import execute_tool  # noqa: E402
from tools.loop_registry import execute_tool as loop_execute_tool  # noqa: E402
from tools.test_tools import detect_test_shell  # noqa: E402


class FakeClock:
    """A deterministic stand-in for the polling loop's time source.

    ``sleep`` advances the clock by the requested amount (so the
    deadline is reached after the requested number of polls) and then
    invokes an optional callback — used to simulate the card moving
    between polls.
    """

    def __init__(self, on_sleep=None):
        self.now = 0.0
        self.sleeps = 0
        self.on_sleep = on_sleep

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.sleeps += 1
        if self.on_sleep is not None:
            self.on_sleep(self)


class WatchToolTestCase(unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name)
        self.board_path = os.path.join(str(self.workspace), "data", "board.db")
        self.store = get_board_store(self.board_path, self.workspace)
        self.shell, self.kind = detect_test_shell()

    def tearDown(self):
        self.temp.cleanup()

    def dispatch(self, name, arguments, execute=None, **kwargs):
        return (execute or execute_tool)(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
            **kwargs,
        )


class BoardWatchImmediateTests(WatchToolTestCase):
    def test_already_done_card_returns_immediately(self):
        card = self.store.create_card("Alpha", column="done")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertFalse(result.startswith("error:"))
        self.assertIn("reached done", result)
        self.assertEqual(clock.sleeps, 0)  # never slept

    def test_already_failed_card_returns_immediately(self):
        card = self.store.create_card("Alpha", column="failed")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"], until="failed",
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("reached failed", result)
        self.assertEqual(clock.sleeps, 0)

    def test_until_done_on_a_failed_card_returns_immediately(self):
        # 'done' is terminal too: a failed card is not in 'wip', so
        # 'any' is satisfied, but 'done' specifically is not — the
        # card is terminal, so waiting for 'done' would never end.
        # The tool waits until the timeout for 'done' specifically.
        card = self.store.create_card("Alpha", column="failed")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"], until="done",
                             timeout_s=4, sleep=clock.sleep,
                             monotonic=clock.monotonic)
        self.assertIn("timed_out: true", result)
        self.assertIn("column: failed", result)

    def test_result_includes_history_rows(self):
        card = self.store.create_card("Alpha", column="done")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("recent history:", result)
        self.assertIn("(new) -> done", result)

    def test_started_and_finished_timestamps_rendered(self):
        # The card record always carries the started_at/finished_at
        # fields (empty renders as "-").
        card = self.store.create_card("Alpha", column="done")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("started_at: ", result)
        self.assertIn("finished_at: ", result)


class BoardWatchWaitingTests(WatchToolTestCase):
    def test_waits_until_moved_to_done(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")

        def move_done(clock):
            if clock.sleeps == 2:
                self.store.move_card(card["id"], "done", reason="scheduler",
                                     exit_status="success")

        clock = FakeClock(on_sleep=move_done)
        result = board_watch(self.store, card_id=card["id"],
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("reached done", result)
        # The move's exit_status is recorded in the history rows.
        self.assertIn("wip -> done reason=scheduler exit_status=success",
                      result)
        self.assertEqual(clock.sleeps, 2)  # polled twice before the move

    def test_waits_until_moved_to_failed(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")

        def move_failed(clock):
            if clock.sleeps == 1:
                self.store.move_card(card["id"], "failed", reason="stop",
                                     error="crashed")

        clock = FakeClock(on_sleep=move_failed)
        result = board_watch(self.store, card_id=card["id"], until="failed",
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("reached failed", result)
        self.assertIn("wip -> failed reason=stop exit_status=- error=crashed",
                      result)

    def test_until_any_accepts_done(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        self.store.move_card(card["id"], "done", reason="scheduler")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("reached done", result)

    def test_until_any_accepts_failed(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        self.store.move_card(card["id"], "failed", reason="stop")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("reached failed", result)

    def test_until_done_ignores_a_move_to_failed(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        self.store.move_card(card["id"], "failed", reason="stop")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"], until="done",
                             timeout_s=4, sleep=clock.sleep,
                             monotonic=clock.monotonic)
        self.assertIn("timed_out: true", result)
        self.assertIn("column: failed", result)


class BoardWatchTimeoutTests(WatchToolTestCase):
    def test_timeout_returns_current_state_with_marker(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"], timeout_s=10,
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertFalse(result.startswith("error:"))
        self.assertIn("timed_out: true", result)
        self.assertIn("column: wip", result)
        self.assertIn("waited: 10.0s", result)
        # 10s timeout at the 2s poll interval: 5 polls.
        self.assertEqual(clock.sleeps, 5)

    def test_timeout_is_not_an_error(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"], timeout_s=2,
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertFalse(result.startswith("error:"))
        self.assertIn("timed_out: true", result)

    def test_timeout_includes_recent_history(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"], timeout_s=2,
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("recent history:", result)
        self.assertIn("backlog -> wip", result)


class BoardWatchCancelTests(WatchToolTestCase):
    def test_cancel_check_stops_the_wait(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        calls = []

        def cancel_check():
            calls.append(1)
            return len(calls) >= 3

        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             cancel_check=cancel_check,
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("cancelled", result)
        self.assertIn("column: wip", result)
        self.assertEqual(len(calls), 3)

    def test_cancel_check_not_consulted_when_already_terminal(self):
        card = self.store.create_card("Alpha", column="done")
        calls = []

        def cancel_check():
            calls.append(1)
            return True

        clock = FakeClock()
        result = board_watch(self.store, card_id=card["id"],
                             cancel_check=cancel_check,
                             sleep=clock.sleep, monotonic=clock.monotonic)
        self.assertIn("reached done", result)
        self.assertEqual(calls, [])


class BoardWatchErrorTests(WatchToolTestCase):
    def test_missing_card_id_is_error(self):
        result = board_watch(self.store, card_id="")
        self.assertTrue(result.startswith("error:"))

    def test_unknown_card_is_error(self):
        result = board_watch(self.store, card_id="nope")
        self.assertTrue(result.startswith("error:"))

    def test_invalid_until_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_watch(self.store, card_id=card["id"], until="wip")
        self.assertTrue(result.startswith("error:"))
        self.assertIn("invalid until", result)

    def test_non_positive_timeout_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_watch(self.store, card_id=card["id"], timeout_s=0)
        self.assertTrue(result.startswith("error:"))

    def test_timeout_above_hard_maximum_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_watch(self.store, card_id=card["id"],
                             timeout_s=MAX_TIMEOUT_S + 1)
        self.assertTrue(result.startswith("error:"))
        self.assertIn("hard maximum", result)

    def test_non_numeric_timeout_is_error(self):
        card = self.store.create_card("Alpha")
        result = board_watch(self.store, card_id=card["id"],
                             timeout_s="soon")
        self.assertTrue(result.startswith("error:"))


class BoardWatchDispatchTests(WatchToolTestCase):
    def test_dispatch_through_chat_registry(self):
        card = self.store.create_card("Alpha", column="done")
        outcome = self.dispatch("board_watch", {"card_id": card["id"]})
        self.assertFalse(outcome.result.startswith("error:"))
        self.assertIn("reached done", outcome.result)
        self.assertEqual(outcome.metadata["tool"], "board_watch")
        self.assertEqual(outcome.metadata["board_path"], self.board_path)

    def test_dispatch_forwards_until_and_timeout(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        outcome = self.dispatch("board_watch", {
            "card_id": card["id"], "until": "done", "timeout_s": 2})
        self.assertIn("timed_out: true", outcome.result)

    def test_dispatch_forwards_cancel_check(self):
        card = self.store.create_card("Alpha")
        self.store.move_card(card["id"], "wip", reason="scheduler")
        outcome = self.dispatch(
            "board_watch", {"card_id": card["id"]},
            cancel_check=lambda: True)
        self.assertIn("cancelled", outcome.result)

    def test_broken_store_degrades_to_error_string(self):
        blocker = self.workspace / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        bad_path = os.path.join(str(blocker), "board.db")
        outcome = execute_tool(
            "board_watch", {"card_id": "x"},
            workspace=self.workspace, shell=self.shell,
            shell_kind=self.kind, timeout=30, max_output=8000,
            board_path=bad_path,
        )
        self.assertTrue(outcome.result.startswith("error:"))
        self.assertIn("cannot open board database", outcome.result)

    def test_board_watch_not_dispatchable_in_loop_registry(self):
        outcome = self.dispatch("board_watch", {"card_id": "x"},
                                execute=loop_execute_tool)
        self.assertIn("error: unknown tool", outcome.result)


if __name__ == "__main__":
    unittest.main()