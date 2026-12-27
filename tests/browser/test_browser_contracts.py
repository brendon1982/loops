"""Contract tests for the ``ralphman.browser`` package skeleton.

Covers the rules the browser tool surface must hold:

* the :class:`~ralphman.browser.types.ToolResult` envelope always
  carries the lease id and remaining-TTL fields;
* the expired-lease error matches the prescribed remedy text;
* the pool-exhausted error is flagged retryable;
* releasing with no lease is a no-op success (contract level: the
  success envelope carries a zero remaining TTL).

The tools themselves are signatures only at this stage, so their
behavioural assertions are made against the contract constructors in
:mod:`ralphman.browser.types`. The tests are pure data checks: no
network, no filesystem, no database.
"""

import sys
import unittest
from pathlib import Path

# Allow running this module directly as well as via discovery from the
# repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from ralphman.browser import (  # noqa: E402
    DEFAULT_LEASE_TTL_SECONDS,
    LEASE_EXPIRED_ERROR,
    BrowserLease,
    ToolResult,
    browser_click,
    browser_click_at,
    browser_drag,
    browser_navigate,
    browser_release,
    browser_scroll,
    browser_status,
    lease_expired_error,
    pool_exhausted_error,
)


class EnvelopeCarriesLeaseAndTtlTests(unittest.TestCase):
    """Every tool result envelope carries lease id + TTL fields."""

    def test_success_envelope_has_lease_id_and_ttl(self):
        result = ToolResult(
            ok=True,
            content="loaded https://example.com",
            lease_id="lease-1",
            ttl_remaining_seconds=299.5,
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.lease_id, "lease-1")
        self.assertEqual(result.ttl_remaining_seconds, 299.5)
        self.assertIsNone(result.error)

    def test_error_envelope_still_has_ttl_field(self):
        """Error envelopes keep the same shape: fields exist even when
        the call never reached a live lease."""
        result = pool_exhausted_error(3)
        self.assertFalse(result.ok)
        # The fields are present on every envelope; their values may be
        # None when no lease is involved.
        self.assertTrue(hasattr(result, "lease_id"))
        self.assertTrue(hasattr(result, "ttl_remaining_seconds"))

    def test_envelope_fields_have_defaults(self):
        result = ToolResult(ok=True, content="nothing to do")
        self.assertIsNone(result.lease_id)
        self.assertIsNone(result.ttl_remaining_seconds)
        self.assertIsNone(result.error)
        self.assertFalse(result.retryable)


class LeaseExpiryErrorTests(unittest.TestCase):
    """The expired-lease error text matches the prescribed remedy."""

    def test_error_text_is_the_prescribed_remedy(self):
        result = lease_expired_error()
        self.assertFalse(result.ok)
        self.assertEqual(
            LEASE_EXPIRED_ERROR,
            "lease expired — call browser_navigate to start a new session",
        )
        self.assertIn("lease expired", result.error)
        self.assertIn("browser_navigate", result.error)
        self.assertIn("new session", result.error)
        # The remedy is textual, not a retry: the agent must start a
        # fresh session, not repeat the failed call.
        self.assertFalse(result.retryable)

    def test_error_carries_lease_id_when_known(self):
        result = lease_expired_error("lease-42")
        self.assertEqual(result.lease_id, "lease-42")
        self.assertIn("lease-42", result.error)

    def test_expired_lease_reports_zero_ttl(self):
        result = lease_expired_error()
        self.assertEqual(result.ttl_remaining_seconds, 0.0)


class PoolExhaustedErrorTests(unittest.TestCase):
    """Pool exhaustion is reported as retryable with the active count."""

    def test_error_is_retryable(self):
        result = pool_exhausted_error(2)
        self.assertFalse(result.ok)
        self.assertTrue(result.retryable)

    def test_error_message_reports_active_lease_count(self):
        result = pool_exhausted_error(5)
        self.assertIn("pool exhausted", result.error)
        self.assertIn("5", result.error)
        self.assertIn("retry", result.error)

    def test_error_message_format(self):
        result = pool_exhausted_error(3)
        self.assertEqual(result.error, "pool exhausted, 3 leases active, retry shortly")
        self.assertEqual(result.content, result.error)


