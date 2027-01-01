#!/usr/bin/env python3
"""Shared test base for the registry store test modules.

Split out of ``test_registry_store.py`` (split by cohesion, same
pattern as ``chat_engine_helpers.py`` / ``scheduler_helpers.py``).
The registry store is constructed directly against a per-test temp-dir
database with the test-only ``journal_mode="OFF"`` seam; port
resolution is driven by an injected permissive fake probe so the
assertions never depend on the machine's port usage.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from ralphman.shared.testing import FakeClock  # noqa: E402

from ralphman.registry import defaults as registry_defaults  # noqa: E402
from ralphman.registry.store import (  # noqa: E402
    DEFAULT_DB_FILENAME,
    RegistryStore,
)


class RegistryStoreTestCase(unittest.TestCase):
    """Shared temp-dir registry database lifecycle."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="ralphman-registry-test-")
        self.db_path = os.path.join(self.tmpdir, DEFAULT_DB_FILENAME)
        self.clock = FakeClock(1000.0)
        self.store = RegistryStore(self.db_path, journal_mode="OFF",
                                   clock=self.clock)
        # Port resolution in these tests is about the registry scan,
        # not the OS probe: inject a permissive fake probe so the
        # assertions never depend on the machine's port usage.
        self._orig_probe = registry_defaults.probe_port_free
        registry_defaults.probe_port_free = lambda port: True

    def tearDown(self):
        registry_defaults.probe_port_free = self._orig_probe
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _entry(self, **overrides):
        """Create a registry entry with sensible defaults."""
        values = {
            "name": "alpha",
            "workspace_directory": os.path.join(self.tmpdir, "alpha"),
            "data_dir": os.path.join(self.tmpdir, "alpha-data"),
            "port": 8100,
        }
        values.update(overrides)
        return self.store.create_entry(**values)
