"""Toggle + logging for per-call inference traces (shared chokepoint).

Every inference path (chat turns, the loop, the classifier) flows
through :func:`shared.api_router.chat`. This module owns the
diagnostic switch that makes each such call observable after the fact:
when enabled, the router logs one record per call on the dedicated
``ralphman.inference_trace`` logger — a message-list SKELETON before
the call (role, content length, tool-call ids/names — never full
content, for size and privacy) and a summary after it (finish reason,
tool-call count, usage).

Toggle: set the environment variable ``RALPHMAN_INFERENCE_TRACE=1``
before this module is first imported. Env-at-import was chosen over a
settings value because the failure mode being diagnosed (a model that
explains a tool call but never makes it) can appear at any time, and
restarting the server with the variable set requires no config
plumbing — the value is read once at import and
:func:`set_enabled` exists for in-process control (tests, REPL
diagnosis). The hot path is one boolean check per call: when
disabled, no skeleton is built and no log record is emitted.

Callers read ``finish_reason`` off the returned message dict; the
router's trace summary consumes it from the client result, not from
this module.
"""

from __future__ import annotations

import logging
import os

#: Dedicated logger for inference trace records. Consumers filter on
#: this name to isolate inference traffic from the rest of the log.
LOGGER_NAME = "ralphman.inference_trace"

logger = logging.getLogger(LOGGER_NAME)

#: Environment variable that enables tracing at import time.
ENV_VAR = "RALPHMAN_INFERENCE_TRACE"

#: Truthy values for the env var (matched case-insensitively after
#: strip). Anything else — including unset and empty — leaves the
#: trace disabled.
_TRUE_VALUES = ("1", "true", "yes", "on")


def _enabled_from_env() -> bool:
    return (os.environ.get(ENV_VAR, "") or "").strip().lower() in _TRUE_VALUES


_enabled = _enabled_from_env()


def is_enabled() -> bool:
    """Whether per-call inference tracing is currently on."""
    return _enabled


def set_enabled(enabled: bool) -> None:
    """Turn tracing on or off in this process (idempotent).

    Intended for tests and in-process diagnosis; production turns it
    on via :data:`ENV_VAR` at import time.
    """
    global _enabled
    _enabled = bool(enabled)
