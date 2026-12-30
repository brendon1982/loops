"""Shared file-removal helper for the board and chat stores.

On Windows the OS may take a moment to release a file handle (e.g. a
connection closed from another thread), so a single ``os.remove`` can
fail with a spurious "used by another process" error. Both stores
deleting database files share this retry-with-backoff implementation;
the backoff goes through the caller-supplied clock so test seams stay
in control.
"""

from __future__ import annotations

import os


def remove_file(path: str, clock, attempts: int = 20,
                delay: float = 0.05) -> None:
    """Remove a file, retrying briefly while it is still locked.

    Retrying for a short while makes deletion robust without changing
    behaviour on other platforms. ``clock`` supplies the backoff sleep
    (anything with a ``sleep`` method, e.g. :class:`shared.clock.Clock`).
    """
    last_error: OSError = None
    for _attempt in range(attempts):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            last_error = exc
            clock.sleep(delay)
    raise last_error
