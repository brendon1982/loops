"""Shared fixtures for the per-area context-pressure test modules.

The context-pressure tests are split by area (budget/reserve
arithmetic, the nudge state machine, the growth-aware band); every
module pins the same budget inputs and incident constants, which live
here so the areas cannot drift apart. Extracted from
``test_context_pressure.py`` (the monolith this split preserves test
by test).
"""

import sys
import unittest
from pathlib import Path

# Allow running the test modules directly
# (`python shared/tests/context/test_context_pressure_band.py`) as well as via
# discovery from the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from shared.network_guard import setUpModule, tearDownModule  # noqa: F401
from shared.context_pressure import (
    NUDGE_RESERVE_BAND_PERCENT,
    NUDGE_RESERVE_TOKENS,
)

#: The budget inputs the engine tests pin.
WINDOW = 128000
CAP = 16384

#: The effective nudge-band reserve is a percentage of the band
#: (window minus cap) floored at the fixed 512: band 111616 -> 3348
#: tokens (3% of the band, over the floor).
DEFAULT_RESERVE = max(
    NUDGE_RESERVE_TOKENS,
    int((WINDOW - CAP) * NUDGE_RESERVE_BAND_PERCENT))  # 3348
TRIGGER_LINE = WINDOW - CAP - DEFAULT_RESERVE  # 108268

#: The incident-class budget inputs: window 131,072 with a 16,384
#: response cap. The fixed-reserve trigger line was 131072 - 16384 -
#: 512 = 114176; a subagent-style run whose turns grow 2k-4k tokens
#: landed at 113757 — 419 tokens under the line — and its next turn
#: crossed the 114688 cliff without the nudge ever firing. The
#: band-percentage reserve (3% of the 114688 band = 3440) pulls the
#: fixed line down to 111248, clearing the 113757 anchor by 2509.
INCIDENT_WINDOW = 131072
INCIDENT_CAP = 16384
INCIDENT_RESERVE = max(
    NUDGE_RESERVE_TOKENS,
    int((INCIDENT_WINDOW - INCIDENT_CAP) * NUDGE_RESERVE_BAND_PERCENT))
INCIDENT_LINE = (INCIDENT_WINDOW - INCIDENT_CAP
                 - INCIDENT_RESERVE)  # 111248
#: The pre-reserve incident anchor: 419 tokens under the old fixed-
#: reserve line, but now well over the derived one — where the old
#: band stayed silent, the new one fires.
INCIDENT_ANCHOR = 113757


def messages_with_tool():
    """A minimal message list carrying one collapsible tool result."""
    return [
        {"role": "user", "content": "go"},
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
    ]
