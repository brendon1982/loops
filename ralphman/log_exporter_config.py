#!/usr/bin/env python3
"""The log exporter's ``config.json`` side-file builder.

Extracted from :mod:`log_exporter` so the exporter module stays under
the 500-line limit (AGENTS.md): the config builder is a cohesive group
(it reads the workspace's loop settings and projects them onto the
``ralph/main.py`` config key order) with no dependency on the
exporter's flush machinery. ``log_exporter`` delegates to
:func:`build_config`, so the export format is unchanged.
"""

from __future__ import annotations

#: Keys of the exported ``config.json``, in the ``ralph/main.py`` order.
#: ``run_id`` (the engine run's identity, appended after the
#: ``ralph/main.py`` keys) makes the exported tree self-describing.
CONFIG_KEYS = (
    "base_url", "model", "workspace", "shell",
    "max_iterations", "max_steps", "progress_steps",
    "command_timeout", "max_output", "max_tokens",
    "poll_interval", "kill_grace_timeout", "taskkill_timeout",
    "max_write_size", "max_edit_hunks",
    "duplicate_warn_at", "duplicate_block_at", "duplicate_stop_at",
    "run_id",
)

#: Maps the exported config keys onto the settings-store JSON keys.
SETTINGS_KEY_FOR = {
    "base_url": "baseUrl",
    "model": "model",
    "max_iterations": "maxIterations",
    "max_steps": "maxSteps",
    "progress_steps": "progressSteps",
    "command_timeout": "commandTimeout",
    "max_output": "maxOutput",
    "max_tokens": "maxTokens",
    "poll_interval": "pollInterval",
    "kill_grace_timeout": "killGraceTimeout",
    "taskkill_timeout": "taskkillTimeout",
    "max_write_size": "maxWriteSize",
    "max_edit_hunks": "maxEditHunks",
    "interval": "interval",
}


def build_config(card: dict, run_id: str | None = None) -> dict | None:
    """Build a run's ``config.json`` content, or None if unavailable.

    The values come from the card's workspace and the current loop
    settings (the same source the scheduler builds the engine's
    settings from). The duplicate thresholds are constants shared
    with ``shared/constants.py``. ``run_id`` is the engine run's
    identity stamped onto the folder name; ``None`` when the events
    carry no run attribution.
    """
    try:
        from shared.constants import (
            DUPLICATE_BLOCK_AT,
            DUPLICATE_STOP_AT,
            DUPLICATE_WARN_AT,
        )
        from ralphman.loop.settings import Settings
    except ImportError:  # pragma: no cover - packaging guard
        return None
    try:
        from ralphman import server as server_module
        data = server_module.get_settings()
    except Exception:  # noqa: BLE001 - settings are best-effort
        data = {}
    settings = Settings()
    for name, json_key in SETTINGS_KEY_FOR.items():
        value = data.get(json_key)
        if value is not None:
            setattr(settings, name, value)
    workspace = card.get("workspace") or ""
    config = {
        "base_url": settings.base_url,
        "model": settings.model,
        "workspace": workspace,
        "shell": None,
        "max_iterations": settings.max_iterations,
        "max_steps": settings.max_steps,
        "progress_steps": settings.progress_steps,
        "command_timeout": settings.command_timeout,
        "max_output": settings.max_output,
        "max_tokens": settings.max_tokens,
        "poll_interval": settings.poll_interval,
        "kill_grace_timeout": settings.kill_grace_timeout,
        "taskkill_timeout": settings.taskkill_timeout,
        "max_write_size": settings.max_write_size,
        "max_edit_hunks": settings.max_edit_hunks,
        "duplicate_warn_at": DUPLICATE_WARN_AT,
        "duplicate_block_at": DUPLICATE_BLOCK_AT,
        "duplicate_stop_at": DUPLICATE_STOP_AT,
        "run_id": run_id,
    }
    return {key: config[key] for key in CONFIG_KEYS}
