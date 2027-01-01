#!/usr/bin/env python3
"""Tests for the ralphman.migrations registry mechanics.

Covers the ``Migration``/``Schema`` value objects and the
``SchemaRegistry`` (register/get, default registry roundtrip).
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
from ralphman.migrations import (
    Migration,
    Schema,
    SchemaRegistry,
)


class MigrationTests(unittest.TestCase):
    def test_migration_requires_positive_int_version(self):
        with self.assertRaises(ValueError):
            Migration(0, "zero", lambda conn: None)
        with self.assertRaises(TypeError):
            Migration("1", "string version", lambda conn: None)
        with self.assertRaises(TypeError):
            Migration(1, "not callable", "nope")

    def test_schema_rejects_duplicate_versions(self):
        with self.assertRaises(ValueError):
            Schema("dup", [Migration(1, "a", lambda c: None),
                           Migration(1, "b", lambda c: None)])

    def test_schema_sorts_by_version(self):
        schema = Schema("sorted", [Migration(2, "b", lambda c: None),
                                   Migration(1, "a", lambda c: None)])
        self.assertEqual([m.version for m in schema.migrations], [1, 2])
        self.assertEqual(schema.latest_version, 2)

    def test_empty_schema_latest_version_is_zero(self):
        self.assertEqual(Schema("empty", []).latest_version, 0)


class RegistryTests(unittest.TestCase):
    def test_register_and_get(self):
        reg = SchemaRegistry()
        schema = Schema("demo", [Migration(1, "a", lambda c: None)])
        reg.register(schema)
        self.assertIs(reg.get("demo"), schema)
        self.assertEqual(reg.names(), ["demo"])

    def test_get_unknown_raises(self):
        reg = SchemaRegistry()
        with self.assertRaises(KeyError):
            reg.get("nope")

    def test_default_registry_roundtrip(self):
        schema = Schema("registry-test-schema",
                        [Migration(1, "a", lambda c: None)])
        migrations.register(schema)
        try:
            self.assertIs(migrations.get_schema("registry-test-schema"), schema)
        finally:
            migrations.default_registry._schemas.pop("registry-test-schema", None)


if __name__ == "__main__":
    unittest.main()