class ReleaseWithoutLeaseTests(unittest.TestCase):
    """Release with no lease is a no-op success at the contract level."""

    def test_release_noop_success_envelope(self):
        """The contract (per the browser_release docstring) prescribes an
        ``ok`` envelope with zero remaining TTL when there is nothing to
        release; the skeleton encodes that envelope shape here."""
        result = ToolResult(
            ok=True,
            content="no active lease; nothing to release",
            lease_id=None,
            ttl_remaining_seconds=0.0,
        )
        self.assertTrue(result.ok)
        self.assertIsNone(result.error)
        self.assertEqual(result.ttl_remaining_seconds, 0.0)

    def test_release_without_lease_is_noop_success_envelope(self):
        """The module-level wrapper reaches the session layer: with no
        lease held, release is a no-op SUCCESS carrying zero TTL (the
        contract the skeleton previously encoded as a placeholder error)."""
        result = browser_release()
        self.assertTrue(result.ok)
        self.assertIn("nothing to release", result.content)
        self.assertIsNone(result.lease_id)
        self.assertIsNone(result.error)
        self.assertEqual(result.ttl_remaining_seconds, 0.0)

    def test_tools_no_longer_raise_not_implemented(self):
        """The tools are implemented: no call may raise the old
        placeholder error. Read-only tools answer through the envelope;
        lease-requiring tools answer through the envelope or reach the
        real session layer -- but never crash with a placeholder."""
        status = browser_status()
        self.assertTrue(status.ok)  # read-only: reports "no lease held"
        self.assertIn("no lease held", status.content)
        release = browser_release()
        self.assertTrue(release.ok)  # idempotent no-op success
        self.assertEqual(release.ttl_remaining_seconds, 0.0)
        # An action tool with no lease held answers with the prescribed
        # remedy error rather than crashing; navigating would reach the
        # real pool, so only the lease-requiring action tool is probed.
        click = browser_click("#nope")
        self.assertFalse(click.ok)
        self.assertIn("browser_navigate", click.error)
        # The coordinate-click action tool follows the same remedy.
        click_at = browser_click_at(10, 20)
        self.assertFalse(click_at.ok)
        self.assertIn("browser_navigate", click_at.error)
        # So does the coordinate-drag action tool.
        drag = browser_drag(10, 20, 30, 40)
        self.assertFalse(drag.ok)
        self.assertIn("browser_navigate", drag.error)
        # So does the wheel-scroll action tool.
        scroll = browser_scroll(0, 100)
        self.assertFalse(scroll.ok)
        self.assertIn("browser_navigate", scroll.error)


class BrowserLeaseTests(unittest.TestCase):
    """The lease record carries identity, ownership, and TTL fields."""

    def test_lease_fields(self):
        lease = BrowserLease(
            lease_id="lease-7",
            chat_id="chat-1",
            session_id="session-1",
            created_at=1000.0,
            expires_at=1000.0 + DEFAULT_LEASE_TTL_SECONDS,
        )
        self.assertEqual(lease.lease_id, "lease-7")
        self.assertEqual(lease.chat_id, "chat-1")
        self.assertEqual(lease.session_id, "session-1")
        self.assertIsNone(lease.context)
        self.assertIsNone(lease.page)

    def test_default_ttl(self):
        lease = BrowserLease(lease_id="lease-8")
        self.assertEqual(lease.ttl_seconds, DEFAULT_LEASE_TTL_SECONDS)


class PackageSurfaceTests(unittest.TestCase):
    """The package re-exports its public names."""

    def test_public_names_importable_from_package_root(self):
        import ralphman.browser as pkg

        for name in (
            "BrowserLease",
            "ToolResult",
            "lease_expired_error",
            "pool_exhausted_error",
            "browser_navigate",
            "browser_click",
            "browser_click_at",
            "browser_drag",
            "browser_scroll",
            "browser_resize",
            "browser_type",
            "browser_press_key",
            "browser_evaluate",
            "browser_screenshot",
            "browser_release",
            "browser_status",
        ):
            self.assertIn(name, pkg.__all__)
            self.assertTrue(hasattr(pkg, name), name)


if __name__ == "__main__":
    unittest.main()
