#!/usr/bin/env python3
"""Schema registration tests for the board schemas
(ralphman/board_migrations.py).

Split out of the former ``test_board_migrations.py`` (goal: split by
area). The shared harness lives in ``board_migrations_helpers.py``.

Run with:  python -m unittest ralphman.tests.board.test_board_migrations_goal_registration -v
"""

import unittest

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

import sys
import os
from ralphman.tests.board_migrations_helpers import (  # noqa: F401
    migrations,
    board_migrations,
    get_schema,
)


class BoardSchemaRegistrationTests(unittest.TestCase):
    def test_schemas_are_registered(self):
        # Compare by name and version, not object identity: when
        # test_board.py runs first in the same process, its bare
        # ``import board_migrations`` loads a second copy of the module
        # under a different name, which re-registers its Schema objects
        # in the shared registry. The registered copy may therefore be
        # either module object; what matters is that the registry holds
        # a schema with the right name and latest version.
        board = migrations.get_schema("board")
        self.assertEqual(board.name, "board")
        self.assertEqual(board.latest_version, 29)
        goal = migrations.get_schema("goal")
        self.assertEqual(goal.name, "goal")
        self.assertEqual(goal.latest_version, 11)

    def test_board_schema_versions(self):
        self.assertEqual(board_migrations.BOARD_SCHEMA.latest_version, 29)

    def test_goal_schema_versions(self):
        self.assertEqual(board_migrations.GOAL_SCHEMA.latest_version, 11)


if __name__ == "__main__":
    unittest.main()
