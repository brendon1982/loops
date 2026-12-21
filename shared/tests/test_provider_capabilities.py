"""Tests for ``shared.provider_capabilities``: the hard-coded table.

Pure lookups: no HTTP, no filesystem — but the shared network guard is
installed anyway per suite discipline.
"""

import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

# Allow running this module directly
# (`python shared/tests/test_provider_capabilities.py`) as well as
# via discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401

from shared.provider_capabilities import (
    CONSERVATIVE_CAPABILITIES,
    ProviderCapabilities,
    capabilities_for,
)


class CapabilitiesForTests(unittest.TestCase):
    def test_anthropic_supports_tool_result_images(self):
        caps = capabilities_for("anthropic")
        self.assertTrue(caps.tool_result_images)

    def test_openai_compatible_does_not(self):
        caps = capabilities_for("openai-compatible")
        self.assertFalse(caps.tool_result_images)

    def test_openai_responses_supports_tool_result_images(self):
        # Spike-verified: the Responses API carries images in
        # ``function_call_output`` content arrays.
        caps = capabilities_for("openai-responses")
        self.assertTrue(caps.tool_result_images)

    def test_unknown_provider_is_conservative(self):
        caps = capabilities_for("some-future-dialect")
        self.assertIs(caps, CONSERVATIVE_CAPABILITIES)
        self.assertFalse(caps.tool_result_images)

    def test_missing_and_empty_provider_are_conservative(self):
        for provider in (None, "", "   "):
            with self.subTest(provider=provider):
                self.assertIs(capabilities_for(provider),
                              CONSERVATIVE_CAPABILITIES)

    def test_lookup_is_case_and_whitespace_insensitive(self):
        self.assertTrue(capabilities_for("Anthropic").tool_result_images)
        self.assertTrue(capabilities_for("  anthropic\n").tool_result_images)

    def test_conservative_has_every_capability_false(self):
        """The conservative default turns off every capability in the
        dataclass, present and future."""
        caps = CONSERVATIVE_CAPABILITIES
        for field in caps.__dataclass_fields__:
            self.assertFalse(getattr(caps, field),
                             f"conservative set must keep {field} False")

    def test_capabilities_are_frozen(self):
        caps = capabilities_for("anthropic")
        with self.assertRaises(FrozenInstanceError):
            caps.tool_result_images = False

    def test_no_probing_no_network(self):
        """The lookup is a plain table hit: repeated calls for the same
        provider return the same frozen object (nothing is resolved or
        fetched per call)."""
        self.assertIs(capabilities_for("anthropic"),
                      capabilities_for("anthropic"))


if __name__ == "__main__":
    unittest.main()
