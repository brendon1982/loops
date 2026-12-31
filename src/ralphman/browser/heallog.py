"""Heal-site diagnostics for the browser pool: what the log should say.

The pool's heal event ("driver connection dead during spawn") fires
when a Playwright driver connection dies in ways the health probe
cannot see. A bare symptom line is undiagnosable after the fact, so
the heal site records three answers in ONE message:

* **Pid verdict** -- was the driver *process* killed (pid gone:
  external kill or crash), or did the *connection* die inside a live
  process (an in-process pipe/asyncio failure -- the leading suspect
  on Windows)? Playwright's public surface does not expose the Node
  subprocess pid or exit code, so an unverifiable pid is reported as
  "unknown" rather than guessed.
* **Idle-since** -- seconds since the driver's last successful
  round-trip (its last (re)start), measured on the injected clock
  seam. "Died 40s after spawn" vs. "died after 3h idle" point at
  different causes.
* **In-flight state** -- active leases and open pooled contexts at
  the moment of detection, so the heal can be correlated with load.

Everything here is pure observability: it formats log strings and
never affects control flow. Kept out of ``pool.py`` so the pool's
healing mechanics and its diagnostics stay independently readable.
"""

from __future__ import annotations

import logging
from typing import Any

from ralphman.browser.connhealth import pid_is_alive

logger = logging.getLogger(__name__)

__all__ = [
    "driver_liveness_verdict",
    "driver_pid",
    "format_heal_context",
]


def driver_pid(driver: Any) -> int | None:
    """Best-effort: the driver's OS process id, or ``None``.

    Only the direct ``pid`` attribute is read (no driver-code
    invocation). Playwright's sync/async drivers expose no pid -- the
    Node subprocess is private -- so ``None`` ("not observable") is
    the production answer; the heal log states that instead of
    guessing. Test fakes may expose one.
    """
    pid = getattr(driver, "pid", None)
    if isinstance(pid, int):
        return pid
    return None


def driver_liveness_verdict(driver: Any) -> str:
    """Classify the failure point: pid gone vs. connection-only death.

    Three answers, never a guess: the pid is gone (external kill or
    crash), the pid is alive but the connection died (in-process
    pipe/asyncio failure -- the leading suspect on Windows), or the
    driver type exposes no observable pid at all (Playwright does
    not; the log then says so).
    """
    pid = driver_pid(driver)
    if pid is None:
        return "driver pid unknown (not observable on this driver)"
    if pid_is_alive(pid):
        return (
            "driver process alive (pid=%d) but connection dead "
            "-- in-process failure" % pid
        )
    return "driver process dead (pid=%d) -- external kill or crash" % pid


def format_heal_context(
    driver: Any,
    *,
    last_roundtrip: float | None,
    now: float,
    active_leases: int,
    free_slot_contexts: int,
) -> str:
    """One-line heal diagnostics: pid verdict + idle-since + load.

    Must be called while the dying driver is still assigned -- the
    pid liveness check needs the dying object's pid. A diagnostics
    failure is logged at debug and degrades to a fixed string; it
    never breaks the heal that follows.
    """
    try:
        verdict = driver_liveness_verdict(driver)
        idle = (
            "%.1fs since last driver roundtrip" % (now - last_roundtrip)
            if last_roundtrip is not None
            else "driver never round-tripped"
        )
        return (
            "%s; idle: %s; %d active lease(s), %d open context(s) on "
            "free slots" % (
                verdict, idle, active_leases, free_slot_contexts,
            )
        )
    except Exception:  # diagnostics must never break the heal
        logger.debug("browser pool: heal diagnostics failed", exc_info=True)
        return "diagnostics unavailable"
