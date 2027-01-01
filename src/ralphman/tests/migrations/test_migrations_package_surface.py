#!/usr/bin/env python3
"""Tests for the ralphman.migrations package surface.

The package ``__init__`` must keep re-exporting the public API.
A future refactor that drops a name from ``ralphman.migrations``
should fail here rather than silently break importers.
"""

from __future__ import annotations

import os
import sys
import unittest

# Make the workspace root importable so ``from ralphman import ...``
# works no matter where the test runner is started from.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".."))

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "..", ".."))
from ralphman.shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from ralphman import migrations


class PackageSurfaceTests(unittest.TestCase):
    """The package ``__init__`` must keep re-exporting the public API.

    A future refactor that drops a name from ``ralphman.migrations``
    should fail here rather than silently break importers.
    """

    EXPECTED_EXPORTS = [
        "DEFAULT_TIMEOUT",
        "AheadOfCodeError",
        "Migration",
        "MigrationError",
        "MigrationFailure",
        "Schema",
        "SchemaRegistry",
        "add_column",
        "board_migrations",
        "chat_migrations",
        "connect",
        "create_index",
        "default_registry",
        "drop_column",
        "get_schema",
        "rebuild_table",
        "register",
        "registry",
        "rename_column",
        "rename_table",
        "migration",
    ]

    def test_all_names_present(self):
        for name in self.EXPECTED_EXPORTS:
            self.assertIn(name, migrations.__all__,
                          "%s missing from migrations.__all__" % name)
            self.assertTrue(hasattr(migrations, name),
                            "migrations.%s missing" % name)

    def test_reexports_are_the_core_and_helper_objects(self):
        # The re-exports must be the very same objects as in core.py /
        # helpers.py, not copies, so identity comparisons keep working.
        from ralphman.migrations import core as core_mod
        from ralphman.migrations import helpers as helpers_mod
        # ``default_registry`` is the package-level alias for the core
        # module's ``registry`` object; ``connect`` lives in helpers.
        aliases = {"default_registry": "registry",
                   "connect": "connect"}
        helper_names = {"add_column", "connect", "create_index",
                        "drop_column", "rebuild_table", "rename_column",
                        "rename_table"}
        for name in self.EXPECTED_EXPORTS:
            if name in ("board_migrations", "chat_migrations"):
                continue
            if name == "registry":
                # ``migrations.registry`` is the compatibility alias for
                # the core submodule; the default registry object is
                # ``migrations.default_registry``.
                self.assertIs(getattr(migrations, name), core_mod)
                continue
            if name in ("core", "helpers"):
                # The split submodules are re-exported as attributes.
                self.assertTrue(hasattr(migrations, name))
                continue
            source = aliases.get(name, name)
            mod = helpers_mod if name in helper_names else core_mod
            self.assertIs(getattr(migrations, name), getattr(mod, source),
                          "migrations.%s is not %s.%s" % (name, mod.__name__,
                                                          source))

    def test_schema_modules_registered_on_package_import(self):
        # Importing the package alone must register all four schemas.
        for schema_name in ("chats", "chat-messages", "board", "goal"):
            self.assertIsNotNone(migrations.get_schema(schema_name))


if __name__ == "__main__":
    unittest.main()
