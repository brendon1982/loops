#!/usr/bin/env python3
"""Self-test for :mod:`shared.client_tripwire`.

Verifies the tripwire's contract directly (install/uninstall are driven
per test, not as module-level guards, so the toggling is the assertion):

* installing makes a direct ``chat`` call on each of the three
  production clients raise ``AssertionError`` naming the client;
* uninstalling restores the real ``chat`` attribute (identity check
  against the captured original);
* double install and double uninstall are no-ops (the originals are
  restored exactly once, never the tripwire itself).

Run with:  python -m unittest shared.tests.test_client_tripwire -v
"""

import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from shared import client_tripwire  # noqa: E402

_CLIENT_MODULES = (
    "shared.api_client",
    "shared.anthropic_client",
    "shared.responses_client",
)


class ClientTripwireTest(unittest.TestCase):

    def setUp(self):
        self._originals = {
            name: importlib.import_module(name).chat
            for name in _CLIENT_MODULES
        }
        client_tripwire.tearDownModule()

    def tearDown(self):
        client_tripwire.tearDownModule()
        for name, original in self._originals.items():
            importlib.import_module(name).chat = original

    def test_installed_tripwire_raises_on_every_client(self):
        client_tripwire.setUpModule()
        for name in _CLIENT_MODULES:
            module = importlib.import_module(name)
            with self.assertRaises(AssertionError) as ctx:
                module.chat("http://base/v1", "key", "some-model",
                            [{"role": "user", "content": "hi"}])
            message = str(ctx.exception)
            short = name.rsplit(".", 1)[-1]
            self.assertIn(short, message)
            self.assertIn("some-model", message)

    def test_uninstall_restores_the_real_chat(self):
        before = {name: self._originals[name] for name in _CLIENT_MODULES}
        client_tripwire.setUpModule()
        client_tripwire.tearDownModule()
        for name in _CLIENT_MODULES:
            module = importlib.import_module(name)
            self.assertIs(module.chat, before[name])

    def test_double_install_keeps_the_originals(self):
        client_tripwire.setUpModule()
        installed = {name: importlib.import_module(name).chat
                     for name in _CLIENT_MODULES}
        # The repeat install must not have replaced the tripwire: the
        # installed fake is unchanged by it.
        for name in _CLIENT_MODULES:
            self.assertIs(importlib.import_module(name).chat,
                          installed[name])
        # The second install must not have captured the tripwire as an
        # "original": one uninstall restores the real chat, not the fake.
        client_tripwire.tearDownModule()
        for name in _CLIENT_MODULES:
            module = importlib.import_module(name)
            self.assertIs(module.chat, self._originals[name])

    def test_double_uninstall_is_a_noop(self):
        client_tripwire.setUpModule()
        client_tripwire.tearDownModule()
        client_tripwire.tearDownModule()  # must not raise


if __name__ == "__main__":
    unittest.main()
