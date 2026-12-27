#!/usr/bin/env python3
"""Shared elapsed-duration line for parked-call results.

One pure formatter for the "how long did the wait take" line that
both consumer trees render: the watch fire message
(:mod:`ralphman.watch_dispatcher.message_text`) and the subagent
digest (:mod:`ralphman.subagent.digest`). It lives in ``shared/``
because the dependency direction is one-way -- ``ralphman`` imports
``shared`` (see :mod:`shared.clock`'s rationale) -- and neither
consumer tree imports the other, so ``shared`` is the only home both
can reach without inverting a cross-tree dependency.

Agreed output shape::

    Waited: 18m 10s (registered 13:00:43, fired 13:18:53)

i.e. a duration line plus both anchor timestamps in parentheses.
Timestamps are unix floats rendered as UTC. When BOTH anchors fall on
the same UTC calendar day as ``fire_ts``, each anchor renders as
``HH:MM:SS``; otherwise each renders as the full
``YYYY-MM-DD HH:MM:SS`` (the anchors may legitimately sit on
different days across a restart or a long wait). The comparison is
UTC-calendar-day based, so a wait that crosses midnight always
produces full stamps.

The helper is pure and never raises: missing or unparseable anchors
degrade to ``""`` (omit the whole line rather than emitting a
partial one). Callers pass the fire moment explicitly so the helper
stays pure -- it never consults a clock.
"""

from __future__ import annotations

import time

from shared.timefmt import TIMESTAMP_PATTERN, parse_utc


def format_duration(seconds: float) -> str:
    """Render an elapsed span in compact human form (pure, never raises).

    Rules (documented once, here):

    * ``< 1h`` -- ``"<m>m <s>s"`` with BOTH units (``"45s"`` only when
      the minutes part is 0, ``"4m 12s"``, ``"18m 10s"``).
    * ``>= 1h`` -- ``"<h>h <mm>m <ss>s"`` with all units, the
      minutes and seconds parts zero-padded to two digits
      (``"1h 02m 30s"``).
    * Values below one second render as ``"0s"``.
    * A missing, negative, or unparseable span degrades to ``""``.
    """
    try:
        total = round(float(seconds))
    except (TypeError, ValueError, OverflowError):
        return ""
    if total < 0:
        return ""
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return "%dh %02dm %02ds" % (hours, minutes, secs)
    if minutes:
        return "%dm %ds" % (minutes, secs)
    return "%ds" % secs


def _utc_day(value) -> tuple:
    """The UTC calendar day of a unix timestamp as ``(year, yday)``.

    Year included so a Dec-31 -> Jan-1 wait (same ``tm_yday`` 1 vs 365
    aside, the year differs anyway) can never compare equal across a
    year boundary.
    """
    gt = time.gmtime(float(value))
    return (gt.tm_year, gt.tm_yday)


def _stamp(value, full: bool) -> str:
    """One anchor timestamp as UTC text ("" when unparseable).

    ``full`` selects the ``YYYY-MM-DD HH:MM:SS`` form -- the same
    pattern :mod:`shared.timefmt` renders -- rendered from the
    struct_time that :func:`shared.timefmt.parse_utc` produced, so
    both modules agree on the pattern and on what parses; the
    short form is ``HH:MM:SS``. Unparseable input yields ``""``
    here rather than :func:`shared.timefmt.format_utc`'s
    ``str(value)`` fallback (an omitted stamp beats a raw value).
    """
    gt = parse_utc(value)
    if gt is None:
        return ""
    pattern = TIMESTAMP_PATTERN if full else "%H:%M:%S"
    try:
        return time.strftime(pattern, gt)
    except (ValueError, OSError):
        return ""


def format_waited_line(start_ts, end_ts, fire_ts, *,
                       start_label: str = "registered",
                       end_label: str = "fired") -> str:
    """The shared elapsed-duration line for a parked-call result.

    Returns ``"Waited: <dur> (<start_label> <ts>, <end_label> <ts>)"``
    or ``""`` when either anchor is missing/unparseable -- a partial
    line is worse than no line. ``start_ts``/``end_ts`` are the two
    anchor unix floats (registration and fire for watches; spawn and
    finish for digests); ``fire_ts`` is the fire moment the same-day
    comparison is anchored to (pass ``end_ts`` when the caller has no
    separate fire value). Anchor labels default to the watch wording
    (``"registered"``/``"fired"``); digest callers pass their own
    (``"spawned"``/``"finished"``).
    """
    start_text = _stamp(start_ts, False)
    end_text = _stamp(end_ts, False)
    start_full = _stamp(start_ts, True)
    end_full = _stamp(end_ts, True)
    if not start_text or not end_text:
        return ""
    try:
        fire_day = _utc_day(fire_ts)
        start_day = _utc_day(start_ts)
        end_day = _utc_day(end_ts)
    except (TypeError, ValueError, OSError, OverflowError):
        # No usable fire moment: keep the line but fall back to the
        # full stamps (a wrong short form misleads more than a wide one).
        start_text, end_text = start_full, end_full
    else:
        if start_day != fire_day or end_day != fire_day:
            start_text, end_text = start_full, end_full
    dur = format_duration(float(end_ts) - float(start_ts))
    if not dur:
        return ""
    return "Waited: %s (%s %s, %s %s)" % (dur, start_label, start_text,
                                          end_label, end_text)
