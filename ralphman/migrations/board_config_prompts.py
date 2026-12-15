#!/usr/bin/env python3
"""The loop-instruction refresh used by the board schema migrations.

Extracted from :mod:`ralphman.migrations.board_late_migrations` when
that module grew past the repo's 500-line limit — a mechanical move, no
behavior change. The module owns the stale ``loop_config`` prompt
refresh (migration 20): the loop's instruction text lives in the
single-row ``loop_config`` table, seeded from the ``loopPrompt``
default. A row still holding a shipped default verbatim is not user
prose: it is refreshed to the current default so every database
converges without operator action. Genuinely customised rows never
match and are left untouched.

Every failure is a no-op: a migration must never fail a board open over
prompt text, and the seed/resolve layers keep working regardless.
"""

from __future__ import annotations

import time


def refresh_stale_loop_prompt(conn) -> None:
    """Refresh a ``loop_config`` row that holds a stale shipped default.

    ``conn`` is an open sqlite connection inside the migration
    transaction. A missing row, an unreachable settings module, or an
    empty current default are all no-ops; a row whose text is not a
    verbatim known-stale default is user prose and is never touched.
    """
    # The stale texts are migration data shipped with the settings
    # package; the current text is the live ``loopPrompt`` default.
    try:
        try:
            from ..settings.stale_loop_prompts_generated import (
                STALE_LOOP_CONFIG_PROMPTS,
            )
        except ImportError:
            from settings.stale_loop_prompts_generated import (
                STALE_LOOP_CONFIG_PROMPTS,
            )
        stale = frozenset(str(text).strip()
                          for text in STALE_LOOP_CONFIG_PROMPTS)
    except Exception:
        return
    try:
        try:
            from .. import settings as loop_settings
        except ImportError:
            import settings as loop_settings
        current = str(loop_settings.default_settings()
                      .get("loopPrompt") or "").strip()
    except Exception:
        return
    if not current:
        return
    row = conn.execute(
        "SELECT prompt FROM loop_config WHERE id = 1").fetchone()
    if row is None:
        return
    if str(row[0] or "").strip() not in stale:
        return
    conn.execute(
        "UPDATE loop_config SET prompt = ?, updated = ? WHERE id = 1",
        (current, time.time()))
