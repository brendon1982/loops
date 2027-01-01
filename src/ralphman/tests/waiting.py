#!/usr/bin/env python3
"""Shared wait helpers for the test suite.

The predicate-polling loop (deadline + ``time.sleep`` + predicate
check) was copy-pasted across the scheduler, coordinator, consumer
shutdown and watch dispatcher helper modules. It lives here once; the
helper modules keep their public names (``wait_for`` / ``_wait_until``)
as thin wrappers so no test call sites change.
"""

from __future__ import annotations

import time

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
DEFAULT_INTERVAL = 0.01


def poll_until(predicate, timeout: float = 5.0,
               interval: float = DEFAULT_INTERVAL) -> bool:
    """Poll ``predicate`` until True or the timeout expires.

    Returns True as soon as the predicate holds; False if the deadline
    passes without a single True result (the predicate is not consulted
    once more).
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def wait_until(predicate, timeout: float = 5.0,
               interval: float = DEFAULT_INTERVAL) -> bool:
    """Poll ``predicate`` until True or the timeout expires.

    Unlike :func:`poll_until`, the predicate is checked one final time
    after the deadline, so a predicate that becomes true right at the
    boundary still counts.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()
