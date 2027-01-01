"""Session/lease manager: bounded browser leases with chat ownership.

Design
------
The manager sits between the browser tools and the process pool
(:mod:`ralphman.browser.pool`). It turns a chat into a *lease*: a
bounded claim on one dedicated browser context for a window of time.

* **One context per lease, never shared** -- ``acquire`` takes a warm
  process from the pool and calls ``browser.new_context()`` on it, so
  every lease gets a fresh context. Cookies, storage, and cache set in
  one chat's context are invisible to every other chat: contexts are
  the isolation boundary, processes are merely the (reusable) host.
* **Sliding TTL** -- a lease lives for ``ttl_seconds`` (constructor
  default) measured from its last activity. Every tool activity calls
  :meth:`SessionManager.touch`, which resets the expiry, so an actively
  used session never lapses under the chat. The remaining TTL is
  exposed via :meth:`ttl_remaining` and feeds the ToolResult envelope.
* **Chat ownership** -- leases are bound to the ``chat_id`` that
  acquired them. :meth:`get` returns only that chat's lease; another
  chat can neither see nor release it. Acting on a lease by id through
  :meth:`require` under the wrong chat identity raises
  :class:`LeaseOwnershipError`.
* **Expiry** -- acting on a lapsed lease raises
  :class:`LeaseExpiredError`, which carries the prescribed expired-lease
  envelope (fixed remedy text: start a new session via
  ``browser_navigate``). A reaper tick (:meth:`reap_expired`, driven by
  the injected clock) closes expired contexts and returns their
  processes to the pool.
* **Release is cheap and idempotent** -- ``release(chat_id)`` closes
  the context (NOT the process) and returns the process to the pool.
  Releasing with no live lease is a no-op success.
* **Pool exhaustion propagates** -- when the pool is at its cap with
  everything leased past the bounded wait, the pool's retryable
  :class:`~ralphman.browser.pool.PoolExhausted` surfaces from
  ``acquire`` unchanged; the manager adds nothing on top.

Testability
-----------
The pool and the clock are injectable seams (the pool itself is
documented as fake-friendly, and time routes through the shared clock
protocol from ``shared/clock.py``), so unit tests run with no
Playwright, no browser, and no filesystem.
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Optional
from collections.abc import Callable

logger = logging.getLogger(__name__)

from ralphman.shared.clock import Clock, RealClock

from ralphman.browser.connhealth import is_connection_dead_error
from ralphman.browser.pool import (
    DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
    BrowserPool,
)
from ralphman.browser.types import (
    DEFAULT_LEASE_TTL_SECONDS,
    BrowserLease,
    ToolResult,
    lease_expired_error,
)

__all__ = [
    "LeaseExpiredError",
    "LeaseOwnershipError",
    "SessionManager",
]


class LeaseExpiredError(Exception):
    """The lease lapsed; the prescribed remedy is a new session.

    Carries the exact :class:`~ralphman.browser.types.ToolResult`
    envelope tools must return: the message starts with the fixed
    :data:`~ralphman.browser.types.LEASE_EXPIRED_ERROR` contract text,
    and the envelope is not retryable as-is.
    """

    def __init__(self, lease_id: str | None, result: ToolResult) -> None:
        self.lease_id = lease_id
        self.result = result
        super().__init__(result.error)


class LeaseOwnershipError(Exception):
    """The caller acted on a lease owned by a different chat.

    Design decision: leases are chat-private. A chat that guesses or
    replays another chat's ``lease_id`` gets a hard error rather than
    silent visibility into someone else's browsing session.
    """

    def __init__(self, lease_id: str | None, owner_chat_id: str | None) -> None:
        self.lease_id = lease_id
        self.owner_chat_id = owner_chat_id
        super().__init__(
            "lease %s belongs to another chat" % (lease_id,)
        )


class SessionManager:
    """Hands out chat-owned browser leases backed by the process pool.

    Parameters
    ----------
    pool:
        The :class:`~ralphman.browser.pool.BrowserPool` that owns the
        warm processes. Defaults to a production pool.
    ttl_seconds:
        Default sliding-window lease lifetime; every activity resets
        it. Overridable per lease via ``acquire``.
    clock:
        Shared clock (``shared/clock.py`` protocol) driving expiry and
        the reaper. Defaults to :class:`RealClock`; tests inject a
        ``FakeClock``.
    acquire_timeout:
        How long ``acquire`` waits for a free pool process before the
        pool's retryable exhaustion error surfaces.
    lease_id_factory:
        Zero-arg callable producing the opaque lease id; injectable in
        tests for determinism.
    artifact_base:
        Root of the per-lease screenshot directories. When set, every
        lease teardown (release, reap, lapsed-lease discard) deletes
        that lease's directory best-effort; ``None`` (default) leaves
        artifacts in place.
    """

    def __init__(
        self,
        pool: BrowserPool | None = None,
        *,
        ttl_seconds: float = DEFAULT_LEASE_TTL_SECONDS,
        clock: Clock | None = None,
        acquire_timeout: float = DEFAULT_ACQUIRE_TIMEOUT_SECONDS,
        lease_id_factory: Callable[[], str] | None = None,
        artifact_base: str | None = None,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._pool = pool if pool is not None else BrowserPool()
        self.ttl_seconds = float(ttl_seconds)
        self._clock = clock or RealClock()
        self._acquire_timeout = float(acquire_timeout)
        self._lease_id_factory = lease_id_factory or (
            lambda: uuid.uuid4().hex
        )
        self._artifact_base = artifact_base
        self._lock = threading.Lock()
        #: chat_id -> live (or lapsed-but-unreaped) lease.
        self._leases: dict[str, BrowserLease] = {}
        # Last reaper tick (clock time), surfaced on the health payload.
        self._last_reap_at: float | None = None
        self._reap_total = 0

    # -- introspection ---------------------------------------------------

    def ttl_remaining(self, chat_id: str) -> float | None:
        """Remaining lease life for ``chat_id``; ``None`` when there is none.

        A lapsed lease (not yet reaped) reports ``0.0``. This is the
        value tools place in the envelope's ``ttl_remaining_seconds``.
        """
        self._validate_chat_id(chat_id)
        with self._lock:
            lease = self._leases.get(chat_id)
            if lease is None:
                return None
            return self._remaining_locked(lease)

    def active_chats(self) -> list:
        """The chat ids currently holding a (possibly lapsed) lease."""
        with self._lock:
            return list(self._leases.keys())

    def health_payload(self) -> dict:
        """Cheap lease-side snapshot for the health bus (no side effects)."""
        with self._lock:
            leases = len(self._leases)
        return {
            "active_leases": leases,
            "ttl_seconds": self.ttl_seconds,
            "last_reap_at": self._last_reap_at,
            "reap_total": self._reap_total,
        }

    # -- acquire ------------------------------------------------------------

    def acquire(self, chat_id: str, *, ttl_seconds: float | None = None) -> BrowserLease:
        """Acquire (or reuse) a chat-owned lease with a fresh context.

        Takes a warm process from the pool -- bounded by
        ``acquire_timeout``; pool exhaustion propagates as the pool's
        retryable :class:`~ralphman.browser.pool.PoolExhausted` -- then
        creates a FRESH ``browser.new_context()`` on it. The lease is
        bound to ``chat_id`` and carries its id, expiry, and the
        context handle.

        If ``chat_id`` already holds a live lease, that lease is
        returned with its TTL refreshed (the tool contract: calling
        ``browser_navigate`` while a session is live reuses it). A
        lapsed lease for the chat is torn down first so its context
        and process are not leaked.
        """
        self._validate_chat_id(chat_id)
        with self._lock:
            existing = self._leases.get(chat_id)
            if existing is not None:
                if self._remaining_locked(existing) > 0:
                    self._touch_locked(existing)
                    return existing
                self._discard_locked(existing)

        # One bounded heal-and-retry: when a pooled process dies under
        # new_context (a raw connection-closed family error), the slot
        # is discarded (never handed back as warm) and the acquire is
        # retried once against a healed pool. A second failure surfaces
        # unchanged — the retry bound keeps healing from looping.
        for attempt in (0, 1):
            proc = self._pool.acquire_process(timeout=self._acquire_timeout)
            try:
                context = proc.new_context()
                break
            except Exception as exc:
                if attempt == 0 and is_connection_dead_error(exc):
                    logger.warning(
                        "browser process died under new_context for chat "
                        "%s; discarding the slot and retrying once",
                        chat_id,
                        exc_info=True,
                    )
                    self._pool.discard_process(proc)
                    continue
                # Context creation failed: hand the process back so the
                # pool slot is not leaked, then let the failure surface.
                logger.warning(
                    "failed to create browser context for chat %s",
                    chat_id,
                    exc_info=True,
                )
                self._pool.release_process(proc)
                raise

        now = self._clock.now()
        ttl = float(ttl_seconds) if ttl_seconds is not None else self.ttl_seconds
        lease = BrowserLease(
            lease_id=self._lease_id_factory(),
            chat_id=chat_id,
            session_id=chat_id,
            created_at=now,
            ttl_seconds=ttl,
            expires_at=now + ttl,
            context=context,
        )
        lease.extra["process"] = proc
        with self._lock:
            # A concurrent acquire for the same chat could have landed
            # a lease while we were off the pool; never orphan one.
            raced = self._leases.get(chat_id)
            if raced is not None:
                if self._remaining_locked(raced) > 0:
                    self._discard_context_locked(raced)
                else:
                    self._discard_locked(raced)
            self._leases[chat_id] = lease
        return lease

    # -- lookup with ownership enforcement -----------------------------------

    def get(self, chat_id: str) -> BrowserLease | None:
        """Return ``chat_id``'s lease, or ``None`` when it holds none.

        Ownership is structural here: the lookup is keyed by chat, so
        one chat can never observe another chat's lease through ``get``.
        """
        self._validate_chat_id(chat_id)
        with self._lock:
            lease = self._leases.get(chat_id)
            if lease is None:
                return None
            if self._remaining_locked(lease) <= 0:
                raise self._expired(lease)
            return lease

    def require(self, lease_id: str, chat_id: str) -> BrowserLease:
        """Resolve ``lease_id`` under ``chat_id``'s ownership.

        Tools that accept an explicit ``lease_id`` route through here.
        An id owned by a different chat raises
        :class:`LeaseOwnershipError` -- the attempt is visible as a
        failure, never as access. An id owned by ``chat_id`` that has
        lapsed raises :class:`LeaseExpiredError` with the prescribed
        envelope.
        """
        self._validate_chat_id(chat_id)
        with self._lock:
            for owner, lease in self._leases.items():
                if lease.lease_id != lease_id:
                    continue
                if owner != chat_id:
                    raise LeaseOwnershipError(lease_id, owner)
                if self._remaining_locked(lease) <= 0:
                    raise self._expired(lease)
                return lease
            # Unknown id: the reaper may have collected a lapsed lease,
            # or the id never existed. Either way the chat cannot act on
            # it, and the prescribed remedy is the same: a new session.
            raise LeaseExpiredError(lease_id, lease_expired_error(lease_id))

    def touch(self, chat_id: str) -> float:
        """Refresh ``chat_id``'s lease (tool activity); return TTL left.

        Raises :class:`LeaseExpiredError` when the lease lapsed -- a
        late tool call on a dead session must not silently resurrect
        it.
        """
        self._validate_chat_id(chat_id)
        with self._lock:
            lease = self._leases.get(chat_id)
            if lease is None:
                raise self._expired(None)
            if self._remaining_locked(lease) <= 0:
                raise self._expired(lease)
            self._touch_locked(lease)
            return self._remaining_locked(lease)

    # -- release --------------------------------------------------------------

    def release(self, chat_id: str) -> bool:
        """Release ``chat_id``'s lease; ``False`` (no-op success) if none.

        Closes the chat's browser context -- the isolation boundary --
        and returns its warm process to the pool. The process itself is
        never closed here; the pool's idle reaper owns its lifetime.
        Idempotent by design: releasing with no live lease (or after a
        release) succeeds quietly.
        """
        self._validate_chat_id(chat_id)
        with self._lock:
            lease = self._leases.pop(chat_id, None)
            if lease is None:
                return False
            self._discard_locked(lease)
            return True

    # -- reaper ----------------------------------------------------------------

    def reap_expired(self) -> int:
        """Close every lapsed lease's context and free its process.

        The clock-seam-driven reaper tick: the host loop calls it
        periodically, tests drive it by advancing a ``FakeClock``.
        Returns how many leases were reaped. Reaping never touches a
        live lease.
        """
        now = self._clock.now()
        with self._lock:
            expired = [
                lease
                for lease in self._leases.values()
                if now >= lease.expires_at
            ]
            for lease in expired:
                del self._leases[self._chat_of(lease)]
            for lease in expired:
                self._discard_locked(lease)
            self._last_reap_at = now
            self._reap_total += len(expired)
        return len(expired)

    # -- internals (call under self._lock unless noted) ------------------------

    def _chat_of(self, lease: BrowserLease) -> str:
        return lease.chat_id if lease.chat_id is not None else ""

    def _validate_chat_id(self, chat_id: str) -> None:
        if not chat_id or not isinstance(chat_id, str):
            raise ValueError("chat_id must be a non-empty string")

    def _remaining_locked(self, lease: BrowserLease) -> float:
        return lease.expires_at - self._clock.now()

    def _touch_locked(self, lease: BrowserLease) -> None:
        """Slide the expiry window to now + TTL."""
        lease.expires_at = self._clock.now() + lease.ttl_seconds

    def _expired(self, lease: BrowserLease | None) -> LeaseExpiredError:
        lease_id = lease.lease_id if lease is not None else None
        return LeaseExpiredError(lease_id, lease_expired_error(lease_id))

    def _discard_locked(self, lease: BrowserLease) -> None:
        """Close the lease's context, free its process, drop its artifacts.

        Every teardown path funnels through here (release, reap, and
        the lapsed-lease discard in ``acquire``), so artifact cleanup
        lives here and nowhere else: one seam, every path covered.
        """
        self._discard_context_locked(lease)
        proc = lease.extra.get("process")
        if proc is not None:
            lease.extra.pop("process", None)
            self._pool.release_process(proc)
        self._cleanup_artifacts_locked(lease)

    def _cleanup_artifacts_locked(self, lease: BrowserLease) -> None:
        """Delete the ending lease's artifact dir; best-effort, never raises.

        Only this lease's directory is removed -- never the artifact
        root or a sibling lease's directory. Failures are logged at
        debug with the lease id; the teardown outcome is unchanged.
        """
        if self._artifact_base is None:
            return
        from ralphman.browser.artifact_cleanup import remove_lease_artifacts

        remove_lease_artifacts(self._artifact_base, lease.lease_id)

    def _discard_context_locked(self, lease: BrowserLease) -> None:
        """Close only the context handle; best-effort, logged on failure."""
        context = lease.context
        lease.context = None
        if context is None:
            return
        try:
            context.close()
        except Exception:
            logger.debug(
                "closing browser context for lease %s failed",
                lease.lease_id,
                exc_info=True,
            )
