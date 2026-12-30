"""Shared tool-argument validation for the feature-board tools.

The ``feature_*`` and ``goal_*`` listing tools share the same optional
integer-limit validation (``_positive_int``); this module holds the one
implementation both import.
"""

from __future__ import annotations


def positive_int(value, name: str, maximum: int):
    """Validate an optional positive int argument; returns (value, error)."""
    if value is None:
        return None, None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None, f"error: {name} must be an integer"
    if number < 1:
        return None, f"error: {name} must be at least 1"
    if number > maximum:
        number = maximum
    return number, None
