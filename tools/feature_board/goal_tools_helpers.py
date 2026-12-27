"""Shared fixtures for the per-area goal-tool test modules.

Split out of ``test_goal_tools.py`` (same pattern as
``ralphman/tests/chat_engine_helpers.py``): the base test case and the
fake scheduler boundary are shared by the core-tool, stop, and
registry-dispatch test modules.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.support.db_template import (  # noqa: E402
    BoardToolTemplateMixin,
    ShellDetectionMixin,
)
from tools.chat_support.chat_registry import execute_tool  # noqa: E402


class GoalToolTestCase(BoardToolTemplateMixin, ShellDetectionMixin, unittest.TestCase):
    """Base case: a real BoardStore in a temp workspace."""

    # setUp/tearDown come from the shared template harness
    # (tools/support/db_template.py): one pre-migrated template per class, one
    # copy per test; shell/kind are detected once per class.

    def dispatch(self, name, arguments, execute=None):
        return (execute or execute_tool)(
            name,
            arguments,
            workspace=self.workspace,
            shell=self.shell,
            shell_kind=self.kind,
            timeout=30,
            max_output=8000,
            board_path=self.board_path,
        )


class FakeScheduler:
    """Test double for the scheduler boundary (never the real one)."""

    def __init__(self, running=True, current_card_id=None, stop_result=True):
        self.is_running = running
        self.current_card_id = current_card_id
        self._stop_result = stop_result
        self.stop_calls = 0

    def stop_current(self):
        self.stop_calls += 1
        return self._stop_result


class FakeStore:
    """Recording double for the board store boundary.

    ``create_card`` / ``create_feature`` record their keyword
    arguments (the tests assert the ``chat_id`` the tool forwarded)
    and return a minimal record dict.
    """

    def __init__(self, card=None, feature=None):
        self.card_kwargs = None
        self.feature_kwargs = None
        self._card = card or {"id": "card-1", "goal_db": None}
        self._feature = feature or {"id": "feature-1"}

    def create_card(self, title, **kwargs):
        self.card_kwargs = {"title": title, **kwargs}
        return self._card

    def create_feature(self, title, **kwargs):
        self.feature_kwargs = {"title": title, **kwargs}
        return self._feature
