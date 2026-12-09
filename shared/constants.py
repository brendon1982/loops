"""Shared constants for the Ralph loop.

This is the shared canonical copy (seeded from the v2 loop's former
vendored ``constants.py``);
every consumer except the frozen v1 loop uses this version.
"""

from __future__ import annotations

import re

COMPLETE_RE = re.compile(r"<promise>\s*COMPLETE\s*</promise>", re.I)
BLOCKED_RE = re.compile(r"<promise>\s*BLOCKED\s*</promise>", re.I)
DURATION_LINE_RE = re.compile(r"(?m)^duration: .*\n?")

DUPLICATE_WARN_AT = 2
DUPLICATE_BLOCK_AT = 3
DUPLICATE_STOP_AT = 4

DEFAULT_PROGRESS_STEPS = 5
DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
